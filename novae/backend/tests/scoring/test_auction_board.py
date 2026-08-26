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


def test_real_final_auction_scores_without_sector_change() -> None:
    result = score_auction_candidate(
        replace(score_input(), sector_change_pct=None)
    )

    assert result.final_auction is not None
    assert "final_auction" not in result.missing_reasons
    assert result.coverage_pct < 100
    assert result.auxiliary_missing_reasons["final_auction_relative"]


def test_popularity_never_contributes_more_than_ten_points() -> None:
    original = score_input()
    candidate = original.candidate.model_copy(
        update={
            "popularity_rank": 1,
            "popularity_heat": 9_999_999,
            "popularity_rank_change": 50,
            "popularity_tag": "15天11板",
        }
    )

    result = score_auction_candidate(
        replace(
            original,
            candidate=candidate,
            popularity_rank=1,
            popularity_heat=9_999_999,
            popularity_rank_change=50,
            popularity_tag="15天11板",
        )
    )

    assert result.popularity_fund <= 10
    assert result.inputs["popularity_rank"] == 1


def test_auxiliary_popularity_absence_does_not_make_formal_signal_incomplete() -> None:
    result = score_auction_candidate(
        replace(
            score_input(),
            hot_rank=None,
            hot_rank_change=None,
            recent_main_net_ratio=None,
            institutional_net=None,
        )
    )

    assert result.popularity_fund is None
    assert result.coverage_pct < 100
    assert classify_formal_state(
        result,
        risk_gate=RiskGate.PASSED,
        complete=True,
    ) is not AuctionFormalState.INCOMPLETE


def test_blocked_and_untradeable_precede_final_auction_completeness() -> None:
    incomplete = score_auction_candidate(replace(score_input(), final_auction=None))

    assert classify_formal_state(
        incomplete,
        risk_gate=RiskGate.BLOCKED,
        complete=False,
    ) is AuctionFormalState.BLOCKED
    assert classify_formal_state(
        incomplete,
        risk_gate=RiskGate.PASSED,
        complete=False,
        tradeable=False,
    ) is AuctionFormalState.UNTRADEABLE


@pytest.mark.parametrize(
    ("field", "replacement", "missing_key"),
    [
        ("yesterday_amount", None, "final_auction_amount_ratio"),
        ("yesterday_amount", 0, "final_auction_amount_ratio"),
        ("float_shares", None, "final_auction_volume_ratio"),
        ("float_shares", 0, "final_auction_volume_ratio"),
    ],
)
def test_missing_final_auction_comparison_bases_keep_price_evidence(
    field: str,
    replacement: float | None,
    missing_key: str,
) -> None:
    result = score_auction_candidate(
        replace(score_input(), **{field: replacement})
    )

    assert result.final_auction is not None
    assert result.final_auction > 0
    assert missing_key in result.auxiliary_missing_reasons
    assert not result.critical_missing_reasons
    assert result.coverage_pct < 100
    assert classify_formal_state(
        result,
        risk_gate=RiskGate.PASSED,
        complete=True,
    ) is not AuctionFormalState.INCOMPLETE


def test_missing_auxiliary_sector_does_not_raise_or_trigger() -> None:
    result = score_auction_candidate(
        replace(
            score_input(),
            sector_return_pct=None,
            market_median_pct=None,
            sector_main_net_ratio=None,
            theme_limit_count=None,
            sector_leader_rank=None,
        )
    )

    assert result.sector_strength is None
    assert classify_formal_state(
        result,
        risk_gate=RiskGate.PASSED,
        complete=True,
    ) is not AuctionFormalState.TRIGGERED


def test_sector_and_fund_dimensions_use_available_subcomponents() -> None:
    result = score_auction_candidate(
        replace(
            score_input(),
            sector_main_net_ratio=None,
            hot_rank=None,
            hot_rank_change=None,
            institutional_net=None,
        )
    )

    assert result.sector_strength is not None
    assert result.popularity_fund is not None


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
                "total": 58,
                "market_sentiment": 10,
                "sector_strength": 8,
                "previous_board": 16,
                "final_auction": 17,
                "popularity_fund": 7,
            }
        ),
        risk_gate=RiskGate.PASSED,
        complete=True,
    ) is AuctionFormalState.TRIGGERED
    assert classify_formal_state(
        result.model_copy(
            update={
                "total": 52,
                "market_sentiment": 10,
                "sector_strength": 8,
                "previous_board": 14,
                "final_auction": 14,
                "popularity_fund": 6,
            }
        ),
        risk_gate=RiskGate.PASSED,
        complete=True,
    ) is AuctionFormalState.CONFIRM_OPEN
    assert classify_formal_state(
        result.model_copy(update={"total": 51.99, "final_auction": 14}),
        risk_gate=RiskGate.PASSED,
        complete=True,
    ) is AuctionFormalState.WEAK
