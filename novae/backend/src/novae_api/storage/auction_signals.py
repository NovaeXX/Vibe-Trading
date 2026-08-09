import json
import sqlite3
from datetime import date, datetime, timezone

from novae_api.models.auction import (
    AuctionExecutionEvent,
    AuctionExecutionState,
    AuctionFormalState,
    AuctionOutcome,
    AuctionScoreBreakdown,
    AuctionSignal,
    FinalAuctionSnapshot,
)
from novae_api.models.common import RiskGate
from novae_api.storage.database import Database


def _storage_time(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("auction datetime must include timezone")
    return value.astimezone(timezone.utc).isoformat()


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _row_to_signal(row: sqlite3.Row) -> AuctionSignal:
    final_auction_payload = json.loads(row["final_auction_json"])
    return AuctionSignal(
        id=row["id"],
        trade_date=date.fromisoformat(row["trade_date"]),
        code=row["code"],
        exchange=row["exchange"],
        name=row["name"],
        strategy_version=row["strategy_version"],
        score=float(row["score"]),
        formal_state=AuctionFormalState(row["formal_state"]),
        breakdown=AuctionScoreBreakdown.model_validate(json.loads(row["breakdown_json"])),
        final_auction=(
            FinalAuctionSnapshot.model_validate(final_auction_payload)
            if final_auction_payload is not None
            else None
        ),
        risk_gate=RiskGate(row["risk_gate"]),
        risk_flags=json.loads(row["risk_flags_json"]),
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _row_to_event(row: sqlite3.Row) -> AuctionExecutionEvent:
    return AuctionExecutionEvent(
        id=row["id"],
        signal_id=row["signal_id"],
        state=AuctionExecutionState(row["state"]),
        source_timestamp=datetime.fromisoformat(row["source_timestamp"]),
        reference_price=(
            float(row["reference_price"])
            if row["reference_price"] is not None
            else None
        ),
        reason=row["reason"],
        payload=json.loads(row["payload_json"]),
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _row_to_outcome(row: sqlite3.Row) -> AuctionOutcome:
    return AuctionOutcome(
        signal_id=row["signal_id"],
        executable=bool(row["executable"]),
        exclusion_reason=row["exclusion_reason"],
        entry_timestamp=(
            datetime.fromisoformat(row["entry_timestamp"])
            if row["entry_timestamp"]
            else None
        ),
        entry_price=float(row["entry_price"]) if row["entry_price"] is not None else None,
        exit_timestamp=(
            datetime.fromisoformat(row["exit_timestamp"])
            if row["exit_timestamp"]
            else None
        ),
        exit_price=float(row["exit_price"]) if row["exit_price"] is not None else None,
        exit_reason=row["exit_reason"],
        baseline_open_price=(
            float(row["baseline_open_price"])
            if row["baseline_open_price"] is not None
            else None
        ),
        return_1d=float(row["return_1d"]) if row["return_1d"] is not None else None,
        return_3d=float(row["return_3d"]) if row["return_3d"] is not None else None,
        return_5d=float(row["return_5d"]) if row["return_5d"] is not None else None,
        baseline_return_1d=(
            float(row["baseline_return_1d"])
            if row["baseline_return_1d"] is not None
            else None
        ),
        baseline_return_3d=(
            float(row["baseline_return_3d"])
            if row["baseline_return_3d"] is not None
            else None
        ),
        baseline_return_5d=(
            float(row["baseline_return_5d"])
            if row["baseline_return_5d"] is not None
            else None
        ),
        max_favorable_1d=(
            float(row["max_favorable_1d"])
            if row["max_favorable_1d"] is not None
            else None
        ),
        max_adverse_1d=(
            float(row["max_adverse_1d"])
            if row["max_adverse_1d"] is not None
            else None
        ),
        next_day_limit_up=(
            bool(row["next_day_limit_up"])
            if row["next_day_limit_up"] is not None
            else None
        ),
        completed_at=datetime.fromisoformat(row["completed_at"]),
    )


class AuctionSignalStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def insert_signal_once(self, signal: AuctionSignal) -> AuctionSignal:
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO auction_signals (
                    id, trade_date, code, exchange, name, strategy_version,
                    score, formal_state, breakdown_json, final_auction_json,
                    risk_gate, risk_flags_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, code, strategy_version) DO NOTHING
                """,
                (
                    signal.id,
                    signal.trade_date.isoformat(),
                    signal.code,
                    signal.exchange,
                    signal.name,
                    signal.strategy_version,
                    signal.score,
                    signal.formal_state.value,
                    _json(signal.breakdown.model_dump(mode="json")),
                    _json(
                        signal.final_auction.model_dump(mode="json")
                        if signal.final_auction is not None
                        else None
                    ),
                    signal.risk_gate.value,
                    _json(signal.risk_flags),
                    _storage_time(signal.created_at),
                ),
            )
            row = connection.execute(
                """
                SELECT * FROM auction_signals
                WHERE trade_date = ? AND code = ? AND strategy_version = ?
                """,
                (
                    signal.trade_date.isoformat(),
                    signal.code,
                    signal.strategy_version,
                ),
            ).fetchone()
        return _row_to_signal(row)

    def list_signals(
        self,
        *,
        trade_date: date | None = None,
        strategy_version: str | None = None,
    ) -> list[AuctionSignal]:
        clauses: list[str] = []
        parameters: list[str] = []
        if trade_date is not None:
            clauses.append("trade_date = ?")
            parameters.append(trade_date.isoformat())
        if strategy_version is not None:
            clauses.append("strategy_version = ?")
            parameters.append(strategy_version)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._database.connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM auction_signals{where} ORDER BY trade_date DESC, score DESC, code ASC",
                parameters,
            ).fetchall()
        return [_row_to_signal(row) for row in rows]

    def append_execution_event(
        self,
        event: AuctionExecutionEvent,
    ) -> AuctionExecutionEvent:
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO auction_execution_events (
                    id, signal_id, state, source_timestamp, reference_price,
                    reason, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    event.id,
                    event.signal_id,
                    event.state.value,
                    _storage_time(event.source_timestamp),
                    event.reference_price,
                    event.reason,
                    _json(event.payload),
                    _storage_time(event.created_at),
                ),
            )
            row = connection.execute(
                "SELECT * FROM auction_execution_events WHERE id = ?",
                (event.id,),
            ).fetchone()
        return _row_to_event(row)

    def list_execution_events(self, signal_id: str) -> list[AuctionExecutionEvent]:
        with self._database.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM auction_execution_events
                WHERE signal_id = ?
                ORDER BY source_timestamp ASC, created_at ASC
                """,
                (signal_id,),
            ).fetchall()
        return [_row_to_event(row) for row in rows]

    def record_outcome(self, outcome: AuctionOutcome) -> AuctionOutcome:
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO auction_outcomes (
                    signal_id, executable, exclusion_reason, entry_timestamp,
                    entry_price, exit_timestamp, exit_price, exit_reason,
                    baseline_open_price,
                    return_1d, return_3d, return_5d,
                    baseline_return_1d, baseline_return_3d, baseline_return_5d,
                    max_favorable_1d, max_adverse_1d, next_day_limit_up,
                    completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(signal_id) DO UPDATE SET
                    executable = excluded.executable,
                    exclusion_reason = excluded.exclusion_reason,
                    entry_timestamp = excluded.entry_timestamp,
                    entry_price = excluded.entry_price,
                    exit_timestamp = excluded.exit_timestamp,
                    exit_price = excluded.exit_price,
                    exit_reason = excluded.exit_reason,
                    baseline_open_price = excluded.baseline_open_price,
                    return_1d = excluded.return_1d,
                    return_3d = excluded.return_3d,
                    return_5d = excluded.return_5d,
                    baseline_return_1d = excluded.baseline_return_1d,
                    baseline_return_3d = excluded.baseline_return_3d,
                    baseline_return_5d = excluded.baseline_return_5d,
                    max_favorable_1d = excluded.max_favorable_1d,
                    max_adverse_1d = excluded.max_adverse_1d,
                    next_day_limit_up = excluded.next_day_limit_up,
                    completed_at = excluded.completed_at
                """,
                (
                    outcome.signal_id,
                    int(outcome.executable),
                    outcome.exclusion_reason,
                    _storage_time(outcome.entry_timestamp)
                    if outcome.entry_timestamp is not None
                    else None,
                    outcome.entry_price,
                    _storage_time(outcome.exit_timestamp)
                    if outcome.exit_timestamp is not None
                    else None,
                    outcome.exit_price,
                    outcome.exit_reason,
                    outcome.baseline_open_price,
                    outcome.return_1d,
                    outcome.return_3d,
                    outcome.return_5d,
                    outcome.baseline_return_1d,
                    outcome.baseline_return_3d,
                    outcome.baseline_return_5d,
                    outcome.max_favorable_1d,
                    outcome.max_adverse_1d,
                    (
                        int(outcome.next_day_limit_up)
                        if outcome.next_day_limit_up is not None
                        else None
                    ),
                    _storage_time(outcome.completed_at),
                ),
            )
            row = connection.execute(
                "SELECT * FROM auction_outcomes WHERE signal_id = ?",
                (outcome.signal_id,),
            ).fetchone()
        return _row_to_outcome(row)

    def get_outcome(self, signal_id: str) -> AuctionOutcome | None:
        with self._database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM auction_outcomes WHERE signal_id = ?",
                (signal_id,),
            ).fetchone()
        return _row_to_outcome(row) if row is not None else None
