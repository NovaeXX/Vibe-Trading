from datetime import datetime

from novae_api.storage.database import Database


class KlineRequestStore:
    """Keep the newest on-demand plugin K-line request per symbol and period."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def request(
        self, full_code: str, *, period: int, requested_at: datetime
    ) -> None:
        if requested_at.tzinfo is None or requested_at.utcoffset() is None:
            raise ValueError("K-line request timestamp must be timezone-aware")
        if not 2 <= period <= 9:
            raise ValueError("K-line period must be between 2 and 9")
        with self.database.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO kline_collection_requests (
                    full_code, period, requested_at
                ) VALUES (?, ?, ?)
                ON CONFLICT(full_code, period) DO UPDATE SET
                    requested_at = excluded.requested_at
                """,
                (full_code, period, requested_at.isoformat()),
            )

    def recent(
        self, *, period: int, since: datetime, limit: int = 100
    ) -> list[str]:
        if since.tzinfo is None or since.utcoffset() is None:
            raise ValueError("K-line request boundary must be timezone-aware")
        if not 1 <= limit <= 1_000:
            raise ValueError("K-line request limit must be between 1 and 1000")
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT full_code
                FROM kline_collection_requests
                WHERE period = ? AND requested_at >= ?
                ORDER BY requested_at DESC, full_code ASC
                LIMIT ?
                """,
                (period, since.isoformat(), limit),
            ).fetchall()
        return [str(row["full_code"]) for row in rows]
