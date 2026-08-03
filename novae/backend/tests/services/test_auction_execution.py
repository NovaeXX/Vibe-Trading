from datetime import date, datetime, timezone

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
from novae_api.services.auction_execution import (
    AuctionExecutionTracker,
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
