from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import asyncio
import hashlib
import json
import re
from threading import RLock
from typing import Any
from urllib.parse import urlparse, urlunparse
from uuid import uuid4

import httpx
from pydantic import SecretStr
from websockets.exceptions import ConnectionClosed

from novae_collector.models import CollectorBatch, SourceProvenance


REALTIME_FIELDS = (
    "full_code", "security_name", "latest", "open", "high", "low",
    "transaction_volume", "transaction_amount", "date_time",
)
RECONNECT_DELAYS = (1, 2, 5, 10, 30)
IDLE_HEARTBEAT_SECONDS = 60
FULL_CODE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")


@dataclass(frozen=True, slots=True)
class SubscriptionPlan:
    codes: tuple[str, ...]
    dropped_candidates: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CollectionWorkPlan:
    """Non-streaming work from the same signed cloud plan."""

    generated_at: str = ""
    catalog_due: bool = False
    close_snapshot_codes: tuple[str, ...] = ()
    candle_codes: tuple[str, ...] = ()
    candle_limit: int = 2
    minute_candle_codes: tuple[str, ...] = ()
    classification_codes: tuple[str, ...] = ()
    rankings_due: bool = False
    news_keywords: tuple[str, ...] = ()
    auction_codes: tuple[str, ...] = ()


class SubscriptionPlanner:
    """Allocate plugin subscription budget by execution risk priority."""

    def __init__(self, *, max_codes: int = 80) -> None:
        if not 1 <= max_codes <= 100:
            raise ValueError("subscription limit must be between 1 and 100")
        self.max_codes = max_codes

    def plan(
        self,
        *,
        exits: Sequence[str],
        positions: Sequence[str],
        buy_intents: Sequence[str] = (),
        candidates: Sequence[str] = (),
        watchlist: Sequence[str] = (),
        auction_focus: Sequence[str] = (),
        shortline_focus: Sequence[str] = (),
    ) -> SubscriptionPlan:
        groups = [
            tuple(str(code).strip().upper() for code in group if str(code).strip())
            for group in (
                exits, positions, buy_intents, candidates, watchlist,
                auction_focus, shortline_focus,
            )
        ]
        if any(FULL_CODE.fullmatch(code) is None for group in groups for code in group):
            raise ValueError("subscription codes must use 600000.SH format")
        (
            normalized_exits,
            normalized_positions,
            normalized_buy_intents,
            normalized_candidates,
            normalized_watchlist,
            normalized_auction_focus,
            normalized_shortline_focus,
        ) = groups
        ordered = list(dict.fromkeys([
            *normalized_exits,
            *normalized_positions,
            *normalized_buy_intents,
            *normalized_candidates,
            *normalized_watchlist,
            *normalized_auction_focus,
            *normalized_shortline_focus,
        ]))
        selected = tuple(ordered[: self.max_codes])
        selected_set = set(selected)
        dropped = tuple(
            code for code in dict.fromkeys(normalized_candidates)
            if code not in selected_set
        )
        return SubscriptionPlan(selected, dropped)


class CloudSubscriptionProvider:
    """Read NOVAE's signed collector plan and retain the last safe plan."""

    def __init__(
        self,
        *,
        planner: SubscriptionPlanner,
        plan_fetcher: Callable[[], dict[str, Any] | None] | None = None,
        client: httpx.Client | None = None,
        monotonic: Callable[[], float] | None = None,
        refresh_interval_seconds: float = 30.0,
    ) -> None:
        if plan_fetcher is None and client is None:
            raise ValueError("cloud subscription provider requires a plan source")
        if refresh_interval_seconds <= 0:
            raise ValueError("plan refresh interval must be positive")
        self.client = client
        self.plan_fetcher = plan_fetcher
        self.planner = planner
        self.monotonic = monotonic or __import__("time").monotonic
        self.refresh_interval_seconds = refresh_interval_seconds
        self._last = planner.plan(exits=[], positions=[], candidates=[])
        self._level2_codes: tuple[str, ...] = ()
        self._collection_plan = CollectionWorkPlan()
        self._last_refresh_at: float | None = None
        self._lock = RLock()

    @staticmethod
    def _codes(rows: Any) -> list[str]:
        if not isinstance(rows, list):
            return []
        return [
            str(row.get("fullCode") or "")
            for row in rows
            if isinstance(row, dict) and row.get("fullCode")
        ]

    def __call__(self) -> SubscriptionPlan:
        with self._lock:
            return self._refresh()

    def _refresh(self) -> SubscriptionPlan:
        try:
            if self.plan_fetcher is not None:
                now = self.monotonic()
                if (
                    self._last_refresh_at is not None
                    and now - self._last_refresh_at < self.refresh_interval_seconds
                ):
                    return self._last
                self._last_refresh_at = now
                payload = self.plan_fetcher()
                if payload is None:
                    return self._last
                realtime = payload.get("realtime")
                level2 = payload.get("level2")
                if not isinstance(realtime, dict) or not isinstance(level2, dict):
                    raise ValueError("collector plan has no subscription sections")
                codes = tuple(str(code).strip().upper() for code in realtime.get("codes", []))
                level2_codes = tuple(
                    str(code).strip().upper() for code in level2.get("codes", [])
                )
                dropped_codes = tuple(
                    str(code).strip().upper()
                    for code in realtime.get("droppedCodes", [])
                )
                close_snapshot_codes = tuple(
                    str(code).strip().upper()
                    for code in payload.get("closeSnapshotCodes", [])
                )
                candle_codes = tuple(
                    str(code).strip().upper()
                    for code in payload.get("candleCodes", [])
                )
                minute_candle_codes = tuple(
                    str(code).strip().upper()
                    for code in payload.get("minuteCandleCodes", [])
                )
                classification_codes = tuple(
                    str(code).strip().upper()
                    for code in payload.get("classificationCodes", [])
                )
                news_keywords = tuple(dict.fromkeys(
                    str(keyword).strip()
                    for keyword in payload.get("newsKeywords", [])
                    if str(keyword).strip()
                ))
                auction_codes = tuple(
                    str(code).strip().upper()
                    for code in payload.get("auctionCodes", [])
                )
                all_codes = (
                    *codes,
                    *level2_codes,
                    *dropped_codes,
                    *close_snapshot_codes,
                    *candle_codes,
                    *minute_candle_codes,
                    *classification_codes,
                    *auction_codes,
                )
                if any(FULL_CODE.fullmatch(code) is None for code in all_codes):
                    raise ValueError("collector plan contains an invalid full code")
                candle_mode = str(payload.get("candleMode") or "incremental2")
                if candle_mode not in {"backfill70", "incremental2"}:
                    raise ValueError("collector plan contains an invalid candle mode")
                catalog_due = payload.get("catalogDue", False)
                if not isinstance(catalog_due, bool):
                    raise ValueError("collector plan contains an invalid catalog flag")
                rankings_due = payload.get("rankingsDue", False)
                if not isinstance(rankings_due, bool) or len(news_keywords) > 20:
                    raise ValueError("collector plan contains invalid enrichment work")
                self._last = SubscriptionPlan(
                    codes=codes[: self.planner.max_codes],
                    dropped_candidates=dropped_codes,
                )
                self._level2_codes = level2_codes[: self.planner.max_codes]
                self._collection_plan = CollectionWorkPlan(
                    generated_at=str(payload.get("generatedAt") or ""),
                    catalog_due=catalog_due,
                    close_snapshot_codes=close_snapshot_codes,
                    candle_codes=candle_codes,
                    candle_limit=70 if candle_mode == "backfill70" else 2,
                    minute_candle_codes=minute_candle_codes[
                        : self.planner.max_codes
                    ],
                    classification_codes=classification_codes,
                    rankings_due=rankings_due,
                    news_keywords=news_keywords,
                    auction_codes=auction_codes[: self.planner.max_codes],
                )
            else:
                response = self.client.get("/api/novae/v1/quant")
                response.raise_for_status()
                dashboard = response.json()
                self._last = self.planner.plan(
                    exits=self._codes(dashboard.get("pendingExits")),
                    positions=self._codes(dashboard.get("positions")),
                    buy_intents=self._codes(dashboard.get("buyIntents")),
                    candidates=self._codes(dashboard.get("candidates")),
                )
        except (httpx.HTTPError, ValueError, TypeError):
            pass
        return self._last

    @property
    def level2_codes(self) -> tuple[str, ...]:
        with self._lock:
            return self._level2_codes

    @property
    def collection_plan(self) -> CollectionWorkPlan:
        with self._lock:
            return self._collection_plan


class RealtimeProtocolError(RuntimeError):
    pass


class SubscriptionPlanChanged(RuntimeError):
    pass


def realtime_event_key(item: dict[str, Any]) -> str:
    """Build the strongest available stable identity for a plugin event."""
    security = item.get("security") or {}
    values = item.get("values") or {}
    full_code = str(security.get("fullCode") or item.get("fullCode") or "")
    source_tick_id = str(item.get("sourceTickId") or values.get("sourceTickId") or "")
    if source_tick_id:
        return f"tick:{source_tick_id}"
    sequence_no = str(item.get("sequenceNo") or values.get("sequenceNo") or "")
    if sequence_no:
        return f"seq:{full_code}:{sequence_no}"
    raw = "|".join((
        full_code,
        str(item.get("timestampUtc") or values.get("date_time") or ""),
        str(values.get("latest") or values.get("price") or ""),
        str(values.get("transaction_volume") or values.get("volume") or ""),
        str(values.get("side") or ""),
    ))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class RealtimeCollector:
    """Stream author-published plugin WS events into signed collector batches."""

    def __init__(
        self,
        *,
        base_url: str,
        token: str | SecretStr,
        collector_id: str,
        plugin_version: str,
        uploader,
        subscription_provider: Callable[[], SubscriptionPlan],
        rest_backfill: Callable[[Sequence[str]], bool],
        clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] | None = None,
        connect: Callable[..., Awaitable[Any]] | None = None,
    ) -> None:
        self.base_url = base_url
        self._token = token if isinstance(token, SecretStr) else SecretStr(token)
        self.collector_id = collector_id
        self.plugin_version = plugin_version
        self.uploader = uploader
        self.subscription_provider = subscription_provider
        self.rest_backfill = rest_backfill
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.monotonic = monotonic or __import__("time").monotonic
        self._connect = connect
        self.buffer: list[dict[str, Any]] = []
        self.batch_started_at: float | None = None
        self.last_event_at: dict[str, datetime] = {}
        self.last_heartbeat_at: datetime | None = None
        self.rest_backfill_requested = False
        self.dropped_count = 0
        self._last_backfill_attempt = 0.0
        self._last_idle_heartbeat_at: float | None = None
        self._current_codes: tuple[str, ...] = ()

    @property
    def ws_url(self) -> str:
        parsed = urlparse(self.base_url)
        scheme = "wss" if parsed.scheme == "https" else "ws"
        return urlunparse((scheme, parsed.netloc, "/api/v2/realtime/ws", "", "", ""))

    def request(self, plan: SubscriptionPlan) -> dict[str, Any]:
        return {
            "action": "subscribe",
            "requestId": uuid4().hex,
            "kind": "realtime",
            "market": "cn-a",
            "codes": list(plan.codes),
            "fields": list(REALTIME_FIELDS),
            "capture": False,
            "maxItems": 100,
            "waitTimeoutMs": 15_000,
            "heartbeatMs": 15_000,
        }

    def handle_message(self, message: str | dict[str, Any]) -> list[dict[str, Any]]:
        try:
            envelope = json.loads(message) if isinstance(message, str) else message
        except json.JSONDecodeError as error:
            raise RealtimeProtocolError("plugin_ws_json_invalid") from error
        if not isinstance(envelope, dict):
            raise RealtimeProtocolError("plugin_ws_envelope_invalid")
        message_type = envelope.get("type")
        now = self.clock()
        if message_type == "error":
            error = envelope.get("error") or {}
            raise RealtimeProtocolError(str(error.get("code") or "plugin_ws_error"))
        if message_type in {"heartbeat", "pong"}:
            self.last_heartbeat_at = now
            return []
        if message_type != "data":
            return []
        raw_data = envelope.get("data")
        data = envelope if raw_data is None and "items" in envelope else ({} if raw_data is None else raw_data)
        if not isinstance(data, dict):
            raise RealtimeProtocolError("plugin_ws_data_invalid")
        trace_id = str(envelope.get("traceId") or uuid4().hex)
        try:
            dropped = int(data.get("droppedCount") or envelope.get("droppedCount") or 0)
        except (TypeError, ValueError) as error:
            raise RealtimeProtocolError("plugin_ws_dropped_count_invalid") from error
        if dropped < 0:
            raise RealtimeProtocolError("plugin_ws_dropped_count_invalid")
        if dropped > 0:
            self.dropped_count += dropped
            self.rest_backfill_requested = True
        items = data.get("items") or []
        if not isinstance(items, list):
            raise RealtimeProtocolError("plugin_ws_items_invalid")
        accepted: list[dict[str, Any]] = []
        first_valid = True
        for raw in items:
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            timestamp = _event_timestamp(item)
            security = item.get("security") or {}
            values = item.get("values") or {}
            full_code = str(security.get("fullCode") or item.get("fullCode") or "")
            watermark = self.last_event_at.get(full_code)
            if timestamp is None:
                self.rest_backfill_requested = True
            elif watermark is not None and timestamp < watermark:
                self.rest_backfill_requested = True
            else:
                self.last_event_at[full_code] = timestamp
            item["eventKey"] = realtime_event_key(item)
            item["droppedCount"] = dropped if first_valid else 0
            first_valid = False
            item["provenance"] = {
                "sourceTimestamp": (timestamp or now).isoformat(),
                "receivedAt": now.isoformat(),
                "freshness": "fresh" if timestamp is not None else "unknown",
                "traceId": trace_id,
                "pluginVersion": self.plugin_version,
            }
            accepted.append(item)
        if self.batch_started_at is None and accepted:
            self.batch_started_at = self.monotonic()
        accepted.sort(key=lambda item: _event_timestamp(item) or now)
        self.buffer.extend(accepted)
        return accepted

    def flush_if_due(self, *, force: bool = False) -> CollectorBatch | None:
        if not self.buffer:
            return None
        elapsed = (
            self.monotonic() - self.batch_started_at
            if self.batch_started_at is not None else 0
        )
        if not force and len(self.buffer) < 100 and elapsed < 1:
            return None
        batches: list[CollectorBatch] = []
        while self.buffer and (
            force or len(self.buffer) >= 100 or elapsed >= 1
        ):
            size = min(100, len(self.buffer))
            batch = self._batch(self.buffer[:size])
            self._queue(batch)
            del self.buffer[:size]
            batches.append(batch)
        self.batch_started_at = self.monotonic() if self.buffer else None
        return batches[0] if batches else None

    def _queue(self, batch: CollectorBatch) -> None:
        enqueue = getattr(self.uploader, "enqueue", None)
        if enqueue is not None:
            enqueue(batch)
        else:
            self.uploader.send(batch)

    async def _upload_loop(self) -> None:
        flush = getattr(self.uploader, "flush", None)
        if flush is None:
            return
        while True:
            await asyncio.to_thread(flush)
            await asyncio.sleep(1)

    def _batch(self, items: Sequence[dict[str, Any]]) -> CollectorBatch:
        now = self.clock()
        return CollectorBatch(
            batchId=str(uuid4()), collectorId=self.collector_id,
            dataset="realtime", capturedAt=now,
            pluginVersion=self.plugin_version,
            provenance=SourceProvenance(
                source="tonghuasun_plugin", sourceTimestamp=now,
                receivedAt=now, freshness="fresh", traceId=uuid4().hex,
            ),
            items=list(items),
        )

    async def stream(self) -> None:
        """Reconnect forever, backfill gaps, and upload at 100 events or 1 second."""
        connector = self._connect
        header_name = "additional_headers"
        if connector is None:
            import websockets
            connector = websockets.connect
            if int(websockets.__version__.split(".", 1)[0]) < 14:
                header_name = "extra_headers"
        attempt = 0
        first_connection = True
        upload_task = asyncio.create_task(self._upload_loop())
        try:
            while True:
                plan = await asyncio.to_thread(self.subscription_provider)
                self._current_codes = plan.codes
                if not plan.codes:
                    await self.maintain_idle_plan(
                        plan,
                        force=first_connection or self.rest_backfill_requested,
                    )
                    first_connection = False
                    attempt = 0
                    await asyncio.sleep(5)
                    continue
                try:
                    async with connector(
                        self.ws_url,
                        **{header_name: {
                            "X-Tonghuasun-Codex-Token": self._token.get_secret_value()
                        }},
                    ) as socket:
                        await socket.send(json.dumps(self.request(plan), ensure_ascii=False))
                        self.last_heartbeat_at = self.clock()
                        if first_connection or attempt > 0 or self.rest_backfill_requested:
                            self.rest_backfill_requested = True
                            self._announce_degraded("startup_or_reconnect")
                            await self._perform_backfill(plan)
                        first_connection = False
                        attempt = 0
                        last_plan_check = self.monotonic()
                        while True:
                            if upload_task.done() and upload_task.exception() is not None:
                                raise upload_task.exception()
                            try:
                                raw = await asyncio.wait_for(socket.recv(), timeout=1)
                                self.handle_message(raw)
                                if (
                                    self.clock() - self.last_heartbeat_at
                                    > timedelta(seconds=30)
                                ):
                                    self.rest_backfill_requested = True
                                    raise RealtimeProtocolError("plugin_ws_heartbeat_gap")
                                if (
                                    self.rest_backfill_requested
                                    and self.monotonic() - self._last_backfill_attempt >= 1
                                ):
                                    self._announce_degraded("event_gap")
                                    self.flush_if_due(force=True)
                                    await self._perform_backfill(plan)
                            except asyncio.TimeoutError:
                                now = self.clock()
                                if (
                                    self.last_heartbeat_at is not None
                                    and now - self.last_heartbeat_at > timedelta(seconds=30)
                                ):
                                    self.rest_backfill_requested = True
                                    raise RealtimeProtocolError("plugin_ws_heartbeat_gap")
                            if self.monotonic() - last_plan_check >= 30:
                                updated_plan = await asyncio.to_thread(
                                    self.subscription_provider
                                )
                                last_plan_check = self.monotonic()
                                if updated_plan.codes != plan.codes:
                                    raise SubscriptionPlanChanged()
                            self.flush_if_due()
                except SubscriptionPlanChanged:
                    self.flush_if_due(force=True)
                    attempt = 0
                    continue
                except (OSError, ConnectionClosed, RealtimeProtocolError) as error:
                    self.rest_backfill_requested = True
                    self.flush_if_due(force=True)
                    self._announce_degraded(type(error).__name__)
                    delay = RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
                    attempt += 1
                    await asyncio.sleep(delay)
        finally:
            upload_task.cancel()

    def _announce_degraded(self, reason: str) -> None:
        self._queue(self._batch([{
            "control": {
                "feedDegraded": True,
                "reason": reason,
                "droppedCount": self.dropped_count,
                "codes": list(self._current_codes),
            },
            "timestampUtc": self.clock().isoformat(),
        }]))

    async def maintain_idle_plan(
        self, plan: SubscriptionPlan, *, force: bool = False
    ) -> bool:
        """Publish a lightweight health batch while no securities need WS data."""
        now = self.monotonic()
        if (
            not force
            and self._last_idle_heartbeat_at is not None
            and now - self._last_idle_heartbeat_at < IDLE_HEARTBEAT_SECONDS
        ):
            return False
        completed = await self._perform_backfill(plan)
        if completed:
            self._last_idle_heartbeat_at = now
        return completed

    async def _perform_backfill(self, plan: SubscriptionPlan) -> bool:
        self._last_backfill_attempt = self.monotonic()
        try:
            completed = await asyncio.to_thread(self.rest_backfill, plan.codes)
        except (httpx.HTTPError, OSError, RuntimeError) as error:
            self.rest_backfill_requested = True
            self._announce_degraded(
                f"rest_backfill_{type(error).__name__}"
            )
            return False
        if not completed:
            return False
        self.rest_backfill_requested = False
        self._queue(self._batch([{
            "control": {
                "restBackfillCompleted": True,
                "codes": list(plan.codes),
            },
            "timestampUtc": self.clock().isoformat(),
        }]))
        return True


def _event_timestamp(item: dict[str, Any]) -> datetime | None:
    values = item.get("values") or {}
    raw = item.get("timestampUtc") or values.get("date_time") or values.get("timestamp")
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None
