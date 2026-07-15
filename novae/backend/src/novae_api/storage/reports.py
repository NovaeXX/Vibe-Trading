import json
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4

from novae_api.models.news_report import DailyNewsReportContent
from novae_api.models.report import ReportStatus, ReportVersion
from novae_api.storage.database import Database


def _storage_time(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("report datetime must include timezone")
    return value.astimezone(timezone.utc).isoformat()


def _row_to_report(row: sqlite3.Row) -> ReportVersion:
    return ReportVersion(
        id=row["id"],
        owner_id=row["owner_id"],
        report_type=row["report_type"],
        content_hash=row["content_hash"],
        status=ReportStatus(row["status"]),
        content_markdown=row["content_markdown"],
        content=(
            DailyNewsReportContent.model_validate(json.loads(row["content_json"]))
            if row["content_json"]
            else None
        ),
        data_as_of=datetime.fromisoformat(row["data_as_of"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        metadata=json.loads(row["metadata_json"] or "{}"),
    )


class ReportStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save_succeeded(
        self,
        owner_id: str,
        *,
        report_type: str,
        content_hash: str,
        content_markdown: str,
        content: DailyNewsReportContent | None = None,
        data_as_of: datetime,
        metadata: dict,
        created_at: datetime | None = None,
    ) -> ReportVersion:
        owner = owner_id.strip()
        kind = report_type.strip()
        markdown = content_markdown.strip()
        if not owner or not kind or not content_hash.strip() or not markdown:
            raise ValueError("report owner, type, hash and content are required")
        created = created_at or datetime.now(timezone.utc)
        report_id = uuid4().hex
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO report_versions (
                    id, owner_id, report_type, content_hash, status,
                    content_markdown, content_json, data_as_of, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, 'succeeded', ?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, report_type, content_hash) DO NOTHING
                """,
                (
                    report_id,
                    owner,
                    kind,
                    content_hash.strip(),
                    markdown,
                    (
                        json.dumps(
                            content.model_dump(mode="json"),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        if content is not None
                        else None
                    ),
                    _storage_time(data_as_of),
                    json.dumps(metadata, ensure_ascii=False, separators=(",", ":")),
                    _storage_time(created),
                ),
            )
            row = connection.execute(
                """
                SELECT * FROM report_versions
                WHERE owner_id = ? AND report_type = ? AND content_hash = ?
                """,
                (owner, kind, content_hash.strip()),
            ).fetchone()
        return _row_to_report(row)

    def latest(self, owner_id: str, *, report_type: str) -> ReportVersion | None:
        with self._database.connection() as connection:
            row = connection.execute(
                """
                SELECT * FROM report_versions
                WHERE owner_id = ? AND report_type = ? AND status = 'succeeded'
                ORDER BY created_at DESC, rowid DESC
                LIMIT 1
                """,
                (owner_id.strip(), report_type.strip()),
            ).fetchone()
        return _row_to_report(row) if row is not None else None

    def get(self, owner_id: str, report_id: str) -> ReportVersion | None:
        with self._database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM report_versions WHERE owner_id = ? AND id = ?",
                (owner_id.strip(), report_id.strip()),
            ).fetchone()
        return _row_to_report(row) if row is not None else None

    def history(
        self,
        owner_id: str,
        *,
        report_type: str,
        limit: int = 50,
        query: str | None = None,
    ) -> list[ReportVersion]:
        if not 1 <= limit <= 200:
            raise ValueError("report history limit must be between 1 and 200")
        sql = """
            SELECT * FROM report_versions
            WHERE owner_id = ? AND report_type = ? AND status = 'succeeded'
        """
        parameters: list[str | int] = [owner_id.strip(), report_type.strip()]
        normalized_query = (query or "").strip()
        if normalized_query:
            sql += (
                " AND (content_markdown LIKE ? OR content_json LIKE ? "
                "OR metadata_json LIKE ?)"
            )
            pattern = f"%{normalized_query}%"
            parameters.extend((pattern, pattern, pattern))
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        parameters.append(limit)
        with self._database.connection() as connection:
            rows = connection.execute(sql, parameters).fetchall()
        return [_row_to_report(row) for row in rows]
