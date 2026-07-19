from __future__ import annotations

from dataclasses import dataclass, field

from novae_api.models.radar import MarketHeatSnapshot, MarketHeatState
from novae_api.scoring.radar import clamp


MARKET_HEAT_WEIGHTS: dict[str, int] = {
    "breadth": 35,
    "median_return": 25,
    "limit_strength": 20,
    "turnover_relative": 20,
}


@dataclass(frozen=True, slots=True)
class MarketHeatInputs:
    up_count: int | None
    down_count: int | None
    median_pct: float | None
    limit_up_count: int | None
    limit_down_count: int | None
    broken_limit_count: int | None
    turnover_amount: float | None
    average_turnover_20d: float | None
    quote_coverage_pct: float


@dataclass(frozen=True, slots=True)
class MarketHeatScore:
    score: float | None
    state: MarketHeatState
    components: dict[str, float | None] = field(default_factory=dict)
    contributions: dict[str, float] = field(default_factory=dict)
    coverage_pct: float = 0
    degraded: bool = False
    reason: str | None = None

    def to_snapshot(self) -> MarketHeatSnapshot:
        return MarketHeatSnapshot(
            score=self.score,
            state=self.state,
            components=self.components,
            coverage_pct=self.coverage_pct,
            degraded=self.degraded,
            reason=self.reason,
        )


def _breadth_score(up_count: int | None, down_count: int | None) -> float | None:
    if up_count is None or down_count is None or up_count + down_count <= 0:
        return None
    return clamp(up_count / (up_count + down_count) * 100)


def _median_return_score(median_pct: float | None) -> float | None:
    if median_pct is None:
        return None
    return clamp(50 + median_pct * 18)


def _limit_strength_score(
    limit_up_count: int | None,
    limit_down_count: int | None,
    broken_limit_count: int | None,
) -> float | None:
    if limit_up_count is None or limit_down_count is None:
        return None
    directional = (limit_up_count - limit_down_count) / max(
        limit_up_count + limit_down_count,
        1,
    )
    score = 50 + directional * 35
    if broken_limit_count is not None:
        attempts = limit_up_count + broken_limit_count
        seal_rate = limit_up_count / attempts if attempts else 0
        score += (seal_rate - 0.5) * 30
    return clamp(score)


def _turnover_relative_score(
    turnover_amount: float | None,
    average_turnover_20d: float | None,
) -> float | None:
    if (
        turnover_amount is None
        or average_turnover_20d is None
        or average_turnover_20d <= 0
    ):
        return None
    ratio = turnover_amount / average_turnover_20d
    return clamp(50 + (ratio - 1) * 60)


def _state_for_score(score: float) -> MarketHeatState:
    if score < 20:
        return MarketHeatState.PANIC
    if score < 40:
        return MarketHeatState.WEAK
    if score < 60:
        return MarketHeatState.NEUTRAL
    if score < 80:
        return MarketHeatState.ACTIVE
    return MarketHeatState.HOT


def score_market_heat(inputs: MarketHeatInputs) -> MarketHeatScore:
    components = {
        "breadth": _breadth_score(inputs.up_count, inputs.down_count),
        "median_return": _median_return_score(inputs.median_pct),
        "limit_strength": _limit_strength_score(
            inputs.limit_up_count,
            inputs.limit_down_count,
            inputs.broken_limit_count,
        ),
        "turnover_relative": _turnover_relative_score(
            inputs.turnover_amount,
            inputs.average_turnover_20d,
        ),
    }
    contributions = {
        name: round((value or 0) * MARKET_HEAT_WEIGHTS[name] / 100, 4)
        for name, value in components.items()
    }
    available_weight = sum(
        MARKET_HEAT_WEIGHTS[name]
        for name, value in components.items()
        if value is not None
    )

    if inputs.quote_coverage_pct < 70:
        return MarketHeatScore(
            score=None,
            state=MarketHeatState.UNAVAILABLE,
            components=components,
            contributions=contributions,
            coverage_pct=float(available_weight),
            degraded=True,
            reason="全市场有效报价覆盖不足 70%",
        )
    if available_weight < 70:
        return MarketHeatScore(
            score=None,
            state=MarketHeatState.UNAVAILABLE,
            components=components,
            contributions=contributions,
            coverage_pct=float(available_weight),
            degraded=True,
            reason="市场热度有效维度覆盖不足 70%",
        )

    score = round(sum(contributions.values()) / available_weight * 100, 2)
    return MarketHeatScore(
        score=score,
        state=_state_for_score(score),
        components=components,
        contributions=contributions,
        coverage_pct=float(available_weight),
    )
