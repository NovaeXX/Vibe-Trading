from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from novae_api.models.common import DataProvenance
from novae_api.models.market import Quote
from novae_api.models.quant_strategy import QuantCandidate, StrategyAccountKind
from novae_api.models.simulation import IntentState, SimulationLot, StrategyAccount
from novae_api.services.a_share_execution import (
    CorporateActionEvidence,
    CorporateActionUnverified,
    FeeSchedule,
    apply_corporate_action,
    calculate_lot_quantity,
    evaluate_buy,
    evaluate_exit,
    expire_buy_intent,
)
from novae_api.services.quant_data import ExecutionEvidence


SIGNAL_DATE = date(2026, 8, 25)
NEXT_DAY = date(2026, 8, 26)
DAY_AFTER_NEXT = date(2026, 8, 27)
NOW = datetime(2026, 8, 26, 1, 25, tzinfo=timezone.utc)


def candidate(**updates) -> QuantCandidate:
    values = {
        "id": "candidate-execution",
        "account": StrategyAccountKind.RSI,
        "signal_date": SIGNAL_DATE,
        "full_code": "600000.SH",
        "name": "浦发银行",
        "industry": "银行",
        "score": 80,
        "amount": 300_000_000,
        "signal_atr": 0.5,
        "reasons": ["test"],
        "input_snapshot_id": "run-execution",
        "created_at": NOW - timedelta(days=1),
    }
    values.update(updates)
    return QuantCandidate(**values)


def account(**updates) -> StrategyAccount:
    values = {
        "account": StrategyAccountKind.RSI,
        "strategy_version": "a-stock-enhanced-v1.0.0",
        "cash": Decimal("100000.00"),
        "initial_cash": Decimal("100000.00"),
        "equity": Decimal("100000.00"),
        "max_positions": 10,
        "max_daily_entries": 2,
        "max_industry_positions": 4,
        "target_weight": Decimal("0.10"),
        "open_symbols": [],
        "position_count": 0,
        "daily_entry_count": 0,
        "industry_position_counts": {},
    }
    values.update(updates)
    return StrategyAccount(**values)


def evidence(
    *,
    price: float | None = 10.0,
    suspended: bool | None = False,
    freshness: str = "fresh",
    limit_up: float = 11.0,
    limit_down: float = 9.0,
    open_price: float | None = None,
    high: float | None = None,
    low: float | None = None,
    can_prove: bool = True,
    corporate_action_verified: bool = True,
    trade_date: date = NEXT_DAY,
    limit_up_locked: bool | None = False,
    limit_down_locked: bool | None = False,
) -> ExecutionEvidence:
    source_time = datetime.combine(trade_date, time(1, 25), timezone.utc)
    quote = None
    if price is not None:
        quote = Quote(
            code="600000",
            exchange="SH",
            name="浦发银行",
            price=price,
            previous_close=10.0,
            open=open_price,
            high=high,
            low=low,
            limit_up=limit_up,
            limit_down=limit_down,
            is_suspended=suspended,
            trade_date=trade_date,
            timestamp=source_time,
            provenance=DataProvenance(
                source="tonghuasun_plugin",
                source_timestamp=source_time,
                received_at=source_time,
                freshness=freshness,
            ),
        )
    return ExecutionEvidence(
        quote=quote,
        can_prove_fill=can_prove,
        trade_state_conflict=False,
        corporate_action_verified=corporate_action_verified,
        limit_up_locked=limit_up_locked,
        limit_down_locked=limit_down_locked,
    )


def lot(**updates) -> SimulationLot:
    values = {
        "id": "lot-1",
        "candidate_id": "candidate-execution",
        "account": StrategyAccountKind.RSI,
        "strategy_version": "a-stock-enhanced-v1.0.0",
        "full_code": "600000.SH",
        "entry_fill_id": "fill-buy-1",
        "quantity": 100,
        "sellable_quantity": 100,
        "entry_trade_date": NEXT_DAY,
        "entry_price": Decimal("10.000000"),
        "signal_atr": Decimal("0.500000"),
        "stop_price": Decimal("9.250000"),
        "target_price": Decimal("11.500000"),
        "holding_sessions": 10,
    }
    values.update(updates)
    return SimulationLot(**values)


@pytest.mark.parametrize(
    ("market", "reason"),
    [
        (evidence(suspended=True), "SUSPENDED"),
        (evidence(price=11.0, limit_up_locked=True), "LIMIT_UP_LOCKED"),
        (evidence(freshness="stale", can_prove=False), "STALE_DATA"),
        (evidence(price=None, can_prove=False), "NO_TRADE_EVIDENCE"),
    ],
)
def test_buy_blocks_without_real_execution_evidence(market, reason) -> None:
    decision = evaluate_buy(candidate(), account(), market, trade_date=NEXT_DAY)

    assert decision.state is IntentState.BLOCKED
    assert decision.reason_code == reason


def test_buy_quantity_rounds_down_to_hundred_shares() -> None:
    assert calculate_lot_quantity(
        Decimal("10000"), Decimal("10.23"), FeeSchedule()
    ) == 900


def test_buy_freezes_atr_risk_prices_and_account_limits() -> None:
    decision = evaluate_buy(
        candidate(), account(), evidence(), trade_date=NEXT_DAY
    )
    duplicate = evaluate_buy(
        candidate(),
        account(open_symbols=["600000.SH"], position_count=1),
        evidence(),
        trade_date=NEXT_DAY,
    )

    assert decision.state is IntentState.FILLED
    assert decision.quantity == 900
    assert decision.stop_price == Decimal("9.25")
    assert decision.target_price == Decimal("11.50")
    assert duplicate.reason_code == "DUPLICATE_SYMBOL"


@pytest.mark.parametrize(
    ("updates", "reason"),
    [
        ({"position_count": 10}, "POSITION_LIMIT"),
        ({"daily_entry_count": 2}, "DAILY_ENTRY_LIMIT"),
        ({"industry_position_counts": {"银行": 4}}, "INDUSTRY_LIMIT"),
    ],
)
def test_buy_respects_each_account_position_gate(updates, reason) -> None:
    decision = evaluate_buy(
        candidate(), account(**updates), evidence(), trade_date=NEXT_DAY
    )

    assert decision.state is IntentState.BLOCKED
    assert decision.reason_code == reason


def test_blocked_buy_expires_after_single_execution_session() -> None:
    first = evaluate_buy(
        candidate(), account(), evidence(price=11.0, limit_up_locked=True),
        trade_date=NEXT_DAY,
    )
    second = expire_buy_intent(first, at_trade_date=DAY_AFTER_NEXT)

    assert first.state is IntentState.BLOCKED
    assert second.state is IntentState.EXPIRED


def test_t1_blocks_same_day_exit_even_after_stop() -> None:
    decision = evaluate_exit(
        lot(sellable_quantity=0),
        evidence(price=8.8),
        trade_date=NEXT_DAY,
    )

    assert decision.state is IntentState.DEFERRED_EXIT
    assert decision.reason_code == "T1_UNSETTLED"


def test_limit_down_exit_is_deferred_until_first_tradable_session() -> None:
    first = evaluate_exit(
        lot(),
        evidence(
            price=9.0,
            trade_date=DAY_AFTER_NEXT,
            limit_down_locked=True,
        ),
        trade_date=DAY_AFTER_NEXT,
    )
    second = evaluate_exit(
        lot(),
        evidence(price=9.2, trade_date=date(2026, 8, 28)),
        trade_date=date(2026, 8, 28),
        prior=first,
    )

    assert first.state is IntentState.DEFERRED_EXIT
    assert first.reason_code == "LIMIT_DOWN_LOCKED"
    assert second.state is IntentState.FILLED
    assert second.original_trigger_at == first.original_trigger_at
    assert second.exit_reason == first.exit_reason


def test_repeated_blocked_ticks_do_not_increment_deferred_sessions() -> None:
    first = evaluate_exit(
        lot(), evidence(
            price=9.0,
            trade_date=DAY_AFTER_NEXT,
            limit_down_locked=True,
        ),
        trade_date=DAY_AFTER_NEXT,
    )
    repeated = evaluate_exit(
        lot(), evidence(
            price=9.0,
            trade_date=DAY_AFTER_NEXT,
            limit_down_locked=True,
        ),
        trade_date=DAY_AFTER_NEXT, prior=first,
    )

    assert first.deferred_sessions == 1
    assert repeated.deferred_sessions == 1


def test_limit_price_is_tradable_when_lock_evidence_is_explicitly_false() -> None:
    buy = evaluate_buy(
        candidate(), account(),
        evidence(price=11.0, limit_up_locked=False),
        trade_date=NEXT_DAY,
    )

    assert buy.state is IntentState.FILLED


def test_daily_bar_touching_stop_and_target_chooses_stop() -> None:
    decision = evaluate_exit(
        lot(),
        evidence(
            price=10,
            open_price=9.0,
            high=12.0,
            low=8.8,
            trade_date=DAY_AFTER_NEXT,
        ),
        trade_date=DAY_AFTER_NEXT,
    )

    assert decision.state is IntentState.FILLED
    assert decision.reason_code == "STOP_LOSS"
    assert decision.price == Decimal("9.00")


def test_unresolved_corporate_action_defers_exit() -> None:
    decision = evaluate_exit(
        lot(),
        evidence(
            price=9.0,
            corporate_action_verified=False,
            trade_date=DAY_AFTER_NEXT,
        ),
        trade_date=DAY_AFTER_NEXT,
    )

    assert decision.state is IntentState.DEFERRED_EXIT
    assert decision.reason_code == "CORPORATE_ACTION_UNVERIFIED"


def test_max_hold_trigger_survives_missing_market_data() -> None:
    decision = evaluate_exit(
        lot(holding_sessions=30),
        evidence(price=None, can_prove=False, trade_date=DAY_AFTER_NEXT),
        trade_date=DAY_AFTER_NEXT,
    )

    assert decision.state is IntentState.DEFERRED_EXIT
    assert decision.exit_reason.value == "max_hold"
    assert decision.original_trigger_at is not None


def test_stop_loss_remains_conservative_on_session_thirty() -> None:
    decision = evaluate_exit(
        lot(holding_sessions=30),
        evidence(price=9.2, trade_date=DAY_AFTER_NEXT),
        trade_date=DAY_AFTER_NEXT,
    )

    assert decision.exit_reason.value == "stop_loss"


def test_filled_exit_replay_is_terminal_and_idempotent() -> None:
    first = evaluate_exit(
        lot(), evidence(price=9.2, trade_date=DAY_AFTER_NEXT),
        trade_date=DAY_AFTER_NEXT,
    )
    replayed = evaluate_exit(
        lot(), evidence(price=8.0, trade_date=date(2026, 8, 28)),
        trade_date=date(2026, 8, 28), prior=first,
    )

    assert first.state is IntentState.FILLED
    assert replayed is first


def test_verified_corporate_action_can_create_odd_lot_adjustment() -> None:
    action = CorporateActionEvidence(
        id="action-1",
        event="split",
        effective_date=DAY_AFTER_NEXT,
        quantity_multiplier=Decimal("1.37"),
        source_timestamp=NOW + timedelta(days=1),
        provenance={"source": "tonghuasun_plugin"},
        verified=True,
    )

    adjustment = apply_corporate_action(lot(), action)

    assert adjustment.adjusted_lot.quantity == 137
    assert adjustment.adjusted_lot.sellable_quantity == 137
    assert adjustment.content_sha256
    with pytest.raises(ValidationError):
        adjustment.new_quantity = 1
    with pytest.raises(CorporateActionUnverified):
        apply_corporate_action(lot(), action.model_copy(update={"verified": False}))
