from datetime import date, datetime, timedelta, timezone

import pytest

from novae_api.models.market import KlineBar
from novae_api.models.radar import RsiState, TrendState
from novae_api.services.technical_indicators import TechnicalIndicatorService


def make_bars(count: int = 260) -> list[KlineBar]:
    start = datetime(2025, 9, 1, 7, 0, tzinfo=timezone.utc)
    bars: list[KlineBar] = []
    for index in range(count):
        trend = 30 + index * 0.08
        wave = (index % 7 - 3) * 0.06
        close = trend + wave
        bars.append(
            KlineBar(
                timestamp=start + timedelta(days=index),
                open=close - 0.04,
                high=close + 0.45,
                low=close - 0.42,
                close=close,
                volume=1_000_000 + (index % 9) * 80_000,
                amount=100_000_000 + index * 500_000,
            )
        )
    return bars


def test_indicator_service_uses_completed_daily_bars_and_standard_indicators() -> None:
    bars = make_bars(261)
    completed_through = bars[-2].timestamp.date()
    service = TechnicalIndicatorService()

    snapshot = service.calculate(
        "600519.SH",
        bars,
        completed_through=completed_through,
    )

    completed = bars[:-1]
    assert snapshot.as_of == completed[-1].timestamp
    assert snapshot.ma20 == pytest.approx(
        sum(bar.close for bar in completed[-20:]) / 20,
        rel=1e-6,
    )
    assert snapshot.ma60 == pytest.approx(
        sum(bar.close for bar in completed[-60:]) / 60,
        rel=1e-6,
    )
    assert snapshot.ma200 == pytest.approx(
        sum(bar.close for bar in completed[-200:]) / 200,
        rel=1e-6,
    )
    assert 0 <= snapshot.rsi14 <= 100
    assert snapshot.atr14 > 0
    assert snapshot.atr_percent == pytest.approx(
        snapshot.atr14 / completed[-1].close * 100,
        rel=1e-4,
    )
    assert snapshot.atr_lower == pytest.approx(
        snapshot.ma20 - snapshot.atr14 * 1.5,
        rel=1e-4,
    )
    assert snapshot.atr_upper == pytest.approx(
        snapshot.ma20 + snapshot.atr14 * 1.5,
        rel=1e-4,
    )
    assert snapshot.trend_state is TrendState.BULL
    assert snapshot.rsi_state in {
        RsiState.PULLBACK,
        RsiState.STRONG,
        RsiState.OVERHEATED,
    }
    assert snapshot.fibonacci_score is not None
    assert snapshot.fibonacci_state is not None
    assert snapshot.fibonacci_23_6 is not None
    assert snapshot.fibonacci_61_8 is not None
    assert snapshot.fibonacci_38_2 is not None
    assert snapshot.fibonacci_50 is not None
    assert snapshot.fibonacci_78_6 is not None


def test_indicator_service_requires_60_completed_bars() -> None:
    bars = make_bars(59)

    with pytest.raises(ValueError, match="60 completed daily bars"):
        TechnicalIndicatorService().calculate(
            "600519.SH",
            bars,
            completed_through=bars[-1].timestamp.date(),
        )


def test_indicator_service_keeps_ma200_optional_for_shorter_histories() -> None:
    bars = make_bars(120)

    snapshot = TechnicalIndicatorService().calculate(
        "600519.SH",
        bars,
        completed_through=bars[-1].timestamp.date(),
    )

    assert snapshot.ma60 is not None
    assert snapshot.ma200 is None


def test_indicator_service_reuses_same_snapshot_for_identical_daily_input() -> None:
    bars = make_bars(100)
    completed_through = bars[-1].timestamp.date()
    service = TechnicalIndicatorService()

    first = service.calculate(
        "600519.SH",
        bars,
        completed_through=completed_through,
    )
    second = service.calculate(
        "600519.SH",
        list(bars),
        completed_through=completed_through,
    )

    assert second is first
    assert service.cache_size == 1


def test_indicator_cache_invalidates_when_completed_bar_changes() -> None:
    bars = make_bars(100)
    completed_through = bars[-1].timestamp.date()
    service = TechnicalIndicatorService()
    first = service.calculate(
        "600519.SH",
        bars,
        completed_through=completed_through,
    )
    changed = list(bars)
    changed[-1] = changed[-1].model_copy(
        update={
            "close": changed[-1].close + 0.2,
            "high": changed[-1].high + 0.2,
        },
    )

    second = service.calculate(
        "600519.SH",
        changed,
        completed_through=completed_through,
    )

    assert second is not first
    assert second.as_of == first.as_of
    assert service.cache_size == 1


def test_indicator_snapshot_reports_recent_bull_confirmation_age() -> None:
    bars = make_bars(80)
    sequence = (33.91, 34.19, 34.29, 34.68, 34.57, 34.99, 35.35, 35.22, 35.21, 35.14, 35.64, 35.88)
    for offset, close in enumerate(sequence):
        index = len(bars) - len(sequence) + offset
        bars[index] = bars[index].model_copy(
            update={
                "open": close - 0.1,
                "high": close + 0.3,
                "low": close - 0.3,
                "close": close,
            }
        )

    snapshot = TechnicalIndicatorService().calculate(
        "600519.SH",
        bars,
        completed_through=bars[-1].timestamp.date(),
    )

    assert snapshot.bull_confirmation_sessions_ago in {0, 1, 2, 3}
