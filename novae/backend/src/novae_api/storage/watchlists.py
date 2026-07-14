from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from novae_api.storage.database import Database

DEFAULT_MARKET = "A"
DEFAULT_NAME = "默认自选"


@dataclass(frozen=True, slots=True)
class StoredWatchlistItem:
    market: str
    symbol: str
    name: str
    added_at: datetime

    @property
    def code(self) -> str:
        """Deprecated A-share compatibility accessor."""
        return self.symbol


class WatchlistStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list_items(self, owner_id: str) -> list[StoredWatchlistItem]:
        with self._database.transaction(immediate=True) as connection:
            watchlist_id = self._ensure_default(connection, owner_id)
            rows = connection.execute(
                """
                SELECT market, symbol, name, added_at
                FROM watchlist_items
                WHERE watchlist_id = ?
                ORDER BY added_at DESC, market ASC, symbol ASC
                """,
                (watchlist_id,),
            ).fetchall()
        return [
            StoredWatchlistItem(
                market=row["market"],
                symbol=row["symbol"],
                name=row["name"],
                added_at=datetime.fromisoformat(row["added_at"]),
            )
            for row in rows
        ]

    def add(
        self,
        owner_id: str,
        *,
        market: str = DEFAULT_MARKET,
        symbol: str | None = None,
        name: str,
        code: str | None = None,
    ) -> StoredWatchlistItem:
        if symbol is None:
            if code is None:
                raise TypeError("symbol is required")
            symbol = code
        elif code is not None:
            raise TypeError("use symbol instead of code")
        now = datetime.now(timezone.utc).isoformat()
        with self._database.transaction(immediate=True) as connection:
            watchlist_id = self._ensure_default(connection, owner_id)
            connection.execute(
                """
                INSERT INTO watchlist_items (watchlist_id, market, symbol, name, added_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(watchlist_id, market, symbol) DO UPDATE SET name = excluded.name
                """,
                (watchlist_id, market, symbol, name, now),
            )
            row = connection.execute(
                """
                SELECT market, symbol, name, added_at
                FROM watchlist_items
                WHERE watchlist_id = ? AND market = ? AND symbol = ?
                """,
                (watchlist_id, market, symbol),
            ).fetchone()
        return StoredWatchlistItem(
            market=row["market"],
            symbol=row["symbol"],
            name=row["name"],
            added_at=datetime.fromisoformat(row["added_at"]),
        )

    def remove(
        self,
        owner_id: str,
        *,
        market: str = DEFAULT_MARKET,
        symbol: str | None = None,
        code: str | None = None,
    ) -> None:
        if symbol is None:
            if code is None:
                raise TypeError("symbol is required")
            symbol = code
        elif code is not None:
            raise TypeError("use symbol instead of code")
        with self._database.transaction(immediate=True) as connection:
            watchlist_id = self._ensure_default(connection, owner_id)
            connection.execute(
                """
                DELETE FROM watchlist_items
                WHERE watchlist_id = ? AND market = ? AND symbol = ?
                """,
                (watchlist_id, market, symbol),
            )

    @staticmethod
    def _ensure_default(connection, owner_id: str) -> str:
        normalized_owner = owner_id.strip()
        if not normalized_owner:
            raise ValueError("owner id cannot be empty")
        row = connection.execute(
            """
            SELECT id FROM watchlists
            WHERE owner_id = ? AND market = ? AND name = ?
            """,
            (normalized_owner, DEFAULT_MARKET, DEFAULT_NAME),
        ).fetchone()
        if row is not None:
            return row["id"]
        watchlist_id = uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        connection.execute(
            """
            INSERT INTO watchlists (id, owner_id, name, market, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (watchlist_id, normalized_owner, DEFAULT_NAME, DEFAULT_MARKET, now, now),
        )
        return watchlist_id
