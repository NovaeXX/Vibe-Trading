from dataclasses import replace

import pytest

from novae_api.models.auction import (
    AuctionCandidate,
    AuctionDragonTigerState,
    AuctionObservationTier,
)
from novae_api.scoring.auction_observation import (
    AuctionObservationScoreInput,
    classify_observation_tier,
    score_auction_observation,
)


def full_input(**changes) -> AuctionObservationScoreInput:
    value = AuctionObservationScoreInput(
        candidate=AuctionCandidate(
            code="600000",
            exchange="SH",
            name="Example",
            priority=0,
            sources=["limit_up"],
            previous_limit_days=3,
            first_seal="09:32:00",
            seal_fund=50_000_000,
            break_times=0,
            float_cap=1_000_000_000,
            turnover=8,
            reason="A sufficiently detailed catalyst reason",
            hot_rank=5,
        ),
        board_pct=4,
        market_median_pct=1,
        board_main_net_ratio=4,
        theme_limit_count=4,
        sector_leader_rank=1,
        recent_main_net_ratio=4,
        advancement_rate=35,
        break_rate=10,
        max_streak=5,
        limit_up_count=80,
        limit_down_count=4,
        dragon_tiger_state=AuctionDragonTigerState.VERIFIED_LISTED,
        institutional_net=8_000_000,
        dragon_tiger_anomaly=False,
    )
    return replace(value, **changes)


def test_complete_observation_uses_declared_weights_and_lhb_adjustment() -> None:
    result = score_auction_observation(full_input())

    assert result.board_acceptance <= 30
    assert result.sector_theme <= 25
    assert result.popularity_fund <= 20
    assert result.market_sentiment <= 15
    assert 0 < result.dragon_tiger_adjustment <= 10
    assert result.coverage_pct == 100
    assert result.total == pytest.approx(
        result.board_acceptance
        + result.sector_theme
        + result.popularity_fund
        + result.market_sentiment
        + result.dragon_tiger_adjustment
    )


def test_unavailable_lhb_is_unverified_not_neutral() -> None:
    result = score_auction_observation(
        full_input(
            dragon_tiger_state=AuctionDragonTigerState.UNVERIFIED,
            institutional_net=None,
        )
    )

    assert result.dragon_tiger_adjustment == 0
    assert result.coverage_pct < 100
    assert result.missing_reasons["dragon_tiger"] == "Dragon tiger source is unverified"


def test_verified_not_listed_lhb_is_neutral_and_covered() -> None:
    result = score_auction_observation(
        full_input(
            dragon_tiger_state=AuctionDragonTigerState.VERIFIED_NOT_LISTED,
            institutional_net=None,
        )
    )

    assert result.dragon_tiger_adjustment == 0
    assert result.coverage_pct == 100
    assert "dragon_tiger" not in result.missing_reasons


def test_anomalous_net_selling_is_a_penalty() -> None:
    result = score_auction_observation(
        full_input(institutional_net=-15_000_000, dragon_tiger_anomaly=True)
    )

    assert result.dragon_tiger_adjustment < 0


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (72, AuctionObservationTier.CORE),
        (71.99, AuctionObservationTier.RESERVE),
        (58, AuctionObservationTier.RESERVE),
        (54, AuctionObservationTier.RESERVE),
        (53.99, None),
    ],
)
def test_tier_cutoffs_are_exact(
    score: float,
    expected: AuctionObservationTier | None,
) -> None:
    assert classify_observation_tier(score, core_eligible=True) == expected


def test_ineligible_high_score_is_limited_to_reserve() -> None:
    assert (
        classify_observation_tier(90, core_eligible=False)
        is AuctionObservationTier.RESERVE
    )


def test_missing_base_dimension_normalizes_available_score_and_coverage() -> None:
    result = score_auction_observation(
        full_input(
            board_pct=None,
            market_median_pct=None,
            board_main_net_ratio=None,
            theme_limit_count=None,
            sector_leader_rank=None,
        )
    )

    assert result.sector_theme is None
    assert result.total > 0
    assert result.coverage_pct < 100
    assert result.missing_reasons["sector_theme"] == "Sector and theme inputs are incomplete"


def test_sector_and_fund_dimensions_use_available_subcomponents() -> None:
    result = score_auction_observation(
        full_input(
            board_main_net_ratio=None,
            recent_main_net_ratio=None,
        )
    )

    assert result.sector_theme is not None
    assert result.popularity_fund is not None


def test_malformed_first_seal_is_missing_board_evidence() -> None:
    candidate = full_input().candidate.model_copy(update={"first_seal": "not-a-time"})

    result = score_auction_observation(full_input(candidate=candidate))

    assert result.board_acceptance is None
    assert result.missing_reasons["board_acceptance"] == "Previous board inputs are incomplete"


def test_valid_late_first_seal_remains_a_low_board_score() -> None:
    early = score_auction_observation(full_input())
    candidate = full_input().candidate.model_copy(update={"first_seal": "14:30:00"})
    late = score_auction_observation(full_input(candidate=candidate))

    assert late.board_acceptance is not None
    assert late.board_acceptance < early.board_acceptance
