from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from novae_api.models.quant_strategy import (
    QuantCandidate,
    QuantCandidateRun,
    StrategyAccountKind,
)
from novae_api.models.simulation import (
    FillSide,
    IntentState,
    SimulationFill,
    SimulationIntent,
    default_simulation_config,
)
from novae_api.storage.database import Database
from novae_api.storage.quant_candidates import QuantCandidateStore
from novae_api.storage.simulation import (
    ImmutableFillConflict,
    InsufficientSimulationCash,
    SimulationStore,
    T1SettlementViolation,
    UnsellableQuantity,
)


SIGNAL_DATE = date(2026, 8, 25)
TRADE_DATE = date(2026, 8, 26)
NOW = datetime(2026, 8, 26, 1, 30, tzinfo=timezone.utc)


def simulation_store(tmp_path) -> SimulationStore:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    candidate_store = QuantCandidateStore(database)
    run = QuantCandidateRun(
        id="run-ledger-test",
        signal_date=SIGNAL_DATE,
        security_master_snapshot_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        bar_content_sha256="a" * 64,
        wencai_state="unavailable",
        inputs={},
        created_at=NOW,
    )
    candidate = QuantCandidate(
        id="candidate-ledger-test",
        account=StrategyAccountKind.RSI,
        signal_date=SIGNAL_DATE,
        full_code="600000.SH",
        name="浦发银行",
        score=80,
        amount=300_000_000,
        signal_atr=0.5,
        reasons=["test"],
        input_snapshot_id=run.id,
        created_at=NOW,
    )
    candidate_store.freeze(run, [candidate], wencai=None)
    return SimulationStore(database)


def buy_intent() -> SimulationIntent:
    return SimulationIntent(
        id="intent-buy-1",
        candidate_id="candidate-ledger-test",
        account=StrategyAccountKind.RSI,
        full_code="600000.SH",
        side=FillSide.BUY,
        state=IntentState.PENDING,
        requested_quantity=100,
        trigger_at=NOW,
        reason="next_session_open",
        created_at=NOW,
        updated_at=NOW,
    )


def buy_fill(**updates) -> SimulationFill:
    values = {
        "id": "fill-buy-1",
        "intent_id": "intent-buy-1",
        "lot_id": "lot-1",
        "account": StrategyAccountKind.RSI,
        "full_code": "600000.SH",
        "side": FillSide.BUY,
        "quantity": 100,
        "price": Decimal("10.000000"),
        "fee": Decimal("5.00"),
        "trade_date": TRADE_DATE,
        "source_timestamp": NOW,
        "provenance": {"source": "tonghuasun_plugin", "traceId": "trace-1"},
        "signal_atr": Decimal("0.500000"),
        "stop_price": Decimal("9.000000"),
        "target_price": Decimal("12.000000"),
    }
    values.update(updates)
    return SimulationFill(**values)


def seeded(tmp_path) -> SimulationStore:
    store = simulation_store(tmp_path)
    store.seed_accounts(default_simulation_config())
    return store


def test_three_accounts_do_not_share_cash(tmp_path) -> None:
    store = seeded(tmp_path)

    store.debit(StrategyAccountKind.RSI, Decimal("10000.00"))

    assert store.account(StrategyAccountKind.RSI).cash == Decimal("90000.00")
    assert store.account(
        StrategyAccountKind.MARKET_STABILIZATION
    ).cash == Decimal("100000.00")


def test_buy_fill_is_atomic_and_cannot_be_repriced(tmp_path) -> None:
    store = seeded(tmp_path)
    store.create_intent(buy_intent())
    first = buy_fill()

    lot = store.record_fill(first)

    assert lot.quantity == 100
    assert lot.sellable_quantity == 0
    assert store.account(StrategyAccountKind.RSI).cash == Decimal("98995.00")
    assert store.intent(first.intent_id).state is IntentState.FILLED
    assert store.record_fill(first) == lot
    with pytest.raises(ImmutableFillConflict):
        store.record_fill(first.model_copy(update={"price": Decimal("10.010000")}))


def test_insufficient_cash_rolls_back_fill_and_lot(tmp_path) -> None:
    store = seeded(tmp_path)
    store.create_intent(buy_intent().model_copy(update={
        "requested_quantity": 10_000,
    }))

    with pytest.raises(InsufficientSimulationCash):
        store.record_fill(buy_fill(quantity=10_000, price=Decimal("100.000000")))

    assert store.fill("fill-buy-1") is None
    assert store.lot("lot-1") is None
    assert store.account(StrategyAccountKind.RSI).cash == Decimal("100000.00")


def test_t1_settlement_and_exit_fill_use_sellable_quantity(tmp_path) -> None:
    store = seeded(tmp_path)
    store.create_intent(buy_intent())
    store.record_fill(buy_fill())
    store.settle_t1(TRADE_DATE)
    assert store.lot("lot-1").sellable_quantity == 0
    store.settle_t1(date(2026, 8, 27))
    assert store.lot("lot-1").sellable_quantity == 100

    t0_intent = SimulationIntent(
        id="intent-sell-t0",
        candidate_id="candidate-ledger-test",
        lot_id="lot-1",
        account=StrategyAccountKind.RSI,
        full_code="600000.SH",
        side=FillSide.SELL,
        state=IntentState.PENDING,
        requested_quantity=100,
        trigger_at=NOW,
        reason="stop_loss",
        created_at=NOW,
        updated_at=NOW,
    )
    store.request_exit(t0_intent)
    t0_fill = buy_fill(
        id="fill-sell-t0",
        intent_id=t0_intent.id,
        side=FillSide.SELL,
        quantity=100,
        signal_atr=None,
        stop_price=None,
        target_price=None,
    )
    with pytest.raises(T1SettlementViolation):
        store.record_exit_fill(t0_fill)

    next_day = datetime(2026, 8, 27, 1, 30, tzinfo=timezone.utc)
    exit_intent = SimulationIntent(
        id="intent-sell-1",
        candidate_id="candidate-ledger-test",
        lot_id="lot-1",
        account=StrategyAccountKind.RSI,
        full_code="600000.SH",
        side=FillSide.SELL,
        state=IntentState.PENDING,
        requested_quantity=101,
        trigger_at=NOW,
        reason="take_profit",
        created_at=NOW,
        updated_at=NOW,
    )
    store.request_exit(exit_intent)
    excessive = buy_fill(
        id="fill-sell-1",
        intent_id=exit_intent.id,
        side=FillSide.SELL,
        quantity=101,
        price=Decimal("11.000000"),
        fee=Decimal("6.00"),
        trade_date=date(2026, 8, 27),
        source_timestamp=next_day,
        signal_atr=None,
        stop_price=None,
        target_price=None,
    )
    with pytest.raises(UnsellableQuantity):
        store.record_exit_fill(excessive)

    executable_intent = exit_intent.model_copy(update={
        "id": "intent-sell-2",
        "requested_quantity": 100,
    })
    store.request_exit(executable_intent)
    sold = excessive.model_copy(update={
        "id": "fill-sell-2",
        "intent_id": executable_intent.id,
        "quantity": 100,
    })
    lot = store.record_exit_fill(sold)

    assert lot.quantity == 0
    assert lot.sellable_quantity == 0
    assert store.account(StrategyAccountKind.RSI).cash == Decimal("100089.00")


def test_holding_session_advance_is_idempotent_per_trade_date(tmp_path) -> None:
    store = seeded(tmp_path)
    store.create_intent(buy_intent())
    store.record_fill(buy_fill())

    first = store.advance_holding_sessions(date(2026, 8, 27))
    second = store.advance_holding_sessions(date(2026, 8, 27))

    assert first[0].holding_sessions == 2
    assert second == []
    assert store.lot("lot-1").holding_sessions == 2
