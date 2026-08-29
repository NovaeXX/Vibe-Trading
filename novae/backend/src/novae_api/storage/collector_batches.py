from datetime import date, datetime
import hashlib
import json
import sqlite3
from zoneinfo import ZoneInfo

from novae_api.models.collector import CollectorBatch, CollectorDataset
from novae_api.storage.database import Database


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class CollectorBatchConflict(RuntimeError):
    pass


def _payload_json(batch: CollectorBatch) -> str:
    return json.dumps(
        batch.model_dump(mode="json", by_alias=True),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _scope_entries(batch: CollectorBatch) -> set[tuple[str, str]]:
    entries: set[tuple[str, str]] = set()
    for item in batch.items:
        security = item.get("security")
        if isinstance(security, dict):
            full_code = str(security.get("fullCode") or "").strip()
            if full_code:
                entries.add(("symbol", full_code))
                if batch.dataset is CollectorDataset.CANDLE:
                    period = item.get("period")
                    period = 7 if period in (None, "") else period
                    entries.add(("symbol_period", f"{full_code}|{period}"))
                if batch.dataset is CollectorDataset.CLASSIFICATION:
                    kind = str(item.get("classificationKind") or "").strip()
                    if kind in {"block", "industry"}:
                        entries.add((
                            "symbol_classification", f"{full_code}|{kind}"
                        ))
        if batch.dataset is CollectorDataset.WENCAI:
            query_text = str(item.get("queryText") or "").strip()
            if query_text:
                entries.add(("query", query_text))
                signal_date = batch.captured_at.astimezone(SHANGHAI_TZ).date()
                entries.add(("query_date", f"{signal_date.isoformat()}|{query_text}"))
    return entries


class CollectorBatchStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    def claim_nonce(
        self,
        collector_id: str,
        nonce: str,
        *,
        expires_at: datetime,
        now: datetime | None = None,
    ) -> bool:
        try:
            with self.database.transaction(immediate=True) as connection:
                if now is not None:
                    connection.execute(
                        "DELETE FROM collector_nonces WHERE expires_at < ?",
                        (now.isoformat(),),
                    )
                connection.execute(
                    """
                    INSERT INTO collector_nonces (collector_id, nonce, expires_at)
                    VALUES (?, ?, ?)
                    """,
                    (collector_id, nonce, expires_at.isoformat()),
                )
        except sqlite3.IntegrityError:
            return False
        return True

    def insert_once(
        self, batch: CollectorBatch, *, payload_bytes: bytes | None = None
    ) -> CollectorBatch:
        exact_bytes = payload_bytes or _payload_json(batch).encode("utf-8")
        try:
            payload = exact_bytes.decode("utf-8")
            transported = CollectorBatch.model_validate_json(payload)
        except (UnicodeDecodeError, ValueError) as error:
            raise CollectorBatchConflict("collector payload is not valid UTF-8 JSON") from error
        if transported != batch:
            raise CollectorBatchConflict("collector payload does not match validated batch")
        payload_sha256 = hashlib.sha256(exact_bytes).hexdigest()
        with self.database.transaction(immediate=True) as connection:
            existing = connection.execute(
                """
                SELECT payload_sha256, payload_json
                FROM collector_batches
                WHERE batch_id = ?
                """,
                (batch.batch_id,),
            ).fetchone()
            if existing is not None:
                if payload_bytes is None:
                    existing_batch = CollectorBatch.model_validate_json(
                        existing["payload_json"]
                    )
                    if existing_batch == batch:
                        return existing_batch
                elif existing["payload_sha256"] == payload_sha256:
                    return CollectorBatch.model_validate_json(existing["payload_json"])
                if existing["payload_sha256"] != payload_sha256:
                    raise CollectorBatchConflict(
                        "collector batch ID already has a different payload"
                    )
                return CollectorBatch.model_validate_json(existing["payload_json"])

            connection.execute(
                """
                INSERT INTO collector_batches (
                    batch_id, collector_id, dataset, captured_at, plugin_version,
                    group_id, partition_name, part_index, part_count, trace_id,
                    payload_sha256, payload_json, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch.batch_id,
                    batch.collector_id,
                    batch.dataset.value,
                    batch.captured_at.isoformat(),
                    batch.plugin_version,
                    batch.group_id,
                    batch.partition,
                    batch.part_index,
                    batch.part_count,
                    batch.provenance.trace_id,
                    payload_sha256,
                    payload,
                    batch.provenance.received_at.isoformat(),
                ),
            )
            connection.executemany(
                """
                INSERT INTO collector_batch_scopes (
                    batch_id, dataset, scope_kind, scope_key
                ) VALUES (?, ?, ?, ?)
                """,
                [
                    (batch.batch_id, batch.dataset.value, kind, key)
                    for kind, key in _scope_entries(batch)
                ],
            )
        return batch

    def get(self, batch_id: str) -> CollectorBatch | None:
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT payload_json FROM collector_batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()
        if row is None:
            return None
        return CollectorBatch.model_validate_json(row["payload_json"])

    def latest(
        self, dataset: CollectorDataset | str
    ) -> CollectorBatch | None:
        """Return the newest accepted batch for exactly one dataset."""
        dataset_value = (
            dataset.value if isinstance(dataset, CollectorDataset) else dataset
        )
        with self.database.connection() as connection:
            row = connection.execute(
                """
                SELECT payload_json FROM collector_batches
                WHERE dataset = ?
                ORDER BY captured_at DESC, received_at DESC, batch_id DESC
                LIMIT 1
                """,
                (dataset_value,),
            ).fetchone()
        if row is None:
            return None
        return CollectorBatch.model_validate_json(row["payload_json"])

    def recent(
        self,
        dataset: CollectorDataset | str,
        *,
        limit: int = 1000,
    ) -> list[CollectorBatch]:
        """Return recent batches so independently scoped uploads remain visible."""
        if not 1 <= limit <= 10_000:
            raise ValueError("recent batch limit must be between 1 and 10000")
        dataset_value = (
            dataset.value if isinstance(dataset, CollectorDataset) else dataset
        )
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT payload_json FROM collector_batches
                WHERE dataset = ?
                ORDER BY captured_at DESC, received_at DESC, batch_id DESC
                LIMIT ?
                """,
                (dataset_value, limit),
            ).fetchall()
        return [
            CollectorBatch.model_validate_json(row["payload_json"])
            for row in rows
        ]

    def recent_for_symbol(
        self,
        dataset: CollectorDataset | str,
        full_code: str,
        *,
        limit: int = 20,
    ) -> list[CollectorBatch]:
        """Find recent batches containing one exact standardized security code."""
        if not 1 <= limit <= 1000:
            raise ValueError("scoped batch limit must be between 1 and 1000")
        dataset_value = (
            dataset.value if isinstance(dataset, CollectorDataset) else dataset
        )
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT batch.payload_json
                FROM collector_batch_scopes AS scope
                JOIN collector_batches AS batch ON batch.batch_id = scope.batch_id
                WHERE scope.dataset = ?
                  AND scope.scope_kind = 'symbol'
                  AND scope.scope_key = ?
                ORDER BY batch.captured_at DESC, batch.received_at DESC,
                         batch.batch_id DESC
                LIMIT ?
                """,
                (dataset_value, full_code, limit),
            ).fetchall()
        return [
            CollectorBatch.model_validate_json(row["payload_json"])
            for row in rows
        ]

    def recent_for_symbols(
        self,
        dataset: CollectorDataset | str,
        full_codes: list[str],
        *,
        limit: int = 20,
        max_batches: int = 20_000,
    ) -> list[CollectorBatch]:
        """Find and deduplicate batches for many exact security codes at once."""
        keys = list(dict.fromkeys(code.strip() for code in full_codes if code.strip()))
        if not keys:
            return []
        if (
            len(keys) > 10_000
            or not 1 <= limit <= 100
            or not len(keys) <= max_batches <= 20_000
        ):
            raise ValueError("bulk scope query exceeds 10000 items")
        dataset_value = (
            dataset.value if isinstance(dataset, CollectorDataset) else dataset
        )
        placeholders = ",".join("?" for _ in keys)
        with self.database.connection() as connection:
            rows = connection.execute(
                f"""
                WITH ranked_scopes AS (
                    SELECT scope.batch_id,
                           ROW_NUMBER() OVER (
                               PARTITION BY scope.scope_key
                               ORDER BY batch.captured_at DESC,
                                        batch.received_at DESC,
                                        batch.batch_id DESC
                           ) AS scope_rank
                    FROM collector_batch_scopes AS scope
                    JOIN collector_batches AS batch
                      ON batch.batch_id = scope.batch_id
                    WHERE scope.dataset = ?
                      AND scope.scope_kind = 'symbol'
                      AND scope.scope_key IN ({placeholders})
                )
                , selected_batches AS (
                    SELECT ranked.batch_id, MIN(ranked.scope_rank) AS first_rank,
                           batch.captured_at, batch.received_at
                    FROM ranked_scopes AS ranked
                    JOIN collector_batches AS batch
                      ON batch.batch_id = ranked.batch_id
                    WHERE ranked.scope_rank <= ?
                    GROUP BY ranked.batch_id
                    ORDER BY first_rank ASC, batch.captured_at DESC,
                             batch.received_at DESC, ranked.batch_id DESC
                    LIMIT ?
                )
                SELECT batch.payload_json, batch.captured_at,
                       batch.received_at, batch.batch_id
                FROM selected_batches AS selected
                JOIN collector_batches AS batch
                  ON batch.batch_id = selected.batch_id
                ORDER BY batch.captured_at DESC, batch.received_at DESC,
                         batch.batch_id DESC
                """,
                (dataset_value, *keys, limit, max_batches),
            ).fetchall()
        return [
            CollectorBatch.model_validate_json(row["payload_json"])
            for row in rows
        ]

    def recent_for_query(
        self, query_text: str, *, limit: int = 20
    ) -> list[CollectorBatch]:
        """Find recent Wencai batches with an exact persisted query identity."""
        if not 1 <= limit <= 1000:
            raise ValueError("scoped batch limit must be between 1 and 1000")
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT batch.payload_json
                FROM collector_batch_scopes AS scope
                JOIN collector_batches AS batch ON batch.batch_id = scope.batch_id
                WHERE scope.dataset = 'wencai'
                  AND scope.scope_kind = 'query'
                  AND scope.scope_key = ?
                ORDER BY batch.captured_at DESC, batch.received_at DESC,
                         batch.batch_id DESC
                LIMIT ?
                """,
                (query_text, limit),
            ).fetchall()
        return [
            CollectorBatch.model_validate_json(row["payload_json"])
            for row in rows
        ]

    def for_query_date(
        self, query_text: str, signal_date: date
    ) -> list[CollectorBatch]:
        """Return the exact immutable Wencai snapshot scope for one signal date."""
        scope_key = f"{signal_date.isoformat()}|{query_text.strip()}"
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT batch.payload_json
                FROM collector_batch_scopes AS scope
                JOIN collector_batches AS batch ON batch.batch_id = scope.batch_id
                WHERE scope.dataset = 'wencai'
                  AND scope.scope_kind = 'query_date'
                  AND scope.scope_key = ?
                ORDER BY batch.captured_at DESC, batch.received_at DESC,
                         batch.batch_id DESC
                """,
                (scope_key,),
            ).fetchall()
        return [
            CollectorBatch.model_validate_json(row["payload_json"])
            for row in rows
        ]

    def list_group(self, group_id: str) -> list[CollectorBatch]:
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT payload_json FROM collector_batches
                WHERE group_id = ?
                ORDER BY part_index, batch_id
                """,
                (group_id,),
            ).fetchall()
        return [CollectorBatch.model_validate_json(row["payload_json"]) for row in rows]
