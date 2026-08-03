from datetime import date, datetime, timezone
from dataclasses import replace

import pytest

from novae_api.models.auction import (
    AuctionCandidate,
    AuctionFormalState,
    FinalAuctionSnapshot,
)
from novae_api.models.common import RiskGate
from novae_api.scoring.auction_board import (
    AuctionScoreInput,
    classify_formal_state,
    score_auction_candidate,
)


def score_input(*, auction_change_pct: float = 4.2) -> AuctionScoreInput:
    previous_close = 10.0
    return AuctionScoreInput(
        candidate=AuctionCandidate(
            code="600000",
            exchange="SH",
            name="浦发银行",
            priority=0,
            sources=["previous_limit_up"],
            industry="银行",
            previous_limit_days=3,
            first_seal="09:35:00",
            seal_fund=50_000_000,
            break_times=0,
            amount=1_000_000_000,
            float_cap=2_000_000_000,
            turnover=5,
        ),
        final_auction=FinalAuctionSnapshot(
            trade_date=date(2026, 8, 3),
            source_timestamp=datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc),
            price=previous_close * (1 + auction_change_pct / 100),
            previous_close=previous_close,
            limit_up=11,
            volume=8_000_000,
            amount=80_000_000,
            source="tencent",
        ),
        advancement_rate=55,
        break_rate=10,
        max_streak=5,
        limit_up_count=80,
        limit_down_count=4,
        sector_return_pct=4,
        market_median_pct=0.5,
        sector_main_net_ratio=5,
        theme_limit_count=6,
        sector_leader_rank=1,
        reason_strength=1,
        yesterday_amount=1_000_000_000,
        float_shares=400_000_000,
        sector_change_pct=3,
        hot_rank=5,
        hot_rank_change=10,
        recent_main_net_ratio=4,
        institutional_net=5_000_000,
    )


def test_full_strength_score_respects_twenty_twenty_twentyfive_weights() -> None:
    result = score_auction_candidate(score_input())

    assert result.market_sentiment <= 20
    assert result.sector_strength <= 20
    assert result.previous_board <= 25
    assert result.final_auction <= 25
    assert result.popularity_fund <= 10
    assert result.total == pytest.approx(
        result.market_sentiment
        + result.sector_strength
        + result.previous_board
        + result.final_auction
        + result.popularity_fund
    )


def test_extreme_high_open_scores_below_reasonable_high_open() -> None:
    reasonable = score_auction_candidate(score_input(auction_change_pct=4.2))
    extreme = score_auction_candidate(score_input(auction_change_pct=9.5))

    assert extreme.final_auction < reasonable.final_auction


def test_missing_final_snapshot_marks_dimension_missing() -> None:
    missing = score_input()
    missing = replace(missing, final_auction=None)

    result = score_auction_candidate(missing)

    assert result.final_auction is None
    assert result.missing_reasons["final_auction"] == "缺少最终竞价快照"
    assert classify_formal_state(
        result,
        risk_gate=RiskGate.PASSED,
        complete=False,
    ) is AuctionFormalState.INCOMPLETE


def test_risk_gate_precedes_high_score() -> None:
    result = score_auction_candidate(score_input())

    assert classify_formal_state(
        result,
        risk_gate=RiskGate.BLOCKED,
        complete=True,
    ) is AuctionFormalState.BLOCKED


def test_formal_thresholds_are_deterministic() -> None:
    result = score_auction_candidate(score_input())

    assert classify_formal_state(
        result,
        risk_gate=RiskGate.PASSED,
        complete=True,
    ) is AuctionFormalState.TRIGGERED
    assert classify_formal_state(
        result.model_copy(
            update={
                "total": 67,
                "market_sentiment": 12,
                "sector_strength": 12,
                "previous_board": 16,
                "final_auction": 18,
                "popularity_fund": 9,
            }
        ),
        risk_gate=RiskGate.PASSED,
        complete=True,
    ) is AuctionFormalState.CONFIRM_OPEN
