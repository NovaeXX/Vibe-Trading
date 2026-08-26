from datetime import datetime, timedelta, timezone
import hashlib
import json
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator

from novae_api.models.collector import CollectorBatch
from novae_api.models.common import ContractModel, require_timezone
from novae_api.providers.astock.symbols import normalize_symbol


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class RealtimeEvent(ContractModel):
    full_code: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    timestamp: datetime
    price: float | None = Field(default=None, ge=0)
    volume: float | None = Field(default=None, ge=0)
    side: str | None = None
    source_tick_id: str | None = None
    sequence_no: str | None = None
    dropped_count: int = Field(default=0, ge=0)
    payload: dict[str, Any]

    _validate_timestamp = field_validator("timestamp")(require_timezone)


class RealtimeFeedHealth(ContractModel):
    state: str
    last_event_at: datetime | None = None
    dropped_count: int = 0
    timestamp_regressions: int = 0
    rest_backfill_required: bool = False


def event_key(event: RealtimeEvent) -> str:
    """Return tick, sequence, or content-hash identity in priority order."""
    if event.source_tick_id:
        return f"tick:{event.source_tick_id}"
    if event.sequence_no:
        return f"seq:{event.full_code}:{event.sequence_no}"
    raw = "|".join((
        event.full_code, event.timestamp.isoformat(), str(event.price),
        str(event.volume), str(event.side or ""),
    ))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class RealtimeFeed:
    """Persist, deduplicate, gate, and dispatch plugin realtime events."""

    def __init__(
        self, database, *, runtime=None, data=None, batch_store=None
    ) -> None:
        self.database = database
        self.runtime = runtime
        self.data = data
        self.batch_store = batch_store

    def ingest(self, event: RealtimeEvent) -> bool:
        """Persist one event once and update degradation state atomically."""
        key = event_key(event)
        received_at = datetime.now(timezone.utc)
        with self.database.transaction(immediate=True) as connection:
            existing = connection.execute(
                "SELECT 1 FROM realtime_events WHERE event_key = ?", (key,)
            ).fetchone()
            if existing is not None:
                return False
            row = connection.execute(
                """
                SELECT MAX(source_timestamp) AS last_event_at
                FROM realtime_events WHERE full_code = ?
                """,
                (event.full_code,),
            ).fetchone()
            last_event = datetime.fromisoformat(row["last_event_at"]) if row["last_event_at"] else None
            regression = last_event is not None and event.timestamp < last_event
            state = connection.execute(
                "SELECT required_codes_json FROM realtime_feed_state WHERE singleton = 1"
            ).fetchone()
            required_codes = set(json.loads(state["required_codes_json"] or "[]"))
            if event.dropped_count > 0 or regression:
                required_codes.add(event.full_code)
            connection.execute(
                """
                INSERT INTO realtime_events (
                    event_key, full_code, source_timestamp, sequence_no,
                    source_tick_id, payload_json, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key, event.full_code, event.timestamp.isoformat(),
                    event.sequence_no, event.source_tick_id,
                    event.model_dump_json(), received_at.isoformat(),
                ),
            )
            connection.execute(
                """
                UPDATE realtime_feed_state
                SET last_event_at = CASE
                        WHEN last_event_at IS NULL OR last_event_at < ? THEN ?
                        ELSE last_event_at END,
                    dropped_count = dropped_count + ?,
                    timestamp_regressions = timestamp_regressions + ?,
                    backfill_required = CASE
                        WHEN ? > 0 OR ? = 1 THEN 1 ELSE backfill_required END,
                    required_codes_json = ?,
                    updated_at = ?
                WHERE singleton = 1
                """,
                (
                    event.timestamp.isoformat(), event.timestamp.isoformat(),
                    event.dropped_count, int(regression), event.dropped_count,
                    int(regression), json.dumps(sorted(required_codes)),
                    received_at.isoformat(),
                ),
            )
        return True

    def ingest_batch(self, batch: CollectorBatch) -> int:
        """Consume a stored realtime batch and dispatch only healthy evidence."""
        for item in batch.items:
            control = item.get("control") if isinstance(item, dict) else None
            if isinstance(control, dict) and control.get("feedDegraded") is True:
                self.mark_degraded(
                    batch.captured_at, list(control.get("codes") or [])
                )
            if (
                isinstance(control, dict)
                and control.get("restBackfillCompleted") is True
                and self._verified_backfill(control.get("codes") or [], batch.captured_at)
            ):
                self._reconcile_backfill(
                    list(control.get("codes") or []), batch.captured_at
                )
        events = sorted(
            (event for item in batch.items if (event := self._event(item)) is not None),
            key=lambda item: item.timestamp,
        )
        accepted = [event for event in events if self.ingest(event)]
        if not events or self.health().rest_backfill_required:
            return len(accepted)
        if self.runtime is None or self.data is None:
            return len(accepted)
        for event in self._undispatched(events):
            exact = getattr(self.data, "execution_evidence_for_event", None)
            evidence = (
                exact(event.payload, at=event.timestamp)
                if exact is not None
                else self.data.execution_evidence(
                    normalize_symbol(event.full_code), at=event.timestamp
                )
            )
            trade_date = event.timestamp.astimezone(SHANGHAI_TZ).date()
            self.runtime.consume_realtime(
                trade_date, {event.full_code: evidence}
            )
            self._mark_dispatched(event_key(event))
        return len(accepted)

    def _reconcile_backfill(self, codes: list[str], at: datetime) -> None:
        self.mark_backfilled(at, codes=codes)
        try:
            if self.runtime is not None and self.data is not None:
                evidence = {
                    code: self.data.execution_evidence(normalize_symbol(code), at=at)
                    for code in codes
                }
                trade_date = at.astimezone(SHANGHAI_TZ).date()
                self.runtime.consume_realtime(trade_date, evidence)
        except Exception:
            self.mark_degraded(at, codes)
            raise
        with self.database.transaction(immediate=True) as connection:
            placeholders = ",".join("?" for _ in codes)
            connection.execute(
                f"""
                UPDATE realtime_events SET dispatched_at = ?
                WHERE dispatched_at IS NULL AND source_timestamp <= ?
                  AND full_code IN ({placeholders})
                """,
                (at.isoformat(), at.isoformat(), *codes),
            )

    def _undispatched(
        self, events: list[RealtimeEvent]
    ) -> list[RealtimeEvent]:
        pending: list[RealtimeEvent] = []
        unique = {event_key(event): event for event in events}
        with self.database.connection() as connection:
            for key, event in unique.items():
                row = connection.execute(
                    "SELECT dispatched_at FROM realtime_events WHERE event_key = ?",
                    (key,),
                ).fetchone()
                if row is not None and row["dispatched_at"] is None:
                    pending.append(event)
        return pending

    def _mark_dispatched(self, key: str) -> None:
        with self.database.transaction(immediate=True) as connection:
            connection.execute(
                "UPDATE realtime_events SET dispatched_at = ? WHERE event_key = ?",
                (datetime.now(timezone.utc).isoformat(), key),
            )

    def _verified_backfill(self, codes: list[str], at: datetime) -> bool:
        if not codes:
            return True
        if self.batch_store is None:
            return False
        for code in codes:
            batches = self.batch_store.recent_for_symbol("quote", code, limit=1)
            if not batches or batches[0].captured_at > at:
                return False
            if at - batches[0].captured_at > timedelta(seconds=60):
                return False
            matching = []
            for item in batches[0].items:
                security = item.get("security") or {}
                if security.get("fullCode") == code:
                    matching.append(item)
            if not matching:
                return False
            provenance = matching[0].get("provenance") or {}
            try:
                source_at = datetime.fromisoformat(
                    str(provenance.get("sourceTimestamp") or "").replace("Z", "+00:00")
                )
            except ValueError:
                return False
            values = matching[0].get("values") or {}
            if (
                source_at.tzinfo is None
                or source_at.astimezone(SHANGHAI_TZ).date()
                != at.astimezone(SHANGHAI_TZ).date()
                or not -timedelta(seconds=5) <= at - source_at <= timedelta(seconds=60)
                or provenance.get("freshness") != "fresh"
                or values.get("latest") is None
            ):
                return False
        return True

    def mark_degraded(self, at: datetime, codes: list[str] | None = None) -> None:
        require_timezone(at)
        with self.database.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT required_codes_json FROM realtime_feed_state WHERE singleton = 1"
            ).fetchone()
            required = set(json.loads(row["required_codes_json"] or "[]"))
            required.update(codes or [])
            connection.execute(
                """
                UPDATE realtime_feed_state
                SET backfill_required = 1, required_codes_json = ?, updated_at = ?
                WHERE singleton = 1
                """,
                (json.dumps(sorted(required)), at.isoformat()),
            )

    def mark_backfilled(
        self, at: datetime, *, codes: list[str] | None = None
    ) -> None:
        """Clear the fill gate after an explicit subscribed-code REST repair."""
        require_timezone(at)
        with self.database.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT required_codes_json FROM realtime_feed_state WHERE singleton = 1"
            ).fetchone()
            required = set(json.loads(row["required_codes_json"] or "[]"))
            remaining = set() if codes is None else required - set(codes)
            connection.execute(
                """
                UPDATE realtime_feed_state
                SET backfill_required = ?, required_codes_json = ?, updated_at = ?
                WHERE singleton = 1
                """,
                (int(bool(remaining)), json.dumps(sorted(remaining)), at.isoformat()),
            )

    def health(self) -> RealtimeFeedHealth:
        """Read current feed health without calling external providers."""
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM realtime_feed_state WHERE singleton = 1"
            ).fetchone()
        required = bool(row["backfill_required"])
        return RealtimeFeedHealth(
            state="degraded" if required else "healthy",
            last_event_at=(
                datetime.fromisoformat(row["last_event_at"])
                if row["last_event_at"] else None
            ),
            dropped_count=row["dropped_count"],
            timestamp_regressions=row["timestamp_regressions"],
            rest_backfill_required=required,
        )

    @staticmethod
    def _event(item: dict[str, Any]) -> RealtimeEvent | None:
        security = item.get("security") or {}
        values = item.get("values") or {}
        full_code = str(security.get("fullCode") or item.get("fullCode") or "")
        raw_time = item.get("timestampUtc") or values.get("date_time")
        try:
            timestamp = datetime.fromisoformat(str(raw_time).replace("Z", "+00:00"))
        except ValueError:
            return None
        try:
            return RealtimeEvent(
                full_code=full_code, timestamp=timestamp,
                price=values.get("latest") or values.get("price"),
                volume=values.get("transaction_volume") or values.get("volume"),
                side=values.get("side"),
                source_tick_id=item.get("sourceTickId") or values.get("sourceTickId"),
                sequence_no=str(item.get("sequenceNo") or values.get("sequenceNo") or "") or None,
                dropped_count=int(item.get("droppedCount") or 0), payload=item,
            )
        except (TypeError, ValueError):
            return None
