from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from uuid import uuid4

from novae_api.models.quant_strategy import STRATEGY_VERSION, QuantCandidate
from novae_api.models.simulation import (
    FillSide,
    IntentState,
    SimulationAccountConfig,
    SimulationConfig,
    SimulationFill,
    SimulationIntent,
    SimulationLot,
    StrategyAccount,
)
from novae_api.models.quant_strategy import StrategyAccountKind
from novae_api.storage.database import Database


class SimulationLedgerError(RuntimeError):
    pass


class AccountConfigurationConflict(SimulationLedgerError):
    pass


class ImmutableIntentConflict(SimulationLedgerError):
    pass


class ImmutableFillConflict(SimulationLedgerError):
    pass


class InsufficientSimulationCash(SimulationLedgerError):
    pass


class UnsellableQuantity(SimulationLedgerError):
    pass


class T1SettlementViolation(SimulationLedgerError):
    pass


class SimulationLimitExceeded(SimulationLedgerError):
    pass


class StaleOperationClaim(SimulationLedgerError):
    pass


def _canonical_bytes(value) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _content_hash(model) -> str:
    return hashlib.sha256(
        _canonical_bytes(model.model_dump(mode="json"))
    ).hexdigest()


def _cents(value: Decimal, *, round_gross: bool = False) -> int:
    normalized = (
        value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if round_gross else value
    )
    cents = normalized * 100
    if cents != cents.to_integral_value():
        raise ValueError("money must have at most two decimal places")
    return int(cents)


def _micros(value: Decimal) -> int:
    micros = value * 1_000_000
    if micros != micros.to_integral_value():
        raise ValueError("price must have at most six decimal places")
    return int(micros)


def _money(cents: int) -> Decimal:
    return (Decimal(cents) / 100).quantize(Decimal("0.00"))


def _price(micros: int) -> Decimal:
    return (Decimal(micros) / 1_000_000).quantize(Decimal("0.000000"))


class SimulationStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    def seed_accounts(self, config: SimulationConfig) -> list[StrategyAccount]:
        now = datetime.now(timezone.utc).isoformat()
        with self.database.transaction(immediate=True) as connection:
            for item in config.accounts:
                existing = connection.execute(
                    """
                    SELECT initial_cash_cents, config_json
                    FROM strategy_accounts
                    WHERE account = ? AND strategy_version = ?
                    """,
                    (item.account.value, config.strategy_version),
                ).fetchone()
                expected_json = item.model_dump_json()
                if existing is not None:
                    if (
                        existing["initial_cash_cents"] != _cents(item.initial_cash)
                        or existing["config_json"] != expected_json
                    ):
                        raise AccountConfigurationConflict(
                            f"account config changed: {item.account.value}"
                        )
                    continue
                connection.execute(
                    """
                    INSERT INTO strategy_accounts (
                        account, strategy_version, cash_cents,
                        initial_cash_cents, config_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.account.value,
                        config.strategy_version,
                        _cents(item.initial_cash),
                        _cents(item.initial_cash),
                        expected_json,
                        now,
                    ),
                )
        return [
            self.account(item.account, strategy_version=config.strategy_version)
            for item in config.accounts
        ]

    def account(
        self,
        account: StrategyAccountKind,
        *,
        strategy_version: str = STRATEGY_VERSION,
        trade_date: date | None = None,
    ) -> StrategyAccount:
        with self.database.connection() as connection:
            row = self._account_row(connection, account, strategy_version)
            open_rows = connection.execute(
                """
                SELECT l.full_code, c.payload_json
                FROM simulation_lots l
                JOIN quant_candidates c ON c.id = l.candidate_id
                WHERE l.account = ? AND l.strategy_version = ? AND l.quantity > 0
                """,
                (account.value, strategy_version),
            ).fetchall()
            daily_count = 0
            if trade_date is not None:
                daily_count = connection.execute(
                    """
                    SELECT COUNT(*) AS count FROM simulation_fills
                    WHERE account = ? AND strategy_version = ?
                      AND side = 'buy' AND trade_date = ?
                    """,
                    (account.value, strategy_version, trade_date.isoformat()),
                ).fetchone()["count"]
            equity_row = connection.execute(
                """
                SELECT equity_cents FROM simulation_daily_equity
                WHERE account = ? AND strategy_version = ?
                ORDER BY trade_date DESC LIMIT 1
                """,
                (account.value, strategy_version),
            ).fetchone()
        industries: dict[str, int] = {}
        for open_row in open_rows:
            industry = QuantCandidate.model_validate_json(
                open_row["payload_json"]
            ).industry
            if industry is not None:
                industries[industry] = industries.get(industry, 0) + 1
        return self._account_model(row).model_copy(update={
            "equity": _money(equity_row["equity_cents"])
            if equity_row is not None else None,
            "open_symbols": sorted({open_row["full_code"] for open_row in open_rows}),
            "position_count": len(open_rows),
            "daily_entry_count": daily_count,
            "industry_position_counts": industries,
        })

    def debit(
        self,
        account: StrategyAccountKind,
        amount: Decimal,
        *,
        strategy_version: str = STRATEGY_VERSION,
    ) -> StrategyAccount:
        debit_cents = _cents(amount)
        if debit_cents <= 0:
            raise ValueError("debit must be positive")
        with self.database.transaction(immediate=True) as connection:
            row = self._account_row(connection, account, strategy_version)
            if row["cash_cents"] < debit_cents:
                raise InsufficientSimulationCash()
            new_cash = row["cash_cents"] - debit_cents
            now = datetime.now(timezone.utc)
            connection.execute(
                """
                UPDATE strategy_accounts SET cash_cents = ?, updated_at = ?
                WHERE account = ? AND strategy_version = ?
                """,
                (new_cash, now.isoformat(), account.value, strategy_version),
            )
            payload = {
                "account": account.value,
                "strategyVersion": strategy_version,
                "oldCashCents": row["cash_cents"],
                "newCashCents": new_cash,
                "amountCents": debit_cents,
            }
            raw = _canonical_bytes(payload)
            connection.execute(
                """
                INSERT INTO simulation_adjustments (
                    id, lot_id, source_event, cash_delta_cents,
                    payload_json, content_sha256, created_at
                ) VALUES (?, NULL, 'cash_debit', ?, ?, ?, ?)
                """,
                (
                    f"adjustment-{uuid4()}",
                    -debit_cents,
                    raw.decode("utf-8"),
                    hashlib.sha256(raw).hexdigest(),
                    now.isoformat(),
                ),
            )
        return self.account(account, strategy_version=strategy_version)

    def create_intent(
        self, intent: SimulationIntent, *, operation_claim=None
    ) -> SimulationIntent:
        return self._create_intent(
            intent, required_side=FillSide.BUY,
            operation_claim=operation_claim,
        )

    def request_exit(
        self, intent: SimulationIntent, *, operation_claim=None
    ) -> SimulationIntent:
        return self._create_intent(
            intent, required_side=FillSide.SELL,
            operation_claim=operation_claim,
        )

    def _create_intent(
        self,
        intent: SimulationIntent,
        *,
        required_side: FillSide,
        operation_claim=None,
    ) -> SimulationIntent:
        if intent.side is not required_side:
            raise ValueError(f"intent must be {required_side.value}")
        with self.database.transaction(immediate=True) as connection:
            self._assert_operation_claim(connection, operation_claim)
            existing = connection.execute(
                "SELECT payload_json FROM simulation_intents WHERE id = ?",
                (intent.id,),
            ).fetchone()
            if existing is not None:
                stored = SimulationIntent.model_validate_json(existing["payload_json"])
                if stored != intent:
                    raise ImmutableIntentConflict(intent.id)
                return stored
            self._account_row(connection, intent.account, intent.strategy_version)
            candidate = self._candidate(connection, intent.candidate_id)
            if (
                candidate.account is not intent.account
                or candidate.full_code != intent.full_code
                or candidate.strategy_version != intent.strategy_version
            ):
                raise SimulationLedgerError("intent does not match candidate")
            if intent.side is FillSide.SELL:
                lot = self._lot_row(connection, intent.lot_id or "")
                if (
                    lot["account"] != intent.account.value
                    or lot["full_code"] != intent.full_code
                    or lot["candidate_id"] != intent.candidate_id
                ):
                    raise SimulationLedgerError("exit intent does not match lot")
            connection.execute(
                """
                INSERT INTO simulation_intents (
                    id, candidate_id, lot_id, account, strategy_version,
                    full_code, side, state, requested_quantity, trigger_at,
                    reason, payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    intent.id,
                    intent.candidate_id,
                    intent.lot_id,
                    intent.account.value,
                    intent.strategy_version,
                    intent.full_code,
                    intent.side.value,
                    intent.state.value,
                    intent.requested_quantity,
                    intent.trigger_at.isoformat(),
                    intent.reason,
                    intent.model_dump_json(),
                    intent.created_at.isoformat(),
                    intent.updated_at.isoformat(),
                ),
            )
        return intent

    def record_fill(
        self, fill: SimulationFill, *, operation_claim=None
    ) -> SimulationLot:
        if fill.side is not FillSide.BUY:
            raise ValueError("record_fill only accepts buy fills")
        with self.database.transaction(immediate=True) as connection:
            self._assert_operation_claim(connection, operation_claim)
            existing = self._existing_fill(connection, fill)
            if existing is not None:
                return self._lot_model(self._lot_row(connection, fill.lot_id))
            intent = self._validated_intent(connection, fill, side=FillSide.BUY)
            account = self._account_row(
                connection, fill.account, fill.strategy_version
            )
            config = SimulationAccountConfig.model_validate_json(
                account["config_json"]
            )
            open_count = connection.execute(
                """
                SELECT COUNT(*) AS count FROM simulation_lots
                WHERE account = ? AND strategy_version = ? AND quantity > 0
                """,
                (fill.account.value, fill.strategy_version),
            ).fetchone()["count"]
            if open_count >= config.max_positions:
                raise SimulationLimitExceeded("max positions reached")
            daily_count = connection.execute(
                """
                SELECT COUNT(*) AS count FROM simulation_fills
                WHERE account = ? AND strategy_version = ?
                  AND side = 'buy' AND trade_date = ?
                """,
                (
                    fill.account.value,
                    fill.strategy_version,
                    fill.trade_date.isoformat(),
                ),
            ).fetchone()["count"]
            if daily_count >= config.max_daily_entries:
                raise SimulationLimitExceeded("max daily entries reached")
            required = _cents(fill.gross_amount, round_gross=True) + _cents(fill.fee)
            if required > account["cash_cents"]:
                raise InsufficientSimulationCash()
            self._insert_fill(connection, fill)
            assert fill.signal_atr is not None
            assert fill.stop_price is not None
            assert fill.target_price is not None
            lot = SimulationLot(
                id=fill.lot_id,
                candidate_id=intent.candidate_id,
                account=fill.account,
                strategy_version=fill.strategy_version,
                full_code=fill.full_code,
                entry_fill_id=fill.id,
                quantity=fill.quantity,
                sellable_quantity=0,
                entry_trade_date=fill.trade_date,
                entry_price=fill.price,
                signal_atr=fill.signal_atr,
                stop_price=fill.stop_price,
                target_price=fill.target_price,
            )
            self._insert_lot(connection, lot, updated_at=fill.source_timestamp)
            self._update_cash(
                connection,
                fill.account,
                fill.strategy_version,
                account["cash_cents"] - required,
                fill.source_timestamp,
            )
            self._set_intent_filled(connection, intent, fill.source_timestamp)
            return lot

    def record_exit_fill(
        self, fill: SimulationFill, *, operation_claim=None
    ) -> SimulationLot:
        if fill.side is not FillSide.SELL:
            raise ValueError("record_exit_fill only accepts sell fills")
        with self.database.transaction(immediate=True) as connection:
            self._assert_operation_claim(connection, operation_claim)
            existing = self._existing_fill(connection, fill)
            if existing is not None:
                return self._lot_model(self._lot_row(connection, fill.lot_id))
            intent = self._validated_intent(connection, fill, side=FillSide.SELL)
            lot = self._lot_model(self._lot_row(connection, fill.lot_id))
            if fill.trade_date <= lot.entry_trade_date:
                raise T1SettlementViolation()
            if fill.quantity > lot.sellable_quantity:
                raise UnsellableQuantity()
            account = self._account_row(
                connection, fill.account, fill.strategy_version
            )
            proceeds = _cents(fill.gross_amount, round_gross=True) - _cents(fill.fee)
            if proceeds < 0:
                raise SimulationLedgerError("fee exceeds sale proceeds")
            self._insert_fill(connection, fill)
            updated = lot.model_copy(update={
                "quantity": lot.quantity - fill.quantity,
                "sellable_quantity": lot.sellable_quantity - fill.quantity,
            })
            self._update_lot(connection, updated, fill.source_timestamp)
            self._update_cash(
                connection,
                fill.account,
                fill.strategy_version,
                account["cash_cents"] + proceeds,
                fill.source_timestamp,
            )
            self._set_intent_filled(connection, intent, fill.source_timestamp)
            return updated

    def settle_t1(
        self,
        trade_date: date,
        *,
        strategy_version: str = STRATEGY_VERSION,
        operation_claim=None,
    ) -> list[SimulationLot]:
        settled: list[SimulationLot] = []
        now = datetime.now(timezone.utc)
        with self.database.transaction(immediate=True) as connection:
            self._assert_operation_claim(connection, operation_claim)
            rows = connection.execute(
                """
                SELECT * FROM simulation_lots
                WHERE strategy_version = ?
                  AND quantity > sellable_quantity AND entry_trade_date < ?
                ORDER BY id
                """,
                (strategy_version, trade_date.isoformat()),
            ).fetchall()
            for row in rows:
                lot = self._lot_model(row).model_copy(
                    update={"sellable_quantity": row["quantity"]}
                )
                self._update_lot(connection, lot, now)
                settled.append(lot)
        return settled

    def list_accounts(
        self, *, strategy_version: str = STRATEGY_VERSION
    ) -> list[StrategyAccount]:
        """Return snapshots for all three isolated strategy accounts."""
        return [
            self.account(account, strategy_version=strategy_version)
            for account in StrategyAccountKind
        ]

    def list_intents(
        self,
        *,
        strategy_version: str = STRATEGY_VERSION,
        execute_date: date | None = None,
        side: FillSide | None = None,
        states: set[IntentState] | None = None,
    ) -> list[SimulationIntent]:
        """List intents filtered by version, session, side, and state."""
        clauses = ["strategy_version = ?"]
        params: list[object] = [strategy_version]
        if execute_date is not None:
            clauses.append("substr(trigger_at, 1, 10) = ?")
            params.append(execute_date.isoformat())
        if side is not None:
            clauses.append("side = ?")
            params.append(side.value)
        if states:
            placeholders = ",".join("?" for _ in states)
            clauses.append(f"state IN ({placeholders})")
            params.extend(sorted(item.value for item in states))
        with self.database.connection() as connection:
            where_clause = " AND ".join(clauses)
            rows = connection.execute(
                "SELECT payload_json FROM simulation_intents "
                f"WHERE {where_clause} ORDER BY trigger_at, id",
                params,
            ).fetchall()
        return [SimulationIntent.model_validate_json(row["payload_json"]) for row in rows]

    def list_fills(
        self, *, strategy_version: str = STRATEGY_VERSION
    ) -> list[SimulationFill]:
        """List immutable fills for one strategy version."""
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT payload_json FROM simulation_fills
                WHERE strategy_version = ? ORDER BY trade_date, source_timestamp, id
                """,
                (strategy_version,),
            ).fetchall()
        return [SimulationFill.model_validate_json(row["payload_json"]) for row in rows]

    def list_lots(
        self, *, strategy_version: str = STRATEGY_VERSION, open_only: bool = True
    ) -> list[SimulationLot]:
        """List open or historical lots for one strategy version."""
        condition = " AND quantity > 0" if open_only else ""
        with self.database.connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM simulation_lots WHERE strategy_version = ?{condition} ORDER BY id",
                (strategy_version,),
            ).fetchall()
        return [self._lot_model(row) for row in rows]

    def update_intent(
        self,
        intent_id: str,
        *,
        state: IntentState,
        reason: str,
        updated_at: datetime,
        requested_quantity: int | None = None,
        operation_claim=None,
    ) -> SimulationIntent:
        """Persist an allowed intent state transition and optional sizing."""
        with self.database.transaction(immediate=True) as connection:
            self._assert_operation_claim(connection, operation_claim)
            row = connection.execute(
                "SELECT payload_json FROM simulation_intents WHERE id = ?",
                (intent_id,),
            ).fetchone()
            if row is None:
                raise LookupError(intent_id)
            current = SimulationIntent.model_validate_json(row["payload_json"])
            updated = current.model_copy(update={
                "state": state,
                "reason": reason,
                "updated_at": updated_at,
                "requested_quantity": requested_quantity or current.requested_quantity,
            })
            connection.execute(
                """
                UPDATE simulation_intents
                SET state = ?, reason = ?, requested_quantity = ?, payload_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    updated.state.value,
                    updated.reason,
                    updated.requested_quantity,
                    updated.model_dump_json(),
                    updated_at.isoformat(),
                    intent_id,
                ),
            )
        return updated

    def advance_holding_sessions(
        self,
        trade_date: date,
        *,
        strategy_version: str = STRATEGY_VERSION,
        operation_claim=None,
    ) -> list[SimulationLot]:
        """Advance each open lot once for a distinct trading session."""
        now = datetime.now(timezone.utc)
        updated: list[SimulationLot] = []
        with self.database.transaction(immediate=True) as connection:
            self._assert_operation_claim(connection, operation_claim)
            rows = connection.execute(
                """
                SELECT * FROM simulation_lots
                WHERE strategy_version = ? AND quantity > 0 AND entry_trade_date < ?
                ORDER BY id
                """,
                (strategy_version, trade_date.isoformat()),
            ).fetchall()
            for row in rows:
                inserted = connection.execute(
                    """
                    INSERT OR IGNORE INTO simulation_lot_session_advances (
                        lot_id, strategy_version, trade_date, created_at
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (
                        row["id"], strategy_version,
                        trade_date.isoformat(), now.isoformat(),
                    ),
                )
                if inserted.rowcount == 0:
                    continue
                lot = self._lot_model(row).model_copy(
                    update={"holding_sessions": row["holding_sessions"] + 1}
                )
                self._update_lot(connection, lot, now)
                updated.append(lot)
        return updated

    def record_daily_equity(
        self,
        account: StrategyAccountKind,
        trade_date: date,
        *,
        market_value: Decimal,
        strategy_version: str = STRATEGY_VERSION,
        operation_claim=None,
    ) -> None:
        """Upsert a daily account-equity snapshot from verified valuation."""
        snapshot = self.account(account, strategy_version=strategy_version)
        equity = snapshot.cash + market_value
        payload = {
            "account": account.value,
            "strategyVersion": strategy_version,
            "tradeDate": trade_date.isoformat(),
            "cash": str(snapshot.cash),
            "marketValue": str(market_value),
            "equity": str(equity),
        }
        with self.database.transaction(immediate=True) as connection:
            self._assert_operation_claim(connection, operation_claim)
            connection.execute(
                """
                INSERT INTO simulation_daily_equity (
                    account, strategy_version, trade_date, cash_cents,
                    market_value_cents, equity_cents, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account, strategy_version, trade_date) DO UPDATE SET
                    cash_cents=excluded.cash_cents,
                    market_value_cents=excluded.market_value_cents,
                    equity_cents=excluded.equity_cents,
                    payload_json=excluded.payload_json,
                    created_at=excluded.created_at
                """,
                (
                    account.value, strategy_version, trade_date.isoformat(),
                    _cents(snapshot.cash), _cents(market_value, round_gross=True),
                    _cents(equity, round_gross=True),
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def daily_equity(
        self, *, strategy_version: str = STRATEGY_VERSION
    ) -> list[dict]:
        """Read daily account-equity snapshots in deterministic order."""
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT payload_json FROM simulation_daily_equity
                WHERE strategy_version = ? ORDER BY trade_date, account
                """,
                (strategy_version,),
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]

    def intent(self, intent_id: str) -> SimulationIntent:
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT payload_json FROM simulation_intents WHERE id = ?",
                (intent_id,),
            ).fetchone()
        if row is None:
            raise LookupError(intent_id)
        return SimulationIntent.model_validate_json(row["payload_json"])

    def fill(self, fill_id: str) -> SimulationFill | None:
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT payload_json FROM simulation_fills WHERE id = ?",
                (fill_id,),
            ).fetchone()
        return SimulationFill.model_validate_json(row["payload_json"]) if row else None

    def lot(self, lot_id: str) -> SimulationLot | None:
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM simulation_lots WHERE id = ?", (lot_id,)
            ).fetchone()
        return self._lot_model(row) if row else None

    def _validated_intent(self, connection, fill: SimulationFill, *, side: FillSide):
        row = connection.execute(
            "SELECT payload_json FROM simulation_intents WHERE id = ?",
            (fill.intent_id,),
        ).fetchone()
        if row is None:
            raise LookupError(fill.intent_id)
        intent = SimulationIntent.model_validate_json(row["payload_json"])
        allowed = {IntentState.PENDING}
        if side is FillSide.SELL:
            allowed.add(IntentState.DEFERRED_EXIT)
        if (
            intent.side is not side
            or intent.state not in allowed
            or intent.account is not fill.account
            or intent.strategy_version != fill.strategy_version
            or intent.full_code != fill.full_code
            or intent.requested_quantity != fill.quantity
            or (side is FillSide.SELL and intent.lot_id != fill.lot_id)
        ):
            raise SimulationLedgerError("fill does not match executable intent")
        return intent

    def _existing_fill(self, connection, fill: SimulationFill):
        row = connection.execute(
            "SELECT content_sha256 FROM simulation_fills WHERE id = ?", (fill.id,)
        ).fetchone()
        if row is None:
            return None
        if row["content_sha256"] != _content_hash(fill):
            raise ImmutableFillConflict(fill.id)
        return row

    def _insert_fill(self, connection, fill: SimulationFill) -> None:
        connection.execute(
            """
            INSERT INTO simulation_fills (
                id, intent_id, lot_id, account, strategy_version, full_code,
                side, quantity, price_micros, fee_cents, trade_date,
                source_timestamp, provenance_json, payload_json,
                content_sha256, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fill.id,
                fill.intent_id,
                fill.lot_id,
                fill.account.value,
                fill.strategy_version,
                fill.full_code,
                fill.side.value,
                fill.quantity,
                _micros(fill.price),
                _cents(fill.fee),
                fill.trade_date.isoformat(),
                fill.source_timestamp.isoformat(),
                json.dumps(fill.provenance, ensure_ascii=False, sort_keys=True),
                fill.model_dump_json(),
                _content_hash(fill),
                datetime.now(timezone.utc).isoformat(),
            ),
        )

    def _insert_lot(
        self, connection, lot: SimulationLot, *, updated_at: datetime
    ) -> None:
        connection.execute(
            """
            INSERT INTO simulation_lots (
                id, candidate_id, account, strategy_version, full_code,
                entry_fill_id, quantity, sellable_quantity, entry_trade_date,
                entry_price_micros, signal_atr_micros, stop_price_micros,
                target_price_micros, holding_sessions, payload_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lot.id,
                lot.candidate_id,
                lot.account.value,
                lot.strategy_version,
                lot.full_code,
                lot.entry_fill_id,
                lot.quantity,
                lot.sellable_quantity,
                lot.entry_trade_date.isoformat(),
                _micros(lot.entry_price),
                _micros(lot.signal_atr),
                _micros(lot.stop_price),
                _micros(lot.target_price),
                lot.holding_sessions,
                lot.model_dump_json(),
                updated_at.isoformat(),
            ),
        )

    def _update_lot(
        self, connection, lot: SimulationLot, updated_at: datetime
    ) -> None:
        connection.execute(
            """
            UPDATE simulation_lots
            SET quantity = ?, sellable_quantity = ?, holding_sessions = ?,
                payload_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                lot.quantity,
                lot.sellable_quantity,
                lot.holding_sessions,
                lot.model_dump_json(),
                updated_at.isoformat(),
                lot.id,
            ),
        )

    def _set_intent_filled(
        self, connection, intent: SimulationIntent, updated_at: datetime
    ) -> None:
        updated = intent.model_copy(update={
            "state": IntentState.FILLED,
            "updated_at": updated_at,
        })
        connection.execute(
            """
            UPDATE simulation_intents
            SET state = 'filled', payload_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (updated.model_dump_json(), updated_at.isoformat(), intent.id),
        )

    @staticmethod
    def _account_row(connection, account: StrategyAccountKind, version: str):
        row = connection.execute(
            """
            SELECT * FROM strategy_accounts
            WHERE account = ? AND strategy_version = ?
            """,
            (account.value, version),
        ).fetchone()
        if row is None:
            raise LookupError(f"account not seeded: {account.value}")
        return row

    @staticmethod
    def _account_model(row) -> StrategyAccount:
        config = SimulationAccountConfig.model_validate_json(row["config_json"])
        return StrategyAccount(
            account=config.account,
            strategy_version=row["strategy_version"],
            cash=_money(row["cash_cents"]),
            initial_cash=_money(row["initial_cash_cents"]),
            max_positions=config.max_positions,
            max_daily_entries=config.max_daily_entries,
            max_industry_positions=config.max_industry_positions,
            target_weight=config.target_weight,
        )

    @staticmethod
    def _candidate(connection, candidate_id: str) -> QuantCandidate:
        row = connection.execute(
            "SELECT payload_json FROM quant_candidates WHERE id = ?",
            (candidate_id,),
        ).fetchone()
        if row is None:
            raise LookupError(candidate_id)
        return QuantCandidate.model_validate_json(row["payload_json"])

    @staticmethod
    def _lot_row(connection, lot_id: str):
        row = connection.execute(
            "SELECT * FROM simulation_lots WHERE id = ?", (lot_id,)
        ).fetchone()
        if row is None:
            raise LookupError(lot_id)
        return row

    @staticmethod
    def _lot_model(row) -> SimulationLot:
        return SimulationLot.model_validate_json(row["payload_json"])

    @staticmethod
    def _update_cash(
        connection,
        account: StrategyAccountKind,
        strategy_version: str,
        cash_cents: int,
        updated_at: datetime,
    ) -> None:
        connection.execute(
            """
            UPDATE strategy_accounts SET cash_cents = ?, updated_at = ?
            WHERE account = ? AND strategy_version = ?
            """,
            (
                cash_cents,
                updated_at.isoformat(),
                account.value,
                strategy_version,
            ),
        )

    @staticmethod
    def _assert_operation_claim(connection, claim) -> None:
        if claim is None:
            return
        row = connection.execute(
            """
            SELECT 1 FROM quant_runtime_operations
            WHERE strategy_version = ? AND phase = ? AND trade_date = ?
              AND owner_id = ? AND lease_generation = ? AND state = 'started'
              AND lease_until > ?
            """,
            (
                claim.strategy_version, claim.phase,
                claim.trade_date.isoformat(), claim.owner_id,
                claim.lease_generation,
                datetime.now(timezone.utc).isoformat(),
            ),
        ).fetchone()
        if row is None:
            raise StaleOperationClaim(
                f"stale operation claim: {claim.phase}/{claim.trade_date}"
            )
