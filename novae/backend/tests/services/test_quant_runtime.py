from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from novae_api.models.common import DataProvenance
from novae_api.models.market import Quote
from novae_api.models.quant_strategy import (
    STRATEGY_VERSION,
    QuantCandidate,
    QuantCandidateRun,
    StrategyAccountKind,
)
from novae_api.models.simulation import FillSide, IntentState, default_simulation_config
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.services.quant_data import ExecutionEvidence
from novae_api.services.quant_runtime import (
    QuantRuntime,
    RuntimeOperationBusy,
    RuntimeOperationStore,
)
from novae_api.storage.database import Database
from novae_api.storage.quant_candidates import QuantCandidateStore
from novae_api.storage.simulation import SimulationStore, StaleOperationClaim


SIGNAL_DAY = date(2026, 8, 24)
OPEN_DAY = date(2026, 8, 25)


class Calendar:
    def __init__(self, trading=True): self.trading = trading
    def is_trading_day(self, day): return self.trading
    def next_trading_day(self, day): return date.fromordinal(day.toordinal() + 1)


class Candidates:
    def __init__(self, store, version=STRATEGY_VERSION):
        self.store = store
        self.version = version
    def generate(self, day, *, operation_claim=None):
        existing = self.store.candidates_for(day, strategy_version=self.version)
        if existing is not None: return existing
        now = datetime(2026, 8, 25, 7, tzinfo=timezone.utc)
        run = QuantCandidateRun(
            id=f"run-{day}", signal_date=day,
            strategy_version=self.version,
            security_master_snapshot_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            bar_content_sha256="a" * 64, wencai_state="unavailable",
            inputs={}, created_at=now,
        )
        candidate = QuantCandidate(
            id=f"candidate-{day}", account=StrategyAccountKind.RSI,
            strategy_version=self.version,
            signal_date=day, full_code="600000.SH", name="浦发银行",
            industry="银行", score=80, amount=300_000_000, signal_atr=0.5,
            reasons=["test"], input_snapshot_id=run.id, created_at=now,
        )
        return self.store.freeze(
            run, [candidate], wencai=None,
            operation_claim=operation_claim,
        )


class Data:
    def execution_evidence(self, symbol, *, at):
        source_time = at
        provenance = DataProvenance(
            source="tonghuasun_plugin", source_timestamp=source_time,
            received_at=source_time, freshness="fresh",
        )
        return ExecutionEvidence(
            quote=Quote(
                code=symbol.code, exchange=symbol.exchange.value, name="浦发银行",
                price=10, open=10, high=10, low=10, limit_up=11, limit_down=9,
                is_suspended=False, trade_date=at.date(), timestamp=source_time,
                provenance=provenance,
            ),
            can_prove_fill=True, trade_state_conflict=False,
            corporate_action_verified=True, limit_up_locked=False,
            limit_down_locked=False,
        )


def make_runtime(tmp_path, *, fallback_trading=True, version=STRATEGY_VERSION):
    database = Database(tmp_path / "runtime.db")
    database.initialize()
    candidates = QuantCandidateStore(database)
    ledger = SimulationStore(database)
    config = default_simulation_config().model_copy(update={"strategy_version": version})
    ledger.seed_accounts(config)
    return QuantRuntime(
        candidate_service=Candidates(candidates, version), candidate_store=candidates,
        data=Data(), store=ledger, operations=RuntimeOperationStore(database),
        primary_calendar=Calendar(), fallback_calendar=Calendar(fallback_trading),
        strategy_version=version,
    )


def test_close_signal_becomes_next_session_buy_intent(tmp_path):
    runtime = make_runtime(tmp_path)
    result = runtime.run_close(SIGNAL_DAY)
    intents = runtime.store.list_intents(execute_date=OPEN_DAY)
    assert result.created_intents == 1
    assert intents[0].state is IntentState.PENDING


def test_restarting_open_cycle_does_not_duplicate_fill(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.run_close(SIGNAL_DAY)
    runtime.run_open(OPEN_DAY)
    runtime.run_open(OPEN_DAY)
    assert len(runtime.store.list_fills()) == 1
    assert runtime.store.list_fills()[0].quantity % 100 == 0


def test_conflicting_trading_calendars_stop_phase(tmp_path):
    runtime = make_runtime(tmp_path, fallback_trading=False)
    result = runtime.run_open(OPEN_DAY)
    assert result.degraded is True
    assert result.error_code == "CALENDAR_CONFLICT"
    assert result.created_fills == 0


def test_conflicting_trading_calendars_stop_realtime_fill(tmp_path):
    runtime = make_runtime(tmp_path, fallback_trading=False)
    result = runtime.consume_realtime(OPEN_DAY, {})
    assert result.degraded is True
    assert runtime.store.list_fills() == []


def test_realtime_retries_temporarily_blocked_buy(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.run_close(SIGNAL_DAY)
    fresh = runtime.data.execution_evidence(
        normalize_symbol("600000.SH"),
        at=datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc),
    )

    class MissingData:
        def execution_evidence(self, symbol, *, at):
            return ExecutionEvidence(None, False, False)

    runtime.data = MissingData()
    runtime.run_open(OPEN_DAY)
    assert runtime.store.list_intents(execute_date=OPEN_DAY)[0].state is IntentState.BLOCKED
    result = runtime.consume_realtime(OPEN_DAY, {"600000.SH": fresh})
    assert result.created_fills == 1
    repeated = runtime.consume_realtime(OPEN_DAY, {})
    assert repeated.created_fills == 1


def test_unexpired_operation_lease_blocks_second_process(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.operations.begin(runtime.strategy_version, "realtime", OPEN_DAY)
    competing = RuntimeOperationStore(runtime.store.database)
    with pytest.raises(RuntimeOperationBusy):
        competing.begin(runtime.strategy_version, "realtime", OPEN_DAY)


def test_same_runtime_blocks_concurrent_phase_invocation(tmp_path):
    runtime = make_runtime(tmp_path)
    with runtime.operations.invocation(
        runtime.strategy_version, "open", OPEN_DAY
    ):
        with pytest.raises(RuntimeOperationBusy):
            with runtime.operations.invocation(
                runtime.strategy_version, "open", OPEN_DAY
            ):
                pass


def test_terminal_result_is_idempotent_across_process_owners(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.operations.begin(runtime.strategy_version, "realtime", OPEN_DAY)
    terminal = runtime._result("realtime", OPEN_DAY)
    runtime.operations.complete(terminal)

    competing = RuntimeOperationStore(runtime.store.database)

    assert competing.complete(terminal) == terminal


def test_expired_open_operation_recovers_result_from_ledger(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.run_close(SIGNAL_DAY)
    runtime.operations.begin(runtime.strategy_version, "open", OPEN_DAY)
    intents = runtime.store.list_intents(execute_date=OPEN_DAY)
    at = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)
    runtime._evaluate_buy_intents(
        intents, trade_date=OPEN_DAY, at=at, runtime_phase="open"
    )
    with runtime.store.database.transaction(immediate=True) as connection:
        connection.execute(
            "UPDATE quant_runtime_operations SET lease_until = ? "
            "WHERE phase = 'open' AND trade_date = ?",
            ("2000-01-01T00:00:00+00:00", OPEN_DAY.isoformat()),
        )
    runtime.operations = RuntimeOperationStore(runtime.store.database)

    recovered = runtime.run_open(OPEN_DAY)

    assert recovered.created_fills == 1
    assert len(runtime.store.list_fills()) == 1


def test_old_owner_cannot_write_after_lease_takeover(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.run_close(SIGNAL_DAY)
    runtime.operations.begin(runtime.strategy_version, "open", OPEN_DAY)
    stale_claim = runtime.operations.claim_for(
        runtime.strategy_version, "open", OPEN_DAY
    )
    with runtime.store.database.transaction(immediate=True) as connection:
        connection.execute(
            "UPDATE quant_runtime_operations SET lease_until = ? "
            "WHERE phase = 'open' AND trade_date = ?",
            ("2000-01-01T00:00:00+00:00", OPEN_DAY.isoformat()),
        )
    new_owner = RuntimeOperationStore(runtime.store.database)
    new_owner.begin(runtime.strategy_version, "open", OPEN_DAY)
    intent = runtime.store.list_intents(execute_date=OPEN_DAY)[0]

    with pytest.raises(StaleOperationClaim):
        runtime.store.update_intent(
            intent.id, state=IntentState.BLOCKED, reason="STALE_OWNER",
            updated_at=datetime.now(timezone.utc),
            operation_claim=stale_claim,
        )


def test_old_owner_cannot_freeze_candidates_after_close_takeover(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.operations.begin(runtime.strategy_version, "close", SIGNAL_DAY)
    stale_claim = runtime.operations.claim_for(
        runtime.strategy_version, "close", SIGNAL_DAY
    )
    with runtime.store.database.transaction(immediate=True) as connection:
        connection.execute(
            "UPDATE quant_runtime_operations SET lease_until = ? "
            "WHERE phase = 'close' AND trade_date = ?",
            ("2000-01-01T00:00:00+00:00", SIGNAL_DAY.isoformat()),
        )
    new_owner = RuntimeOperationStore(runtime.store.database)
    new_owner.begin(runtime.strategy_version, "close", SIGNAL_DAY)

    with pytest.raises(RuntimeError, match="stale candidate-freeze"):
        runtime.candidate_service.generate(
            SIGNAL_DAY, operation_claim=stale_claim
        )


def test_custom_strategy_version_remains_isolated(tmp_path):
    runtime = make_runtime(tmp_path, version="a-stock-enhanced-v1.1.0")
    runtime.run_close(SIGNAL_DAY)
    runtime.run_open(OPEN_DAY)
    assert runtime.store.list_fills(strategy_version="a-stock-enhanced-v1.1.0")
    assert runtime.store.list_fills(strategy_version="a-stock-enhanced-v1.0.0") == []


def test_day_end_settles_t1_and_records_equity(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.run_close(SIGNAL_DAY)
    runtime.run_open(OPEN_DAY)
    runtime.run_day_end(OPEN_DAY)
    next_day = date(2026, 8, 26)
    runtime.run_day_end(next_day)
    assert runtime.store.list_lots()[0].sellable_quantity > 0
    assert len(runtime.store.daily_equity()) == 6


def test_day_end_reuses_its_lease_when_realtime_is_owned_elsewhere(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.run_close(SIGNAL_DAY)
    runtime.run_open(OPEN_DAY)
    other_owner = RuntimeOperationStore(runtime.store.database)
    other_owner.begin(runtime.strategy_version, "realtime", OPEN_DAY)

    result = runtime.run_day_end(OPEN_DAY)

    assert result.phase == "day_end"
    assert result.degraded is False
    assert runtime.operations.claim_for(
        runtime.strategy_version, "day_end", OPEN_DAY
    ) is not None


def test_day_end_session_30_creates_and_executes_max_hold_exit(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.run_close(SIGNAL_DAY)
    runtime.run_open(OPEN_DAY)
    runtime.store.settle_t1(date(2026, 8, 26))
    for ordinal in range(28):
        runtime.store.advance_holding_sessions(
            date(2026, 9, 1 + ordinal),
            strategy_version=runtime.strategy_version,
        )
    result = runtime.run_day_end(date(2026, 9, 29))
    sells = [fill for fill in runtime.store.list_fills() if fill.side is FillSide.SELL]
    assert result.created_fills == 1
    assert sells[0].quantity > 0
