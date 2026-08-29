from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from functools import wraps
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any, Iterable, Protocol
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import Field

from novae_api.models.common import ContractModel
from novae_api.models.quant_strategy import STRATEGY_VERSION, QuantCandidate
from novae_api.models.simulation import (
    ExitReason,
    FillSide,
    IntentState,
    SimulationFill,
    SimulationIntent,
    default_simulation_config,
)
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.services.a_share_execution import (
    ExitDecision,
    FeeSchedule,
    evaluate_buy,
    evaluate_exit,
    select_fee_schedule,
)
from novae_api.services.quant_data import ExecutionEvidence
from novae_api.storage.database import Database


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_FEE_SCHEDULES = (
    FeeSchedule(
        effective_from=date(2008, 9, 19),
        transfer_fee_rate=Decimal("0.00002"),
        stamp_duty_rate=Decimal("0.001"),
    ),
    FeeSchedule(
        effective_from=date(2022, 4, 29),
        transfer_fee_rate=Decimal("0.00001"),
        stamp_duty_rate=Decimal("0.001"),
    ),
    FeeSchedule(
        effective_from=date(2023, 8, 28),
        transfer_fee_rate=Decimal("0.00001"),
        stamp_duty_rate=Decimal("0.0005"),
    ),
)
RETRYABLE_BUY_REASONS = {
    "NO_TRADE_EVIDENCE",
    "STALE_DATA",
    "SUSPENDED",
    "NO_LIMIT_LOCK_EVIDENCE",
    "LIMIT_UP_LOCKED",
    "TRADE_STATE_CONFLICT",
}
OPERATION_LEASE = timedelta(minutes=2)
LEASE_HEARTBEAT_SECONDS = 30
BUY_EXECUTION_WINDOW = timedelta(minutes=5)


class TradingCalendar(Protocol):
    def is_trading_day(self, day: date) -> bool: ...
    def next_trading_day(self, day: date) -> date: ...


class PluginEvidenceTradingCalendar:
    """Use plugin quote identity as an independent live-session check.

    Future sessions are projected as weekdays only. The primary exchange
    calendar must agree before a close phase can schedule an intent, so a
    holiday mismatch degrades safely instead of creating a false session.
    """

    def __init__(
        self,
        data: Any,
        *,
        reference_symbol: str = "000001.SH",
        fallback_calendar: TradingCalendar | None = None,
    ) -> None:
        self._data = data
        self._reference = normalize_symbol(reference_symbol)
        self._fallback_calendar = fallback_calendar

    def is_trading_day(self, day: date) -> bool:
        """Confirm a session from plugin-origin quote identity."""
        batch_check = getattr(self._data, "plugin_trading_day", None)
        if batch_check is not None and batch_check(day):
            return True
        if self._fallback_calendar is not None:
            return self._fallback_calendar.is_trading_day(day)
        at = datetime.combine(day, time(15), SHANGHAI_TZ)
        evidence = self._data.execution_evidence(self._reference, at=at)
        quote = evidence.quote
        return bool(
            quote
            and quote.trade_date == day
            and quote.provenance
            and quote.provenance.source == "tonghuasun_plugin"
        )

    def next_trading_day(self, day: date) -> date:
        """Use the verified fallback calendar when plugin evidence is absent."""
        if self._fallback_calendar is not None:
            return self._fallback_calendar.next_trading_day(day)
        candidate = day + timedelta(days=1)
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)
        return candidate


class RuntimeResult(ContractModel):
    strategy_version: str
    phase: str
    trade_date: date
    created_intents: int = Field(default=0, ge=0)
    created_fills: int = Field(default=0, ge=0)
    deferred_exits: int = Field(default=0, ge=0)
    degraded: bool = False
    error_code: str | None = None
    result_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class ReplayResult(ContractModel):
    start: date
    end: date
    operation_hashes: list[str]
    result_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


@dataclass(frozen=True, slots=True)
class OperationClaim:
    strategy_version: str
    phase: str
    trade_date: date
    owner_id: str
    lease_generation: int


def _hash(value) -> str:
    raw = json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _stable_id(prefix: str, *parts: object) -> str:
    return f"{prefix}-{_hash([str(part) for part in parts])[:32]}"


class RuntimeOperationStore:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.owner_id = uuid4().hex
        self._lock_guard = Lock()
        self._invocation_locks: dict[tuple[str, str, date], Lock] = {}
        self._claims: dict[tuple[str, str, date], OperationClaim] = {}

    @contextmanager
    def invocation(self, version: str, phase: str, trade_date: date):
        """Hold a local phase lock and renew its cross-process lease."""
        key = (version, phase, trade_date)
        with self._lock_guard:
            invocation_lock = self._invocation_locks.setdefault(key, Lock())
        if not invocation_lock.acquire(blocking=False):
            raise RuntimeOperationBusy(
                f"operation already running locally: {version}/{phase}/{trade_date}"
            )
        stopped = Event()

        def heartbeat() -> None:
            while not stopped.wait(LEASE_HEARTBEAT_SECONDS):
                self._renew(version, phase, trade_date)

        worker = Thread(target=heartbeat, daemon=True)
        worker.start()
        try:
            yield
        finally:
            stopped.set()
            worker.join(timeout=1)
            invocation_lock.release()

    def _renew(self, version: str, phase: str, trade_date: date) -> bool:
        claim = self.claim_for(version, phase, trade_date)
        if claim is None:
            return False
        lease_until = datetime.now(timezone.utc) + OPERATION_LEASE
        with self.database.transaction(immediate=True) as connection:
            updated = connection.execute(
                """
                UPDATE quant_runtime_operations SET lease_until = ?
                WHERE strategy_version = ? AND phase = ? AND trade_date = ?
                  AND owner_id = ? AND state = 'started'
                  AND lease_generation = ?
                """,
                (
                    lease_until.isoformat(), version, phase,
                    trade_date.isoformat(), self.owner_id,
                    claim.lease_generation,
                ),
            )
        return updated.rowcount == 1

    def begin(self, version: str, phase: str, trade_date: date) -> RuntimeResult | None:
        """Persist an operation key or return its terminal result."""
        now = datetime.now(timezone.utc)
        lease_until = now + OPERATION_LEASE
        with self.database.transaction(immediate=True) as connection:
            row = connection.execute(
                """
                SELECT state, result_json, owner_id, lease_until,
                       lease_generation
                FROM quant_runtime_operations
                WHERE strategy_version = ? AND phase = ? AND trade_date = ?
                """,
                (version, phase, trade_date.isoformat()),
            ).fetchone()
            if row is not None and row["state"] in {"completed", "degraded"}:
                return RuntimeResult.model_validate_json(row["result_json"])
            generation = int(row["lease_generation"]) if row is not None else 1
            if row is not None and row["owner_id"] != self.owner_id:
                if datetime.fromisoformat(row["lease_until"]) > now:
                    raise RuntimeOperationBusy(
                        f"operation already owned: {version}/{phase}/{trade_date}"
                    )
                connection.execute(
                    """
                    UPDATE quant_runtime_operations
                    SET owner_id = ?, lease_generation = ?, lease_until = ?
                    WHERE strategy_version = ? AND phase = ? AND trade_date = ?
                    """,
                    (
                        self.owner_id, generation + 1,
                        lease_until.isoformat(), version, phase,
                        trade_date.isoformat(),
                    ),
                )
                generation += 1
            elif row is not None:
                connection.execute(
                    """
                    UPDATE quant_runtime_operations SET lease_until = ?
                    WHERE strategy_version = ? AND phase = ? AND trade_date = ?
                    """,
                    (
                        lease_until.isoformat(), version, phase,
                        trade_date.isoformat(),
                    ),
                )
            if row is None:
                connection.execute(
                    """
                    INSERT INTO quant_runtime_operations (
                        strategy_version, phase, trade_date, state,
                        owner_id, lease_generation, lease_until, started_at
                    ) VALUES (?, ?, ?, 'started', ?, ?, ?, ?)
                    """,
                    (
                        version, phase, trade_date.isoformat(), self.owner_id,
                        generation, lease_until.isoformat(), now.isoformat(),
                    ),
                )
            self._claims[(version, phase, trade_date)] = OperationClaim(
                strategy_version=version,
                phase=phase,
                trade_date=trade_date,
                owner_id=self.owner_id,
                lease_generation=generation,
            )
        return None

    def claim_for(
        self, version: str, phase: str, trade_date: date
    ) -> OperationClaim | None:
        """Return this process's current fencing claim for a phase."""
        return self._claims.get((version, phase, trade_date))

    def complete(self, result: RuntimeResult) -> RuntimeResult:
        """Persist the terminal result for an operation key."""
        state = "degraded" if result.degraded else "completed"
        claim = self.claim_for(
            result.strategy_version, result.phase, result.trade_date
        )
        with self.database.transaction(immediate=True) as connection:
            existing = connection.execute(
                """
                SELECT state, result_json FROM quant_runtime_operations
                WHERE strategy_version = ? AND phase = ? AND trade_date = ?
                """,
                (
                    result.strategy_version, result.phase,
                    result.trade_date.isoformat(),
                ),
            ).fetchone()
            if existing is not None and existing["state"] in {
                "completed", "degraded"
            }:
                stored = RuntimeResult.model_validate_json(existing["result_json"])
                if stored != result:
                    raise RuntimeOperationBusy("terminal operation result changed")
                return stored
            updated = connection.execute(
                """
                UPDATE quant_runtime_operations
                SET state = ?, result_json = ?, error_code = ?, completed_at = ?,
                    lease_until = ?
                WHERE strategy_version = ? AND phase = ? AND trade_date = ?
                  AND owner_id = ?
                  AND lease_generation = ?
                """,
                (
                    state, result.model_dump_json(), result.error_code,
                    datetime.now(timezone.utc).isoformat(),
                    datetime.now(timezone.utc).isoformat(),
                    result.strategy_version, result.phase,
                    result.trade_date.isoformat(), self.owner_id,
                    claim.lease_generation if claim is not None else -1,
                ),
            )
            if updated.rowcount != 1:
                raise RuntimeOperationBusy("operation lease ownership changed")
        return result


class RuntimeOperationBusy(RuntimeError):
    """Raised while another process owns an unexpired phase lease."""


def _guard_operation(phase: str):
    def decorator(function):
        @wraps(function)
        def guarded(self, trade_date: date, *args, **kwargs):
            with self.operations.invocation(
                self.strategy_version, phase, trade_date
            ):
                return function(self, trade_date, *args, **kwargs)
        return guarded
    return decorator


class QuantRuntime:
    """Explicit, restart-safe A-share simulation phase runner."""

    def __init__(
        self,
        *,
        candidate_service: Any,
        candidate_store: Any,
        data: Any,
        store: Any,
        operations: RuntimeOperationStore,
        primary_calendar: TradingCalendar,
        fallback_calendar: TradingCalendar,
        strategy_version: str = STRATEGY_VERSION,
        fee_schedules: Iterable[FeeSchedule] | None = None,
        shadow_mode: bool = True,
    ) -> None:
        if not shadow_mode:
            raise ValueError("quant runtime supports simulation/shadow mode only")
        self.candidate_service = candidate_service
        self.candidate_store = candidate_store
        self.data = data
        self.store = store
        self.operations = operations
        self.primary_calendar = primary_calendar
        self.fallback_calendar = fallback_calendar
        self.strategy_version = strategy_version
        self.fee_schedules = tuple(fee_schedules or DEFAULT_FEE_SCHEDULES)

    def _result(self, phase: str, trade_date: date, **updates) -> RuntimeResult:
        body = {
            "strategy_version": self.strategy_version,
            "phase": phase,
            "trade_date": trade_date,
            **updates,
        }
        digest = _hash({k: str(v) for k, v in body.items()})
        return RuntimeResult(**body, result_hash=digest)

    def _begin(self, phase: str, trade_date: date) -> RuntimeResult | None:
        return self.operations.begin(self.strategy_version, phase, trade_date)

    def _calendar_ok(self, trade_date: date) -> bool:
        return (
            self.primary_calendar.is_trading_day(trade_date)
            == self.fallback_calendar.is_trading_day(trade_date)
            == True
        )

    def _complete(self, result: RuntimeResult) -> RuntimeResult:
        return self.operations.complete(result)

    def _claim(self, phase: str, trade_date: date) -> OperationClaim:
        claim = self.operations.claim_for(
            self.strategy_version, phase, trade_date
        )
        if claim is None:
            raise RuntimeOperationBusy(
                f"missing operation claim: {phase}/{trade_date}"
            )
        return claim

    @_guard_operation("close")
    def run_close(self, trade_date: date) -> RuntimeResult:
        """Freeze close signals and schedule next-session buy intents."""
        previous = self._begin("close", trade_date)
        if previous is not None:
            return previous
        if not self._calendar_ok(trade_date):
            return self._complete(self._result(
                "close", trade_date, degraded=True, error_code="CALENDAR_CONFLICT"
            ))
        primary_next = self.primary_calendar.next_trading_day(trade_date)
        fallback_next = self.fallback_calendar.next_trading_day(trade_date)
        if primary_next != fallback_next:
            return self._complete(self._result(
                "close", trade_date, degraded=True, error_code="CALENDAR_CONFLICT"
            ))
        claim = self._claim("close", trade_date)
        candidates = self.candidate_service.generate(
            trade_date, operation_claim=claim
        )
        trigger = datetime.combine(primary_next, time(9, 30), SHANGHAI_TZ)
        created_at = datetime.combine(trade_date, time(15), SHANGHAI_TZ)
        created = 0
        for candidate in candidates:
            intent = SimulationIntent(
                id=_stable_id("buy-intent", self.strategy_version, candidate.id),
                candidate_id=candidate.id,
                account=candidate.account,
                strategy_version=self.strategy_version,
                full_code=candidate.full_code,
                side=FillSide.BUY,
                state=IntentState.PENDING,
                requested_quantity=100,
                trigger_at=trigger,
                reason="NEXT_SESSION_OPEN_SIZE_AT_EXECUTION",
                created_at=created_at,
                updated_at=created_at,
            )
            self.store.create_intent(intent, operation_claim=claim)
            created += 1
        return self._complete(self._result(
            "close", trade_date, created_intents=created
        ))

    @_guard_operation("open")
    def run_open(self, trade_date: date) -> RuntimeResult:
        """Attempt evidence-backed fills for this session's buy intents."""
        previous = self._begin("open", trade_date)
        if previous is not None:
            return previous
        if not self._calendar_ok(trade_date):
            return self._complete(self._result(
                "open", trade_date, degraded=True, error_code="CALENDAR_CONFLICT"
            ))
        intents = self.store.list_intents(
            strategy_version=self.strategy_version,
            execute_date=trade_date,
            side=FillSide.BUY,
            states={IntentState.PENDING},
        )
        at = datetime.combine(trade_date, time(9, 30), SHANGHAI_TZ)
        self._evaluate_buy_intents(
            intents, trade_date=trade_date, at=at, runtime_phase="open"
        )
        fills = self._fill_count(trade_date, runtime_phase="open")
        return self._complete(self._result("open", trade_date, created_fills=fills))

    def _evaluate_buy_intents(
        self,
        intents: Iterable[SimulationIntent],
        *,
        trade_date: date,
        at: datetime,
        runtime_phase: str,
        evidence_by_symbol: dict[str, ExecutionEvidence] | None = None,
        operation_claim: OperationClaim | None = None,
    ) -> int:
        fills = 0
        fee_schedule = select_fee_schedule(self.fee_schedules, trade_date)
        claim = operation_claim or self._claim(runtime_phase, trade_date)
        for intent in intents:
            candidate: QuantCandidate = self.candidate_store.candidate(intent.candidate_id)
            account = self.store.account(
                intent.account, strategy_version=self.strategy_version,
                trade_date=trade_date,
            )
            evidence = (
                evidence_by_symbol.get(intent.full_code)
                if evidence_by_symbol is not None
                else self.data.execution_evidence(
                    normalize_symbol(intent.full_code), at=at
                )
            )
            if evidence is None:
                continue
            source_timestamp = (
                evidence.quote.provenance.source_timestamp
                if evidence.quote is not None
                and evidence.quote.provenance is not None
                else None
            )
            if (
                source_timestamp is not None
                and source_timestamp < intent.trigger_at
            ):
                # The 09:29 starter may see auction/pre-open data. Keep the
                # intent pending until evidence at or after the 09:30 trigger.
                continue
            if (
                source_timestamp is not None
                and source_timestamp > intent.trigger_at + BUY_EXECUTION_WINDOW
            ):
                self.store.update_intent(
                    intent.id,
                    state=IntentState.BLOCKED,
                    reason="EXECUTION_WINDOW_EXPIRED",
                    updated_at=source_timestamp,
                    operation_claim=claim,
                )
                continue
            decision = evaluate_buy(
                candidate, account, evidence,
                trade_date=trade_date, fee_schedule=fee_schedule,
            )
            if decision.state is not IntentState.FILLED:
                self.store.update_intent(
                    intent.id, state=IntentState.BLOCKED,
                    reason=decision.reason_code, updated_at=at,
                    operation_claim=claim,
                )
                continue
            assert decision.price is not None and decision.estimated_fee is not None
            assert decision.source_timestamp is not None
            intent = self.store.update_intent(
                intent.id, state=IntentState.PENDING, reason="READY",
                requested_quantity=decision.quantity, updated_at=decision.source_timestamp,
                operation_claim=claim,
            )
            provenance = evidence.quote.provenance.model_dump(
                mode="json", by_alias=True
            ) if evidence.quote and evidence.quote.provenance else {"source": "unknown"}
            provenance["runtimePhase"] = runtime_phase
            fill = SimulationFill(
                id=_stable_id("buy-fill", intent.id), intent_id=intent.id,
                lot_id=_stable_id("lot", intent.id), account=intent.account,
                strategy_version=self.strategy_version, full_code=intent.full_code,
                side=FillSide.BUY, quantity=decision.quantity, price=decision.price,
                fee=decision.estimated_fee, trade_date=trade_date,
                source_timestamp=decision.source_timestamp, provenance=provenance,
                signal_atr=Decimal(str(candidate.signal_atr)),
                stop_price=decision.stop_price, target_price=decision.target_price,
            )
            self.store.record_fill(fill, operation_claim=claim)
            fills += 1
        return fills

    def _fill_count(self, trade_date: date, *, runtime_phase: str) -> int:
        return sum(
            1
            for fill in self.store.list_fills(
                strategy_version=self.strategy_version
            )
            if fill.trade_date == trade_date
            and fill.provenance.get("runtimePhase") == runtime_phase
        )

    def _execution_result(self, phase: str, trade_date: date) -> RuntimeResult:
        deferred = self.store.list_intents(
            strategy_version=self.strategy_version,
            side=FillSide.SELL,
            states={IntentState.DEFERRED_EXIT},
        )
        return self._result(
            phase,
            trade_date,
            created_fills=self._fill_count(
                trade_date, runtime_phase=phase
            ),
            deferred_exits=len(deferred),
        )

    def _apply_execution_evidence(
        self,
        trade_date: date,
        evidence_by_symbol: dict[str, ExecutionEvidence],
        *,
        runtime_phase: str,
        operation_claim: OperationClaim,
    ) -> RuntimeResult:
        """Apply shared buy/exit rules while reusing the caller's phase lease."""
        buy_intents = self.store.list_intents(
            strategy_version=self.strategy_version,
            execute_date=trade_date,
            side=FillSide.BUY,
            states={IntentState.PENDING, IntentState.BLOCKED},
        )
        retryable = [
            intent for intent in buy_intents
            if intent.state is IntentState.PENDING
            or intent.reason in RETRYABLE_BUY_REASONS
        ]
        source_times = [
            evidence.quote.provenance.source_timestamp
            for evidence in evidence_by_symbol.values()
            if evidence.quote is not None and evidence.quote.provenance is not None
        ]
        at = max(source_times, default=datetime.combine(
            trade_date, time(9, 30), SHANGHAI_TZ
        ))
        self._evaluate_buy_intents(
            retryable,
            trade_date=trade_date,
            at=at,
            runtime_phase=runtime_phase,
            evidence_by_symbol=evidence_by_symbol,
            operation_claim=operation_claim,
        )
        schedule = select_fee_schedule(self.fee_schedules, trade_date)
        for lot in self.store.list_lots(strategy_version=self.strategy_version):
            evidence = evidence_by_symbol.get(lot.full_code)
            if evidence is None:
                continue
            intent_id = _stable_id("exit-intent", lot.id)
            try:
                existing = self.store.intent(intent_id)
            except LookupError:
                existing = None
            prior = None
            if existing is not None and existing.state is IntentState.DEFERRED_EXIT:
                reason_name = existing.reason.split(":", 1)[0]
                prior = ExitDecision(
                    state=IntentState.DEFERRED_EXIT,
                    reason_code=existing.reason,
                    trade_date=existing.trigger_at.astimezone(SHANGHAI_TZ).date(),
                    exit_reason=ExitReason(reason_name.lower()),
                    original_trigger_at=existing.trigger_at,
                )
            decision = evaluate_exit(lot, evidence, trade_date=trade_date, prior=prior)
            if decision.state is IntentState.PENDING:
                continue
            reason = f"{decision.exit_reason.value.upper()}:{decision.reason_code}"
            trigger_at = decision.original_trigger_at or datetime.combine(
                trade_date, time(15), SHANGHAI_TZ
            )
            if existing is None:
                existing = self.store.request_exit(SimulationIntent(
                    id=intent_id, candidate_id=lot.candidate_id, lot_id=lot.id,
                    account=lot.account, strategy_version=self.strategy_version,
                    full_code=lot.full_code, side=FillSide.SELL,
                    state=(
                        IntentState.PENDING
                        if decision.state is IntentState.FILLED
                        else decision.state
                    ),
                    requested_quantity=lot.sellable_quantity or lot.quantity,
                    trigger_at=trigger_at, reason=reason,
                    created_at=trigger_at, updated_at=trigger_at,
                ), operation_claim=operation_claim)
            else:
                existing = self.store.update_intent(
                    existing.id,
                    state=(
                        IntentState.PENDING
                        if decision.state is IntentState.FILLED
                        else decision.state
                    ),
                    reason=reason,
                    requested_quantity=decision.quantity or existing.requested_quantity,
                    updated_at=decision.source_timestamp or trigger_at,
                    operation_claim=operation_claim,
                )
            if decision.state is IntentState.DEFERRED_EXIT:
                continue
            assert decision.price is not None and decision.source_timestamp is not None
            provenance = evidence.quote.provenance.model_dump(
                mode="json", by_alias=True
            ) if evidence.quote and evidence.quote.provenance else {"source": "unknown"}
            provenance["runtimePhase"] = runtime_phase
            fee = schedule.estimate_sell(decision.price * decision.quantity)
            self.store.record_exit_fill(SimulationFill(
                id=_stable_id("sell-fill", existing.id), intent_id=existing.id,
                lot_id=lot.id, account=lot.account,
                strategy_version=self.strategy_version, full_code=lot.full_code,
                side=FillSide.SELL, quantity=decision.quantity,
                price=decision.price, fee=fee, trade_date=trade_date,
                source_timestamp=decision.source_timestamp, provenance=provenance,
            ), operation_claim=operation_claim)
        return self._execution_result(runtime_phase, trade_date)

    @_guard_operation("realtime")
    def consume_realtime(
        self, trade_date: date, evidence_by_symbol: dict[str, ExecutionEvidence]
    ) -> RuntimeResult:
        """Re-evaluate retryable buys and risk exits in source-time order."""
        previous = self._begin("realtime", trade_date)
        if previous is not None:
            return previous
        if not self._calendar_ok(trade_date):
            return self._complete(self._result(
                "realtime", trade_date, degraded=True,
                error_code="CALENDAR_CONFLICT",
            ))
        claim = self._claim("realtime", trade_date)
        return self._apply_execution_evidence(
            trade_date,
            evidence_by_symbol,
            runtime_phase="realtime",
            operation_claim=claim,
        )

    @_guard_operation("day_end")
    def run_day_end(self, trade_date: date) -> RuntimeResult:
        """Settle T+1, advance holds, enforce exits, and record equity."""
        previous = self._begin("day_end", trade_date)
        if previous is not None:
            return previous
        if not self._calendar_ok(trade_date):
            return self._complete(self._result(
                "day_end", trade_date, degraded=True, error_code="CALENDAR_CONFLICT"
            ))
        now = datetime.combine(trade_date, time(15), SHANGHAI_TZ)
        claim = self._claim("day_end", trade_date)
        for intent in self.store.list_intents(
            strategy_version=self.strategy_version,
            side=FillSide.BUY,
            states={IntentState.BLOCKED},
        ):
            if intent.trigger_at.astimezone(SHANGHAI_TZ).date() <= trade_date:
                self.store.update_intent(
                    intent.id, state=IntentState.EXPIRED,
                    reason="EXECUTION_SESSION_EXPIRED", updated_at=now,
                    operation_claim=claim,
                )
        lots = self.store.list_lots(strategy_version=self.strategy_version)
        evidence_at = datetime.combine(trade_date, time(15), SHANGHAI_TZ)
        evidence_by_symbol: dict[str, ExecutionEvidence] = {}
        valuation_missing = False
        for lot in lots:
            evidence = self.data.execution_evidence(
                normalize_symbol(lot.full_code), at=evidence_at
            )
            evidence_by_symbol[lot.full_code] = evidence
            quote = evidence.quote
            if (
                quote is None or quote.price is None or quote.provenance is None
                or quote.provenance.freshness != "fresh"
                or quote.trade_date != trade_date
            ):
                valuation_missing = True
                continue
        if valuation_missing:
            return self._complete(self._result(
                "day_end", trade_date, degraded=True,
                error_code="VALUATION_EVIDENCE_MISSING",
            ))
        self.store.settle_t1(
            trade_date, strategy_version=self.strategy_version,
            operation_claim=claim,
        )
        self.store.advance_holding_sessions(
            trade_date, strategy_version=self.strategy_version,
            operation_claim=claim,
        )
        execution = self._apply_execution_evidence(
            trade_date,
            evidence_by_symbol,
            runtime_phase="day_end",
            operation_claim=claim,
        )
        # Preserve replay finalization without acquiring or competing for a
        # realtime lease owned by another process.
        if self.operations.claim_for(
            self.strategy_version, "realtime", trade_date
        ) is not None:
            try:
                self.operations.complete(
                    self._execution_result("realtime", trade_date)
                )
            except RuntimeOperationBusy:
                pass
        lots = self.store.list_lots(strategy_version=self.strategy_version)
        values = {
            lot.id: Decimal(str(evidence_by_symbol[lot.full_code].quote.price))
            * lot.quantity
            for lot in lots
        }
        for account in self.store.list_accounts(strategy_version=self.strategy_version):
            market_value = sum(
                (values[lot.id] for lot in lots if lot.account is account.account),
                Decimal("0"),
            )
            self.store.record_daily_equity(
                account.account, trade_date, market_value=market_value,
                strategy_version=self.strategy_version,
                operation_claim=claim,
            )
        return self._complete(self._result(
            "day_end", trade_date,
            created_fills=execution.created_fills,
            deferred_exits=execution.deferred_exits,
        ))

    def replay(self, start: date, end: date) -> ReplayResult:
        """Replay frozen inputs in real session order and return a stable hash."""
        if end < start:
            raise ValueError("replay end must not precede start")
        hashes: list[str] = []
        current = start
        while current <= end:
            primary = self.primary_calendar.is_trading_day(current)
            fallback = self.fallback_calendar.is_trading_day(current)
            if primary or fallback:
                symbols = {
                    intent.full_code for intent in self.store.list_intents(
                        strategy_version=self.strategy_version,
                        execute_date=current,
                        side=FillSide.BUY,
                        states={IntentState.PENDING, IntentState.BLOCKED},
                    )
                } | {
                    lot.full_code for lot in self.store.list_lots(
                        strategy_version=self.strategy_version
                    )
                }
                at = datetime.combine(current, time(10), SHANGHAI_TZ)
                evidence = {
                    symbol: self.data.execution_evidence(
                        normalize_symbol(symbol), at=at
                    )
                    for symbol in sorted(symbols)
                }
                open_result = self.run_open(current)
                self.consume_realtime(current, evidence)
                close_result = self.run_close(current)
                day_end_result = self.run_day_end(current)
                realtime_result = self._begin("realtime", current)
                assert realtime_result is not None
                hashes.extend([
                    open_result.result_hash,
                    realtime_result.result_hash,
                    close_result.result_hash,
                    day_end_result.result_hash,
                ])
            current += timedelta(days=1)
        return ReplayResult(
            start=start, end=end, operation_hashes=hashes,
            result_hash=_hash(hashes),
        )


def create_quant_runtime(
    *,
    database_path: str | Path,
    strategy_version: str,
    shadow_mode: bool = True,
) -> QuantRuntime:
    """Build the plugin-first simulation runtime without broker dependencies.

    Args:
        database_path: SQLite ledger path.
        strategy_version: Isolated strategy configuration version.
        shadow_mode: Must remain true; real orders are unsupported.

    Returns:
        Configured simulation runtime.
    """
    from novae_api.storage.collector_batches import CollectorBatchStore
    from novae_api.storage.database import Database
    from novae_api.storage.quant_candidates import QuantCandidateStore
    from novae_api.storage.security_master import SecurityMasterStore
    from novae_api.storage.simulation import SimulationStore
    from novae_api.providers.astock.eastmoney import (
        EastmoneyClient,
        EastmoneyQuoteProvider,
    )
    from novae_api.providers.astock.history import (
        AStockHistoryRouter,
        BaiduKlineProvider,
        MootdxKlineProvider,
    )
    from novae_api.providers.astock.mootdx import MootdxQuoteProvider
    from novae_api.providers.astock.router import AStockRouter
    from novae_api.providers.astock.tencent import TencentQuoteProvider
    from novae_api.services.quant_candidates import QuantCandidateService
    from novae_api.services.quant_data import QuantDataService
    from novae_api.services.security_master import SecurityMasterService
    from novae_api.services.trading_calendar import ChinaTradingCalendar

    database = Database(database_path)
    database.initialize()
    batches = CollectorBatchStore(database)
    candidates = QuantCandidateStore(database)
    ledger = SimulationStore(database)
    config = default_simulation_config().model_copy(
        update={"strategy_version": strategy_version}
    )
    ledger.seed_accounts(config)
    eastmoney = EastmoneyClient()
    fallback_quotes = AStockRouter(
        primary_quote_providers=[TencentQuoteProvider(), MootdxQuoteProvider()],
        eastmoney=EastmoneyQuoteProvider(client=eastmoney),
    )
    fallback_history = AStockHistoryRouter(
        [MootdxKlineProvider(), BaiduKlineProvider()]
    )
    data = QuantDataService(
        batches,
        fallback_quotes=fallback_quotes,
        fallback_history=fallback_history,
    )
    master = SecurityMasterService(SecurityMasterStore(database), batches)

    class _QuoteProvider:
        name = "plugin_first_quant_data"
        def fetch_quotes(self, symbols: list) -> Any:
            return data.quotes(symbols, at=datetime.now(timezone.utc))

    from novae_api.services.quote_cache import QuoteSnapshotCache
    from novae_api.services.universe import UniverseService
    universe = UniverseService(
        master_provider=master,
        quote_cache=QuoteSnapshotCache(provider=_QuoteProvider()),
    )
    candidate_service = QuantCandidateService(
        security_master=master, universe=universe, data=data, store=candidates,
        strategy_version=strategy_version,
    )
    primary = ChinaTradingCalendar()
    fallback = PluginEvidenceTradingCalendar(
        data,
        fallback_calendar=ChinaTradingCalendar(),
    )
    return QuantRuntime(
        candidate_service=candidate_service, candidate_store=candidates,
        data=data, store=ledger, operations=RuntimeOperationStore(database),
        primary_calendar=primary, fallback_calendar=fallback,
        strategy_version=strategy_version, shadow_mode=shadow_mode,
    )
