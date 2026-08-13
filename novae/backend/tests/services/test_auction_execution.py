from datetime import date, datetime, timezone

import pytest

from novae_api.models.auction import (
    AuctionExecutionState,
    AuctionFormalState,
    AuctionScoreBreakdown,
    AuctionSignal,
    FinalAuctionSnapshot,
    TradePrint,
)
from novae_api.models.common import RiskGate
from novae_api.models.market import Quote
import novae_api.services.auction_execution as execution_module
from novae_api.services.auction_execution import (
    AuctionExecutionTracker,
    evaluate_auction_order,
    evaluate_execution,
)


NOW = datetime(2026, 8, 3, 1, 30, 5, tzinfo=timezone.utc)


def signal(state: AuctionFormalState = AuctionFormalState.TRIGGERED) -> AuctionSignal:
    final = FinalAuctionSnapshot(
        trade_date=date(2026, 8, 3),
        source_timestamp=datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc),
        price=10.42,
        previous_close=10,
        limit_up=11,
        volume=8_000_000,
        amount=80_000_000,
        source="tencent",
    )
    breakdown = AuctionScoreBreakdown(
        market_sentiment=15,
        sector_strength=15,
        previous_board=20,
        final_auction=18,
        popularity_fund=8,
        total=76,
    )
    return AuctionSignal(
        id="signal-1",
        trade_date=date(2026, 8, 3),
        code="600000",
        exchange="SH",
        name="浦发银行",
        strategy_version="auction-board-v1.0.0",
        score=76,
        formal_state=state,
        breakdown=breakdown,
        final_auction=final,
        risk_gate=RiskGate.PASSED,
        created_at=datetime(2026, 8, 3, 1, 25, 1, tzinfo=timezone.utc),
    )


def quote(*, price: float = 10.48, timestamp: datetime = NOW) -> Quote:
    return Quote(
        code="600000",
        exchange="SH",
        name="浦发银行",
        price=price,
        previous_close=10,
        open=10.40,
        high=max(price, 10.48),
        low=min(price, 10.38),
        limit_up=11,
        timestamp=timestamp,
    )


def prints(*, sell_share: float = 0.35) -> list[TradePrint]:
    sell_volume = 10_000 * sell_share
    buy_volume = 10_000 - sell_volume
    return [
        TradePrint(
            symbol="600000.SH",
            timestamp=NOW,
            price=10.48,
            volume=buy_volume,
            direction="buy",
        ),
        TradePrint(
            symbol="600000.SH",
            timestamp=NOW,
            price=10.47,
            volume=sell_volume,
            direction="sell",
        ),
    ]


def test_execution_cannot_upgrade_non_triggered_signal() -> None:
    decision = evaluate_execution(
        signal(AuctionFormalState.CONFIRM_OPEN),
        quote(),
        prints(),
        now=NOW,
        freshness_seconds=2,
    )

    assert decision.state is AuctionExecutionState.WAIT
    assert "正式信号" in decision.reason


def test_triggered_signal_allows_execution_when_open_is_healthy() -> None:
    decision = evaluate_execution(
        signal(),
        quote(),
        prints(),
        now=NOW,
        freshness_seconds=2,
    )

    assert decision.state is AuctionExecutionState.ALLOW
    assert decision.reference_price == 10.48
    assert decision.payload["sell_pressure"] == 0.35


def test_triggered_signal_creates_a_simulated_order_at_the_final_auction() -> None:
    decision = evaluate_auction_order(signal(), now=signal().created_at)

    assert decision.state is AuctionExecutionState.PENDING_ORDER
    assert decision.reference_price == signal().final_auction.price
    assert decision.payload["trigger_path"] == "final_auction_order"


def test_non_triggered_signal_does_not_create_a_simulated_order() -> None:
    decision = evaluate_auction_order(
        signal(AuctionFormalState.CONFIRM_OPEN),
        now=signal().created_at,
    )

    assert decision.state is AuctionExecutionState.WAIT


def test_persistent_sell_pressure_cancels_execution() -> None:
    decision = evaluate_execution(
        signal(),
        quote(price=10.15),
        prints(sell_share=0.75),
        now=NOW,
        freshness_seconds=2,
    )

    assert decision.state is AuctionExecutionState.CANCEL
    assert "卖出压力" in decision.reason


def test_stale_quote_can_only_wait() -> None:
    stale = datetime(2026, 8, 3, 1, 29, 50, tzinfo=timezone.utc)
    decision = evaluate_execution(
        signal(),
        quote(timestamp=stale),
        prints(),
        now=NOW,
        freshness_seconds=2,
    )

    assert decision.state is AuctionExecutionState.WAIT
    assert decision.payload["data_delayed"] is True


def test_cancel_is_terminal_for_the_trading_day() -> None:
    tracker = AuctionExecutionTracker()
    cancel = evaluate_execution(
        signal(),
        quote(price=10.15),
        prints(sell_share=0.75),
        now=NOW,
        freshness_seconds=2,
    )
    allow = evaluate_execution(
        signal(),
        quote(),
        prints(),
        now=NOW,
        freshness_seconds=2,
    )

    assert tracker.apply("signal-1", cancel).state is AuctionExecutionState.CANCEL
    assert tracker.apply("signal-1", allow).state is AuctionExecutionState.CANCEL


@pytest.mark.parametrize(
    "terminal_state",
    [
        AuctionExecutionState.ALLOW,
        AuctionExecutionState.CANCEL,
        AuctionExecutionState.UNTRADEABLE,
    ],
)
def test_all_execution_terminal_states_cannot_regress_to_wait(terminal_state) -> None:
    tracker = AuctionExecutionTracker()
    terminal = execution_module.AuctionExecutionDecision(
        state=terminal_state,
        source_timestamp=NOW,
        reference_price=10.48,
        reason="terminal",
        payload={},
    )
    waiting = execution_module.AuctionExecutionDecision(
        state=AuctionExecutionState.WAIT,
        source_timestamp=NOW,
        reference_price=10.48,
        reason="stale quote",
        payload={"data_delayed": True},
    )

    tracker.apply("signal-1", terminal)

    assert tracker.apply("signal-1", waiting).state is terminal_state


def test_weak_signal_can_promote_when_early_intraday_strength_is_confirmed() -> None:
    candidate = signal(AuctionFormalState.WEAK).model_copy(
        update={
            "score": 40,
            "breakdown": signal().breakdown.model_copy(
                update={
                    "market_sentiment": 13.5,
                    "sector_strength": 7,
                    "previous_board": 12.5,
                    "final_auction": 3,
                    "popularity_fund": 4,
                    "total": 40,
                }
            ),
        }
    )
    live = quote(price=10.68).model_copy(
        update={
            "pct": 6.8,
            "high": 10.72,
            "turnover": 3.2,
            "volume_ratio": 1.6,
        }
    )

    decision = execution_module.evaluate_intraday_promotion(
        candidate,
        live,
        now=NOW,
        freshness_seconds=4,
    )

    assert decision.state is AuctionExecutionState.ALLOW
    assert decision.payload["trigger_path"] == "intraday_promotion"


def test_intraday_readiness_allows_strong_live_confirmation_to_offset_soft_sector_score() -> None:
    candidate = signal(AuctionFormalState.CONFIRM_OPEN).model_copy(
        update={
            "score": 59,
            "breakdown": signal().breakdown.model_copy(
                update={
                    "market_sentiment": 15.4,
                    "sector_strength": 3.5,
                    "previous_board": 18,
                    "final_auction": 20,
                    "popularity_fund": 5,
                    "total": 61.9,
                }
            ),
        }
    )
    live = quote(price=10.92).model_copy(
        update={
            "pct": 9.2,
            "high": 10.94,
            "turnover": 4.8,
            "volume_ratio": 2.4,
        }
    )

    decision = execution_module.evaluate_intraday_promotion(
        candidate,
        live,
        now=NOW,
        freshness_seconds=4,
    )

    assert decision.state is AuctionExecutionState.ALLOW
    assert decision.payload["execution_readiness"] >= decision.payload["minimum_readiness"]


def test_intraday_promotion_never_backfills_a_stock_already_at_limit_up() -> None:
    candidate = signal(AuctionFormalState.WEAK).model_copy(
        update={
            "score": 40,
            "breakdown": signal().breakdown.model_copy(
                update={
                    "market_sentiment": 13.5,
                    "sector_strength": 7,
                    "previous_board": 12.5,
                    "final_auction": 3,
                    "popularity_fund": 4,
                    "total": 40,
                }
            ),
        }
    )
    sealed = quote(price=11).model_copy(
        update={"pct": 10, "high": 11, "turnover": 4, "volume_ratio": 2}
    )

    decision = execution_module.evaluate_intraday_promotion(
        candidate,
        sealed,
        now=NOW,
        freshness_seconds=4,
    )

    assert decision.state is AuctionExecutionState.UNTRADEABLE
    assert "涨停" in decision.reason


@pytest.mark.parametrize(
    ("signal_update", "quote_update"),
    [
        ({"sector_strength": None}, {}),
        ({}, {"high": None}),
        ({}, {"limit_up": None}),
    ],
)
def test_intraday_promotion_requires_complete_tradeability_evidence(
    signal_update: dict[str, float | None],
    quote_update: dict[str, float | None],
) -> None:
    candidate = signal(AuctionFormalState.WEAK).model_copy(
        update={
            "score": 40,
            "breakdown": signal().breakdown.model_copy(
                update={
                    "market_sentiment": 13.5,
                    "sector_strength": 7,
                    "previous_board": 12.5,
                    "final_auction": 3,
                    "popularity_fund": 4,
                    "total": 40,
                    **signal_update,
                }
            ),
        }
    )
    live = quote(price=10.68).model_copy(
        update={
            "pct": 6.8,
            "high": 10.72,
            "turnover": 3.2,
            "volume_ratio": 1.6,
            **quote_update,
        }
    )

    decision = execution_module.evaluate_intraday_promotion(
        candidate,
        live,
        now=NOW,
        freshness_seconds=4,
    )

    assert decision.state is AuctionExecutionState.WAIT


def test_formal_execution_waits_when_limit_up_price_is_missing() -> None:
    live = quote().model_copy(update={"limit_up": None})

    decision = evaluate_execution(
        signal(),
        live,
        prints(),
        now=NOW,
        freshness_seconds=2,
    )

    assert decision.state is AuctionExecutionState.WAIT
    assert "涨停价" in decision.reason


def test_formal_signal_uses_intraday_promotion_after_opening_window() -> None:
    candidate = signal(AuctionFormalState.TRIGGERED)
    live = quote(price=10.68).model_copy(
        update={
            "pct": 6.8,
            "high": 10.72,
            "turnover": 3.2,
            "volume_ratio": 1.6,
        }
    )

    decision = execution_module.evaluate_current_execution(
        candidate,
        live,
        [],
        now=NOW,
        freshness_seconds=4,
        opening_window=False,
    )

    assert decision.state is AuctionExecutionState.ALLOW
    assert decision.payload["trigger_path"] == "intraday_promotion"


def test_late_session_requires_first_board_or_reseal_setup() -> None:
    candidate = signal(AuctionFormalState.WEAK).model_copy(
        update={
            "score": 76,
            "breakdown": signal().breakdown.model_copy(
                update={
                    "market_sentiment": 18,
                    "sector_strength": 16,
                    "previous_board": 22,
                    "final_auction": 12,
                    "popularity_fund": 8,
                    "total": 76,
                    "inputs": {"candidate": {"previous_limit_days": 2}},
                }
            ),
        }
    )
    live = quote(price=10.68).model_copy(
        update={"pct": 6.8, "high": 10.72, "turnover": 4, "volume_ratio": 2}
    )

    decision = execution_module.evaluate_current_execution(
        candidate,
        live,
        [],
        now=NOW,
        freshness_seconds=20,
        opening_window=False,
        late_session=True,
    )

    assert decision.state is AuctionExecutionState.WAIT
    assert decision.reason == "午后仅等待首板或回封结构确认"
