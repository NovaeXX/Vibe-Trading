import json
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4

from novae_api.models.auction import (
    AuctionExecutionEvent,
    AuctionExecutionState,
    AuctionSignal,
    AuctionSimulatedTrade,
    AuctionTradeEvent,
    AuctionTradeEventKind,
    AuctionTradeState,
)
from novae_api.storage.database import Database


def _storage_time(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("auction datetime must include timezone")
    return value.astimezone(timezone.utc).isoformat()


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _row_to_trade(row: sqlite3.Row) -> AuctionSimulatedTrade:
    return AuctionSimulatedTrade(
        id=row["id"],
        signal_id=row["signal_id"],
        strategy_version=row["strategy_version"],
        code=row["code"],
        exchange=row["exchange"],
        name=row["name"],
        state=AuctionTradeState(row["state"]),
        entry_timestamp=datetime.fromisoformat(row["entry_timestamp"]),
        entry_price=float(row["entry_price"]),
        highest_price=float(row["highest_price"]),
        mark_price=float(row["mark_price"]) if row["mark_price"] is not None else None,
        mark_return_pct=(
            float(row["mark_return_pct"])
            if row["mark_return_pct"] is not None
            else None
        ),
        mark_timestamp=(
            datetime.fromisoformat(row["mark_timestamp"])
            if row["mark_timestamp"]
            else None
        ),
        weakness_confirmations=int(row["weakness_confirmations"]),
        pending_exit_reason=row["pending_exit_reason"],
        exit_timestamp=(
            datetime.fromisoformat(row["exit_timestamp"])
            if row["exit_timestamp"]
            else None
        ),
        exit_price=float(row["exit_price"]) if row["exit_price"] is not None else None,
        exit_reason=row["exit_reason"],
        return_pct=(
            float(row["return_pct"]) if row["return_pct"] is not None else None
        ),
        holding_trade_days=int(row["holding_trade_days"]),
        last_evaluated_at=(
            datetime.fromisoformat(row["last_evaluated_at"])
            if row["last_evaluated_at"]
            else None
        ),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def _row_to_event(row: sqlite3.Row) -> AuctionTradeEvent:
    return AuctionTradeEvent(
        id=row["id"],
        trade_id=row["trade_id"],
        kind=AuctionTradeEventKind(row["kind"]),
        source_timestamp=datetime.fromisoformat(row["source_timestamp"]),
        reference_price=(
            float(row["reference_price"])
            if row["reference_price"] is not None
            else None
        ),
        reason=row["reason"],
        evidence=json.loads(row["evidence_json"]),
        created_at=datetime.fromisoformat(row["created_at"]),
    )


class AuctionTradeStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def create_from_allow(
        self,
        signal: AuctionSignal,
        event: AuctionExecutionEvent,
    ) -> AuctionSimulatedTrade:
        if event.state is not AuctionExecutionState.ALLOW:
            raise ValueError("simulated trade entry requires an ALLOW event")
        if event.signal_id != signal.id:
            raise ValueError("signal and execution event must match")
        if event.reference_price is None:
            raise ValueError("ALLOW event requires a reference price")

        trade_id = uuid4().hex
        created_at = event.created_at
        with self._database.transaction(immediate=True) as connection:
            cursor = connection.execute(
                """
                INSERT INTO auction_simulated_trades (
                    id, signal_id, strategy_version, code, exchange, name, state,
                    entry_timestamp, entry_price, highest_price,
                    weakness_confirmations, holding_trade_days,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, 0, 0, ?, ?)
                ON CONFLICT(signal_id) DO NOTHING
                """,
                (
                    trade_id,
                    signal.id,
                    signal.strategy_version,
                    signal.code,
                    signal.exchange,
                    signal.name,
                    _storage_time(event.source_timestamp),
                    event.reference_price,
                    event.reference_price,
                    _storage_time(created_at),
                    _storage_time(created_at),
                ),
            )
            row = connection.execute(
                "SELECT * FROM auction_simulated_trades WHERE signal_id = ?",
                (signal.id,),
            ).fetchone()
            if cursor.rowcount:
                connection.execute(
                    """
                    INSERT INTO auction_trade_events (
                        id, trade_id, kind, source_timestamp, reference_price,
                        reason, evidence_json, created_at
                    ) VALUES (?, ?, 'entry', ?, ?, ?, ?, ?)
                    """,
                    (
                        uuid4().hex,
                        row["id"],
                        _storage_time(event.source_timestamp),
                        event.reference_price,
                        event.reason,
                        _json(event.payload),
                        _storage_time(created_at),
                    ),
                )
        return _row_to_trade(row)

    def get_for_signal(self, signal_id: str) -> AuctionSimulatedTrade | None:
        with self._database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM auction_simulated_trades WHERE signal_id = ?",
                (signal_id,),
            ).fetchone()
        return _row_to_trade(row) if row is not None else None

    def list_open(self, strategy_version: str | None = None) -> list[AuctionSimulatedTrade]:
        clauses = ["state IN ('open', 'exit_pending')"]
        parameters: list[str] = []
        if strategy_version is not None:
            clauses.append("strategy_version = ?")
            parameters.append(strategy_version)
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM auction_simulated_trades
                WHERE {' AND '.join(clauses)}
                ORDER BY entry_timestamp ASC, code ASC
                """,
                parameters,
            ).fetchall()
        return [_row_to_trade(row) for row in rows]

    def list_trades(
        self,
        strategy_version: str | None = None,
        *,
        limit: int | None = None,
    ) -> list[AuctionSimulatedTrade]:
        parameters: list[object] = []
        where = ""
        if strategy_version is not None:
            where = " WHERE strategy_version = ?"
            parameters.append(strategy_version)
        limit_sql = ""
        if limit is not None:
            limit_sql = " LIMIT ?"
            parameters.append(limit)
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM auction_simulated_trades{where}
                ORDER BY entry_timestamp DESC, code ASC{limit_sql}
                """,
                parameters,
            ).fetchall()
        return [_row_to_trade(row) for row in rows]

    def list_events(self, trade_id: str) -> list[AuctionTradeEvent]:
        with self._database.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM auction_trade_events
                WHERE trade_id = ?
                ORDER BY source_timestamp ASC, created_at ASC
                """,
                (trade_id,),
            ).fetchall()
        return [_row_to_event(row) for row in rows]

    def append_event(self, event: AuctionTradeEvent) -> AuctionTradeEvent:
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO auction_trade_events (
                    id, trade_id, kind, source_timestamp, reference_price,
                    reason, evidence_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_id, kind, source_timestamp, reason) DO NOTHING
                """,
                (
                    event.id,
                    event.trade_id,
                    event.kind.value,
                    _storage_time(event.source_timestamp),
                    event.reference_price,
                    event.reason,
                    _json(event.evidence),
                    _storage_time(event.created_at),
                ),
            )
            row = connection.execute(
                """
                SELECT * FROM auction_trade_events
                WHERE trade_id = ? AND kind = ? AND source_timestamp = ? AND reason = ?
                """,
                (
                    event.trade_id,
                    event.kind.value,
                    _storage_time(event.source_timestamp),
                    event.reason,
                ),
            ).fetchone()
        return _row_to_event(row)

    def update_monitor_state(
        self,
        trade_id: str,
        *,
        highest_price: float,
        mark_price: float,
        mark_timestamp: datetime,
        weakness_confirmations: int,
        pending_exit_reason: str | None,
        state: AuctionTradeState,
        evaluated_at: datetime,
        holding_trade_days: int,
    ) -> AuctionSimulatedTrade:
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                UPDATE auction_simulated_trades
                SET highest_price = ?, mark_price = ?,
                    mark_return_pct = ROUND((? / entry_price - 1) * 100, 4),
                    mark_timestamp = ?, weakness_confirmations = ?,
                    pending_exit_reason = ?, state = ?,
                    last_evaluated_at = ?,
                    holding_trade_days = ?, updated_at = ?
                WHERE id = ? AND state != 'closed'
                """,
                (
                    highest_price,
                    mark_price,
                    mark_price,
                    _storage_time(mark_timestamp),
                    weakness_confirmations,
                    pending_exit_reason,
                    state.value,
                    _storage_time(evaluated_at),
                    holding_trade_days,
                    _storage_time(evaluated_at),
                    trade_id,
                ),
            )
            row = connection.execute(
                "SELECT * FROM auction_simulated_trades WHERE id = ?",
                (trade_id,),
            ).fetchone()
        if row is None:
            raise KeyError(trade_id)
        return _row_to_trade(row)

    def close_trade(
        self,
        trade_id: str,
        *,
        timestamp: datetime,
        price: float,
        reason: str,
        evidence: dict[str, object],
        holding_trade_days: int,
    ) -> AuctionSimulatedTrade:
        with self._database.transaction(immediate=True) as connection:
            existing = connection.execute(
                "SELECT * FROM auction_simulated_trades WHERE id = ?",
                (trade_id,),
            ).fetchone()
            if existing is None:
                raise KeyError(trade_id)
            if existing["state"] != AuctionTradeState.CLOSED.value:
                return_pct = round((price / float(existing["entry_price"]) - 1) * 100, 4)
                connection.execute(
                    """
                    UPDATE auction_simulated_trades
                    SET state = 'closed', exit_timestamp = ?, exit_price = ?,
                        exit_reason = ?, return_pct = ?, mark_price = ?,
                        mark_return_pct = ?, mark_timestamp = ?, holding_trade_days = ?,
                        pending_exit_reason = NULL, last_evaluated_at = ?, updated_at = ?
                    WHERE id = ? AND state != 'closed'
                    """,
                    (
                        _storage_time(timestamp),
                        price,
                        reason,
                        return_pct,
                        price,
                        return_pct,
                        _storage_time(timestamp),
                        holding_trade_days,
                        _storage_time(timestamp),
                        _storage_time(timestamp),
                        trade_id,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO auction_trade_events (
                        id, trade_id, kind, source_timestamp, reference_price,
                        reason, evidence_json, created_at
                    ) VALUES (?, ?, 'exit', ?, ?, ?, ?, ?)
                    ON CONFLICT(trade_id, kind, source_timestamp, reason) DO NOTHING
                    """,
                    (
                        uuid4().hex,
                        trade_id,
                        _storage_time(timestamp),
                        price,
                        reason,
                        _json(evidence),
                        _storage_time(timestamp),
                    ),
                )
            row = connection.execute(
                "SELECT * FROM auction_simulated_trades WHERE id = ?",
                (trade_id,),
            ).fetchone()
        return _row_to_trade(row)
