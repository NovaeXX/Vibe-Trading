from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from novae_collector.models import CollectorBatch


_BACKOFF_SECONDS = (1, 2, 5, 10, 30, 60)


@dataclass(frozen=True, slots=True)
class StoredBatch:
    batch_id: str
    payload: bytes
    attempt_count: int
    next_attempt_at: datetime
    created_at: datetime


class SpoolConflict(RuntimeError):
    pass


class Spool:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS spool_batches (
                    batch_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _payload(batch: CollectorBatch) -> str:
        return json.dumps(
            batch.model_dump(mode="json", by_alias=True),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )

    @staticmethod
    def _stored(row: sqlite3.Row) -> StoredBatch:
        return StoredBatch(
            batch_id=row["batch_id"],
            payload=row["payload_json"].encode("utf-8"),
            attempt_count=row["attempt_count"],
            next_attempt_at=datetime.fromisoformat(row["next_attempt_at"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def enqueue(self, batch: CollectorBatch, *, now: datetime) -> StoredBatch:
        payload = self._payload(batch)
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT payload_json FROM spool_batches WHERE batch_id = ?",
                (batch.batch_id,),
            ).fetchone()
            if existing is not None and existing["payload_json"] != payload:
                raise SpoolConflict("batch ID already has a different payload")
            connection.execute(
                """
                INSERT OR IGNORE INTO spool_batches (
                    batch_id, payload_json, attempt_count, next_attempt_at, created_at
                ) VALUES (?, ?, 0, ?, ?)
                """,
                (batch.batch_id, payload, now.isoformat(), now.isoformat()),
            )
        stored = self.get(batch.batch_id)
        if stored is None:
            raise RuntimeError("failed to enqueue collector batch")
        return stored

    def get(self, batch_id: str) -> StoredBatch | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM spool_batches WHERE batch_id = ?", (batch_id,)
            ).fetchone()
        return self._stored(row) if row is not None else None

    def due(self, *, now: datetime, limit: int = 100) -> list[StoredBatch]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM spool_batches
                ORDER BY rowid
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        due: list[StoredBatch] = []
        for row in rows:
            stored = self._stored(row)
            if stored.next_attempt_at > now:
                break
            due.append(stored)
        return due

    def mark_failed(self, batch_id: str, *, now: datetime) -> StoredBatch:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT attempt_count FROM spool_batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()
            if row is None:
                raise KeyError(batch_id)
            attempt_count = int(row["attempt_count"]) + 1
            delay = _BACKOFF_SECONDS[min(attempt_count - 1, len(_BACKOFF_SECONDS) - 1)]
            next_attempt_at = datetime.fromtimestamp(now.timestamp() + delay, tz=now.tzinfo)
            connection.execute(
                """
                UPDATE spool_batches
                SET attempt_count = ?, next_attempt_at = ?
                WHERE batch_id = ?
                """,
                (attempt_count, next_attempt_at.isoformat(), batch_id),
            )
        stored = self.get(batch_id)
        if stored is None:
            raise RuntimeError("failed to update collector batch retry")
        return stored

    def ack(self, batch_id: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM spool_batches WHERE batch_id = ?", (batch_id,))
