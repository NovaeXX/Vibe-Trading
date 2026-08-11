from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from novae_api.models.auction import (
    AuctionFormalState,
    AuctionScoreBreakdown,
    AuctionSignal,
    AuctionSimulatedTrade,
    AuctionTradeState,
    FinalAuctionSnapshot,
)
from novae_api.models.common import RiskGate


def valid_breakdown() -> AuctionScoreBreakdown:
    return AuctionScoreBreakdown(
        market_sentiment=15,
        sector_strength=14,
        previous_board=18,
        final_auction=19,
        popularity_fund=8,
        total=74,
        inputs={"auction_change_pct": 4.2},
        missing_reasons={},
    )


def valid_final_auction() -> FinalAuctionSnapshot:
    return FinalAuctionSnapshot(
        trade_date=date(2026, 8, 3),
        source_timestamp=datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc),
        price=10.42,
        previous_close=10.0,
        limit_up=11.0,
        volume=1_200_000,
        amount=12_500_000,
        source="tencent",
    )


def test_final_auction_requires_timezone_aware_source_timestamp() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        FinalAuctionSnapshot(
            trade_date=date(2026, 8, 3),
            source_timestamp=datetime(2026, 8, 3, 9, 25),
            price=10.42,
            previous_close=10.0,
            limit_up=11.0,
            volume=1_200_000,
            amount=12_500_000,
            source="tencent",
        )


def test_auction_breakdown_total_must_equal_component_sum() -> None:
    with pytest.raises(ValidationError, match="component sum"):
        valid_breakdown().model_copy(update={"total": 99}, deep=True).model_validate(
            {
                **valid_breakdown().model_dump(),
                "total": 99,
            }
        )


def test_auction_signal_preserves_strategy_version_and_final_snapshot() -> None:
    signal = AuctionSignal(
        id="signal-1",
        trade_date=date(2026, 8, 3),
        code="600000",
        exchange="SH",
        name="浦发银行",
        strategy_version="auction-board-v1.0.0",
        score=74,
        formal_state=AuctionFormalState.TRIGGERED,
        breakdown=valid_breakdown(),
        final_auction=valid_final_auction(),
        risk_gate=RiskGate.PASSED,
        risk_flags=[],
        created_at=datetime(2026, 8, 3, 1, 25, 1, tzinfo=timezone.utc),
    )

    assert signal.strategy_version == "auction-board-v1.0.0"
    assert signal.final_auction.amount == 12_500_000


def test_incomplete_signal_may_keep_final_snapshot_missing() -> None:
    signal = AuctionSignal(
        id="signal-incomplete",
        trade_date=date(2026, 8, 3),
        code="600000",
        exchange="SH",
        name="浦发银行",
        strategy_version="auction-board-v1.0.0",
        score=55,
        formal_state=AuctionFormalState.INCOMPLETE,
        breakdown=AuctionScoreBreakdown(
            market_sentiment=15,
            sector_strength=14,
            previous_board=18,
            final_auction=None,
            popularity_fund=8,
            total=55,
            inputs={},
            missing_reasons={"final_auction": "缺少最终竞价快照"},
        ),
        final_auction=None,
        risk_gate=RiskGate.PASSED,
        risk_flags=[],
        created_at=datetime(2026, 8, 3, 1, 25, 1, tzinfo=timezone.utc),
    )

    assert signal.final_auction is None


def test_simulated_trade_requires_complete_exit_tuple() -> None:
    with pytest.raises(ValidationError, match="exit fields must be recorded together"):
        AuctionSimulatedTrade(
            id="trade-1",
            signal_id="signal-1",
            strategy_version="auction-board-v1.4.0",
            code="600000",
            exchange="SH",
            name="浦发银行",
            state=AuctionTradeState.CLOSED,
            entry_timestamp=datetime(2026, 8, 3, 1, 30, tzinfo=timezone.utc),
            entry_price=10.0,
            highest_price=10.5,
            exit_timestamp=datetime(2026, 8, 4, 6, 55, tzinfo=timezone.utc),
            exit_price=None,
            exit_reason="time_exit",
            created_at=datetime(2026, 8, 3, 1, 30, tzinfo=timezone.utc),
            updated_at=datetime(2026, 8, 4, 6, 55, tzinfo=timezone.utc),
        )


def test_final_auction_reads_legacy_zero_flow_as_missing() -> None:
    snapshot = FinalAuctionSnapshot.model_validate(
        {
            **valid_final_auction().model_dump(),
            "volume": 0,
            "amount": 0.0,
        }
    )

    assert snapshot.volume is None
    assert snapshot.amount is None
