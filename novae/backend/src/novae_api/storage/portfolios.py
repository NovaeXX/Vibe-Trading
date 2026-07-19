from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from novae_api.storage.database import Database


@dataclass(frozen=True, slots=True)
class StoredPortfolioPosition:
    id: str
    market: str
    symbol: str
    name: str
    quantity: float
    average_cost: float
    created_at: datetime
    updated_at: datetime


class PortfolioStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list_positions(self, owner_id: str) -> list[StoredPortfolioPosition]:
        owner = self._owner(owner_id)
        with self._database.connection() as connection:
            rows = connection.execute(
                """
                SELECT id, market, symbol, name, quantity, average_cost,
                       created_at, updated_at
                FROM portfolio_positions
                WHERE owner_id = ?
                ORDER BY updated_at DESC, market ASC, symbol ASC
                """,
                (owner,),
            ).fetchall()
        return [self._position(row) for row in rows]

    def get(
        self,
        owner_id: str,
        *,
        market: str,
        symbol: str,
    ) -> StoredPortfolioPosition | None:
        owner = self._owner(owner_id)
        with self._database.connection() as connection:
            row = connection.execute(
                """
                SELECT id, market, symbol, name, quantity, average_cost,
                       created_at, updated_at
                FROM portfolio_positions
                WHERE owner_id = ? AND market = ? AND symbol = ?
                """,
                (owner, market, symbol),
            ).fetchone()
        return self._position(row) if row is not None else None

    def upsert(
        self,
        owner_id: str,
        *,
        market: str,
        symbol: str,
        name: str,
        quantity: float,
        average_cost: float,
    ) -> StoredPortfolioPosition:
        owner = self._owner(owner_id)
        normalized_market = market.strip().upper()
        normalized_symbol = symbol.strip().upper()
        normalized_name = name.strip()
        if normalized_market not in {"A", "US", "KR", "JP"}:
            raise ValueError("market is invalid")
        if not normalized_symbol:
            raise ValueError("symbol cannot be empty")
        if not normalized_name:
            raise ValueError("name cannot be empty")
        if quantity <= 0:
            raise ValueError("quantity must be greater than zero")
        if average_cost <= 0:
            raise ValueError("average cost must be greater than zero")

        now = datetime.now(timezone.utc).isoformat()
        position_id = uuid4().hex
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO portfolio_positions (
                    id, owner_id, market, symbol, name, quantity,
                    average_cost, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, market, symbol) DO UPDATE SET
                    name = excluded.name,
                    quantity = excluded.quantity,
                    average_cost = excluded.average_cost,
                    updated_at = excluded.updated_at
                """,
                (
                    position_id,
                    owner,
                    normalized_market,
                    normalized_symbol,
                    normalized_name,
                    float(quantity),
                    float(average_cost),
                    now,
                    now,
                ),
            )
            row = connection.execute(
                """
                SELECT id, market, symbol, name, quantity, average_cost,
                       created_at, updated_at
                FROM portfolio_positions
                WHERE owner_id = ? AND market = ? AND symbol = ?
                """,
                (owner, normalized_market, normalized_symbol),
            ).fetchone()
        return self._position(row)

    def remove(self, owner_id: str, *, market: str, symbol: str) -> None:
        owner = self._owner(owner_id)
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                DELETE FROM portfolio_positions
                WHERE owner_id = ? AND market = ? AND symbol = ?
                """,
                (owner, market.strip().upper(), symbol.strip().upper()),
            )

    @staticmethod
    def _owner(owner_id: str) -> str:
        owner = owner_id.strip()
        if not owner:
            raise ValueError("owner id cannot be empty")
        return owner

    @staticmethod
    def _position(row) -> StoredPortfolioPosition:
        return StoredPortfolioPosition(
            id=row["id"],
            market=row["market"],
            symbol=row["symbol"],
            name=row["name"],
            quantity=float(row["quantity"]),
            average_cost=float(row["average_cost"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
