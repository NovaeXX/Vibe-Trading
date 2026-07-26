from __future__ import annotations

from dataclasses import dataclass

from novae_api.models.market import KlineBar
from novae_api.models.radar import FibonacciState, TechnicalSnapshot, TrendState


@dataclass(frozen=True, slots=True)
class FibonacciAssessment:
    swing_low: float
    swing_high: float
    level_23_6: float
    level_38_2: float
    level_50: float
    level_61_8: float
    level_78_6: float
    score: float
    state: FibonacciState


def _price(value: float) -> float:
    return round(value, 4)


def analyze_fibonacci(
    bars: list[KlineBar],
    *,
    trend_state: TrendState | None,
    lookback: int = 60,
) -> FibonacciAssessment | None:
    """Score the latest completed close against stable prior daily swing anchors."""
    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    if trend_state is None or len(ordered) < 20:
        return None

    current = ordered[-1]
    anchors = ordered[max(0, len(ordered) - lookback - 1) : -1]
    if len(anchors) < 19:
        return None

    if trend_state is TrendState.BULL:
        high_index = max(range(len(anchors)), key=lambda index: anchors[index].high)
        swing_high = anchors[high_index].high
        swing_low = min(bar.low for bar in anchors[: high_index + 1])
    elif trend_state is TrendState.BEAR:
        low_index = min(range(len(anchors)), key=lambda index: anchors[index].low)
        swing_low = anchors[low_index].low
        swing_high = max(bar.high for bar in anchors[: low_index + 1])
    else:
        swing_low = min(bar.low for bar in anchors)
        swing_high = max(bar.high for bar in anchors)
    span = swing_high - swing_low
    if span <= 0:
        return None

    retracement = (swing_high - current.close) / span
    rebound = (current.close - swing_low) / span

    if trend_state is TrendState.BEAR:
        state = FibonacciState.BEAR_REBOUND
        if rebound < 0.236:
            score = 12.0
        elif rebound < 0.382:
            score = 20.0
        elif rebound < 0.618:
            score = 28.0
        else:
            score = 35.0
    elif trend_state is TrendState.RANGE:
        if retracement <= 0.236:
            state, score = FibonacciState.SHALLOW_PULLBACK, 48.0
        elif retracement <= 0.382:
            state, score = FibonacciState.SHALLOW_PULLBACK, 68.0
        elif retracement <= 0.618:
            state, score = FibonacciState.GOLDEN_PULLBACK, 78.0
        elif retracement <= 0.786:
            state, score = FibonacciState.DEEP_PULLBACK, 55.0
        else:
            state, score = FibonacciState.INVALIDATED, 25.0
    elif current.close >= swing_high:
        state, score = FibonacciState.BREAKOUT, 82.0
    elif retracement <= 0.236:
        state, score = FibonacciState.SHALLOW_PULLBACK, 76.0
    elif retracement <= 0.382:
        state, score = FibonacciState.SHALLOW_PULLBACK, 88.0
    elif retracement <= 0.618:
        state, score = FibonacciState.GOLDEN_PULLBACK, 100.0
    elif retracement <= 0.786:
        state, score = FibonacciState.DEEP_PULLBACK, 50.0
    else:
        state, score = FibonacciState.INVALIDATED, 15.0

    return FibonacciAssessment(
        swing_low=_price(swing_low),
        swing_high=_price(swing_high),
        level_23_6=_price(swing_high - span * 0.236),
        level_38_2=_price(swing_high - span * 0.382),
        level_50=_price(swing_high - span * 0.5),
        level_61_8=_price(swing_high - span * 0.618),
        level_78_6=_price(swing_high - span * 0.786),
        score=score,
        state=state,
    )


def blend_trend_confirmation(technical: TechnicalSnapshot) -> float:
    if technical.fibonacci_score is None:
        return technical.trend_score
    return round(
        technical.trend_score * 0.70 + technical.fibonacci_score * 0.30,
        2,
    )
