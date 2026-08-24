from datetime import datetime, timezone
import hashlib
import json

from novae_api.models.universe import SecurityMasterSnapshot, StockMaster
from novae_api.storage.database import Database


class IncompleteCatalogError(RuntimeError):
    pass


def security_master_content_hash(records: list[StockMaster]) -> str:
    canonical = [
        record.model_dump(mode="json")
        for record in sorted(records, key=lambda item: item.qualified)
    ]
    payload = json.dumps(
        canonical,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class SecurityMasterStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    def publish_complete(
        self, snapshot: SecurityMasterSnapshot
    ) -> SecurityMasterSnapshot:
        if not snapshot.complete:
            raise IncompleteCatalogError("catalog snapshot is incomplete")
        if snapshot.record_count != len(snapshot.records):
            raise IncompleteCatalogError("catalog record count does not match records")
        qualified = [record.qualified for record in snapshot.records]
        if len(set(qualified)) != len(qualified):
            raise IncompleteCatalogError("catalog contains duplicate full codes")
        actual_hash = security_master_content_hash(snapshot.records)
        if actual_hash != snapshot.content_sha256:
            raise IncompleteCatalogError("catalog content hash does not match records")

        published_at = datetime.now(timezone.utc)
        with self.database.transaction(immediate=True) as connection:
            existing = connection.execute(
                """
                SELECT content_sha256, published_at
                FROM security_master_snapshots
                WHERE snapshot_id = ?
                """,
                (snapshot.snapshot_id,),
            ).fetchone()
            if existing is not None:
                if existing["content_sha256"] != actual_hash or existing["published_at"] is None:
                    raise IncompleteCatalogError("snapshot ID conflicts with stored catalog")
                stored = self.get(snapshot.snapshot_id, connection=connection)
                if stored is None:
                    raise IncompleteCatalogError("stored snapshot is unavailable")
                return stored

            connection.execute(
                """
                INSERT INTO security_master_snapshots (
                    snapshot_id, captured_at, source, plugin_version, complete,
                    partition_report_json, record_count, content_sha256, published_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, NULL)
                """,
                (
                    snapshot.snapshot_id,
                    snapshot.captured_at.isoformat(),
                    snapshot.source,
                    snapshot.plugin_version,
                    json.dumps(snapshot.partition_report, ensure_ascii=False, sort_keys=True),
                    snapshot.record_count,
                    actual_hash,
                ),
            )
            for record in snapshot.records:
                connection.execute(
                    """
                    INSERT INTO security_master_records (
                        snapshot_id, full_code, name, host_market_code, payload_json
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        snapshot.snapshot_id,
                        record.qualified,
                        record.name,
                        record.host_market_code or "",
                        record.model_dump_json(),
                    ),
                )
            connection.execute(
                """
                UPDATE security_master_snapshots
                SET published_at = ?
                WHERE snapshot_id = ?
                """,
                (published_at.isoformat(), snapshot.snapshot_id),
            )
        stored = self.get(snapshot.snapshot_id)
        if stored is None:
            raise RuntimeError("published security master could not be read")
        return stored

    def get(self, snapshot_id: str, *, connection=None) -> SecurityMasterSnapshot | None:
        owns_connection = connection is None
        if owns_connection:
            context = self.database.connection()
            connection = context.__enter__()
        try:
            row = connection.execute(
                "SELECT * FROM security_master_snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
            if row is None or row["published_at"] is None:
                return None
            record_rows = connection.execute(
                """
                SELECT payload_json FROM security_master_records
                WHERE snapshot_id = ?
                ORDER BY rowid
                """,
                (snapshot_id,),
            ).fetchall()
            return SecurityMasterSnapshot(
                snapshot_id=row["snapshot_id"],
                captured_at=datetime.fromisoformat(row["captured_at"]),
                source=row["source"],
                plugin_version=row["plugin_version"],
                complete=bool(row["complete"]),
                partition_report=json.loads(row["partition_report_json"]),
                record_count=row["record_count"],
                content_sha256=row["content_sha256"],
                records=[StockMaster.model_validate_json(item["payload_json"]) for item in record_rows],
                published_at=datetime.fromisoformat(row["published_at"]),
            )
        finally:
            if owns_connection:
                context.__exit__(None, None, None)

    def current_or_none(self) -> SecurityMasterSnapshot | None:
        with self.database.connection() as connection:
            row = connection.execute(
                """
                SELECT snapshot_id FROM security_master_snapshots
                WHERE published_at IS NOT NULL
                ORDER BY published_at DESC, rowid DESC
                LIMIT 1
                """
            ).fetchone()
        return self.get(row["snapshot_id"]) if row is not None else None

    def current(self) -> SecurityMasterSnapshot:
        snapshot = self.current_or_none()
        if snapshot is None:
            raise LookupError("no complete security master has been published")
        return snapshot

    def list_recent(self, limit: int = 2) -> list[SecurityMasterSnapshot]:
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT snapshot_id FROM security_master_snapshots
                WHERE published_at IS NOT NULL
                ORDER BY published_at DESC, rowid DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [snapshot for row in rows if (snapshot := self.get(row["snapshot_id"])) is not None]
