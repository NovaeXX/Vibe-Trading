from datetime import datetime
import hashlib
import json
import sqlite3

from novae_api.models.collector import CollectorBatch
from novae_api.storage.database import Database


class CollectorBatchConflict(RuntimeError):
    pass


def _payload_json(batch: CollectorBatch) -> str:
    return json.dumps(
        batch.model_dump(mode="json", by_alias=True),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


class CollectorBatchStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    def claim_nonce(
        self, collector_id: str, nonce: str, *, expires_at: datetime
    ) -> bool:
        try:
            with self.database.transaction(immediate=True) as connection:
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

    def insert_once(self, batch: CollectorBatch) -> CollectorBatch:
        payload = _payload_json(batch)
        payload_sha256 = hashlib.sha256(payload.encode("utf-8")).hexdigest()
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
