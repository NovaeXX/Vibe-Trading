from datetime import datetime, timedelta, timezone

import pytest

from novae_api.models.market import KlineBar
from novae_api.models.radar import FibonacciState, TechnicalSnapshot, TrendState
from novae_api.scoring.fibonacci import (
    analyze_fibonacci,
    blend_trend_confirmation,
)


def bars_with_last_close(close: float) -> list[KlineBar]:
    start = datetime(2026, 1, 2, 7, 0, tzinfo=timezone.utc)
    bars: list[KlineBar] = []
    for index in range(60):
        anchor = 100 + index
        bars.append(
            KlineBar(
                timestamp=start + timedelta(days=index),
                open=anchor,
                high=anchor + 1,
                low=anchor - 1,
                close=anchor,
                volume=1_000_000,
            )
        )
    bars.append(
        KlineBar(
            timestamp=start + timedelta(days=60),
            open=close,
            high=close + 0.5,
            low=close - 0.5,
            close=close,
            volume=1_000_000,
        )
    )
    return bars


def technical(*, fibonacci_score: float | None) -> TechnicalSnapshot:
    return TechnicalSnapshot(
        ma5=130,
        ma10=129,
        ma20=128,
        ma60=120,
        atr14=3,
        atr_percent=2.3,
        rsi14=50,
        trend_state=TrendState.BULL,
        support=99,
        resistance=160,
        trend_score=80,
        fibonacci_score=fibonacci_score,
    )


def test_bullish_golden_retracement_scores_above_deep_invalidation() -> None:
    golden = analyze_fibonacci(
        bars_with_last_close(130),
        trend_state=TrendState.BULL,
    )
    invalidated = analyze_fibonacci(
        bars_with_last_close(105),
        trend_state=TrendState.BULL,
    )

    assert golden is not None
    assert golden.state is FibonacciState.GOLDEN_PULLBACK
    assert golden.score == 100
    assert golden.level_23_6 == pytest.approx(145.60, abs=0.01)
    assert golden.level_38_2 == pytest.approx(136.70, abs=0.01)
    assert golden.level_50 == pytest.approx(129.50, abs=0.01)
    assert golden.level_61_8 == pytest.approx(122.30, abs=0.01)
    assert golden.level_78_6 == pytest.approx(112.05, abs=0.01)
    assert invalidated is not None
    assert invalidated.state is FibonacciState.INVALIDATED
    assert invalidated.score == 15


def test_bearish_rebound_never_becomes_a_high_conviction_signal() -> None:
    result = analyze_fibonacci(
        bars_with_last_close(145),
        trend_state=TrendState.BEAR,
    )

    assert result is not None
    assert result.state is FibonacciState.BEAR_REBOUND
    assert result.score <= 35


def test_bullish_swing_anchor_does_not_use_a_later_low() -> None:
    bars = bars_with_last_close(130)
    bars[30] = bars[30].model_copy(update={"high": 200})
    bars[45] = bars[45].model_copy(update={"low": 50})

    result = analyze_fibonacci(bars, trend_state=TrendState.BULL)

    assert result is not None
    assert result.swing_low == 99
    assert result.swing_high == 200
    assert result.state is FibonacciState.DEEP_PULLBACK


def test_long_term_trend_confirmation_keeps_fundamental_strategy_stable() -> None:
    assert blend_trend_confirmation(technical(fibonacci_score=100)) == 86
    assert blend_trend_confirmation(technical(fibonacci_score=20)) == 62
    assert blend_trend_confirmation(technical(fibonacci_score=None)) == 80
