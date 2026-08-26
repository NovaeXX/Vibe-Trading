"""Deterministic scoring for the next-session auction observation pool."""

from dataclasses import dataclass
from datetime import datetime
from math import log10

from novae_api.models.auction import (
    AuctionCandidate,
    AuctionDragonTigerState,
    AuctionObservationBreakdown,
    AuctionObservationTier,
)
from novae_api.scoring.numeric import clamp as _clamp
from novae_api.scoring.numeric import scale as _scale


@dataclass(frozen=True, slots=True)
class AuctionObservationScoreInput:
    """Evidence collected after close for one next-session candidate."""

    candidate: AuctionCandidate
    board_pct: float | None
    market_median_pct: float | None
    board_main_net_ratio: float | None
    theme_limit_count: int | None
    sector_leader_rank: int | None
    recent_main_net_ratio: float | None
    advancement_rate: float | None
    break_rate: float | None
    max_streak: int | None
    limit_up_count: int | None
    limit_down_count: int | None
    dragon_tiger_state: AuctionDragonTigerState
    institutional_net: float | None = None
    dragon_tiger_anomaly: bool | None = None
    reason_strength: float | None = None


DIMENSION_WEIGHTS = {
    "board_acceptance": 30.0,
    "sector_theme": 25.0,
    "popularity_fund": 20.0,
    "market_sentiment": 15.0,
}


def _first_seal_score(value: str) -> float | None:
    try:
        moment = datetime.strptime(value, "%H:%M:%S").time()
    except (TypeError, ValueError):
        return None
    if moment.hour == 9 and moment.minute <= 35:
        return 6
    if moment.hour < 10:
        return 5
    if moment.hour < 11 or (moment.hour == 11 and moment.minute <= 30):
        return 4
    if moment.hour < 14:
        return 2
    return 1


def _reason_strength(value: AuctionObservationScoreInput) -> float:
    if value.reason_strength is not None:
        return _clamp(value.reason_strength, 0, 1)
    length = len((value.candidate.reason or "").strip())
    if length >= 18:
        return 1
    if length >= 8:
        return 0.7
    if length:
        return 0.4
    return 0


def _board_acceptance(
    value: AuctionObservationScoreInput,
) -> tuple[float | None, str | None]:
    candidate = value.candidate
    if (
        candidate.previous_limit_days is None
        or candidate.first_seal is None
        or candidate.seal_fund is None
        or candidate.float_cap in (None, 0)
        or candidate.break_times is None
    ):
        return None, "Previous board inputs are incomplete"
    first_seal_score = _first_seal_score(candidate.first_seal)
    if first_seal_score is None:
        return None, "Previous board inputs are incomplete"
    score = (
        _scale(candidate.previous_limit_days, 0, 5, 8)
        + first_seal_score
        + _scale(candidate.seal_fund / candidate.float_cap, 0, 0.05, 7)
        + (1 - _clamp(candidate.break_times / 4, 0, 1)) * 5
        + _reason_strength(value) * 4
    )
    return round(score, 4), None


def _sector_theme(
    value: AuctionObservationScoreInput,
) -> tuple[float | None, str | None]:
    components: list[tuple[float, float]] = []
    if value.board_pct is not None and value.market_median_pct is not None:
        relative_board = value.board_pct - value.market_median_pct
        components.append((_scale(relative_board, 0, 5, 9), 9))
    if value.board_main_net_ratio is not None:
        components.append((_scale(value.board_main_net_ratio, -2, 5, 7), 7))
    if value.theme_limit_count is not None:
        components.append((_scale(value.theme_limit_count, 0, 5, 6), 6))
    if value.sector_leader_rank is not None:
        components.append(
            ({1: 3, 2: 2, 3: 1}.get(value.sector_leader_rank, 0), 3)
        )
    if not components:
        return None, "Sector and theme inputs are incomplete"
    score = sum(points for points, _ in components) * 25 / sum(
        maximum for _, maximum in components
    )
    return round(score, 4), None


def _popularity_fund(
    value: AuctionObservationScoreInput,
) -> tuple[float | None, str | None]:
    candidate = value.candidate
    components: list[tuple[float, float]] = []
    if candidate.popularity_rank is not None:
        components.append((_scale(101 - candidate.popularity_rank, 1, 100, 8), 8))
    if candidate.popularity_heat is not None:
        components.append((_scale(log10(candidate.popularity_heat + 1), 4, 7, 4), 4))
    if candidate.popularity_tag is not None:
        components.append((3, 3))
    if value.recent_main_net_ratio is not None:
        components.append((_scale(value.recent_main_net_ratio, -2, 5, 7), 7))
    if candidate.turnover is not None:
        components.append((_scale(candidate.turnover, 1, 12, 5), 5))
    if not components:
        return None, "Popularity and fund inputs are incomplete"
    score = sum(points for points, _ in components) * 20 / sum(
        maximum for _, maximum in components
    )
    return round(score, 4), None


def _market_sentiment(
    value: AuctionObservationScoreInput,
) -> tuple[float | None, str | None]:
    required = (
        value.advancement_rate,
        value.break_rate,
        value.max_streak,
        value.limit_up_count,
        value.limit_down_count,
    )
    if any(item is None for item in required):
        return None, "Market sentiment inputs are incomplete"
    breadth = value.limit_up_count / max(
        1,
        value.limit_up_count + value.limit_down_count,
    )
    score = (
        _scale(value.advancement_rate, 10, 50, 5)
        + (1 - _clamp(value.break_rate / 60, 0, 1)) * 4
        + _scale(value.max_streak, 1, 5, 3)
        + breadth * 3
    )
    return round(score, 4), None


def _dragon_tiger_adjustment(
    value: AuctionObservationScoreInput,
) -> tuple[float, str | None]:
    if value.dragon_tiger_state is AuctionDragonTigerState.UNVERIFIED:
        return 0, "Dragon tiger source is unverified"
    if value.dragon_tiger_state is AuctionDragonTigerState.VERIFIED_NOT_LISTED:
        return 0, None
    if value.institutional_net is None:
        return 0, "Dragon tiger listing lacks institutional net flow"

    adjustment = _scale(abs(value.institutional_net), 0, 20_000_000, 8)
    if value.institutional_net < 0:
        adjustment = -adjustment
    if value.dragon_tiger_anomaly:
        adjustment -= 2
    return round(_clamp(adjustment, -10, 10), 4), None


def score_auction_observation(
    value: AuctionObservationScoreInput,
) -> AuctionObservationBreakdown:
    """Score one closed-market candidate without final-auction data.

    Args:
        value: Candidate and closed-market evidence used by the observation model.

    Returns:
        The normalized dimension scores, coverage, and missing evidence reasons.
    """
    dimensions = {
        "board_acceptance": _board_acceptance(value),
        "sector_theme": _sector_theme(value),
        "popularity_fund": _popularity_fund(value),
        "market_sentiment": _market_sentiment(value),
    }
    scores = {name: result[0] for name, result in dimensions.items()}
    missing_reasons = {
        name: reason for name, (_, reason) in dimensions.items() if reason is not None
    }
    available_weight = sum(
        DIMENSION_WEIGHTS[name] for name, score in scores.items() if score is not None
    )
    base_score = sum(score or 0 for score in scores.values())
    normalized_base = base_score / available_weight * 90 if available_weight else 0
    adjustment, dragon_tiger_missing = _dragon_tiger_adjustment(value)
    if dragon_tiger_missing is not None:
        missing_reasons["dragon_tiger"] = dragon_tiger_missing

    coverage = available_weight
    if dragon_tiger_missing is None:
        coverage += 10
    return AuctionObservationBreakdown(
        **scores,
        dragon_tiger_adjustment=adjustment,
        total=round(_clamp(normalized_base + adjustment, 0, 100), 4),
        coverage_pct=round(coverage, 4),
        missing_reasons=missing_reasons,
    )


def classify_observation_tier(
    score: float,
    *,
    core_eligible: bool,
) -> AuctionObservationTier | None:
    """Classify a score while preserving the risk and evidence core gate.

    Args:
        score: Normalized observation score from zero to one hundred.
        core_eligible: Whether risk and evidence gates permit the core tier.

    Returns:
        The core or reserve tier, or ``None`` when the score is below the pool.
    """
    if score >= 72 and core_eligible:
        return AuctionObservationTier.CORE
    if score >= 54:
        return AuctionObservationTier.RESERVE
    return None
