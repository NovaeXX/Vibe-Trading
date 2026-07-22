from datetime import datetime, timezone

from novae_api.models.market import KlineSignalKind
from novae_api.services.kline_signals import IndicatorPoint, classify_kline_signal


NOW = datetime(2026, 7, 20, tzinfo=timezone.utc)


def point(**overrides) -> IndicatorPoint:
    values = {
        "timestamp": NOW,
        "close": 100.0,
        "ma5": 100.0,
        "ma10": 100.0,
        "ma20": 100.0,
        "rsi14": 50.0,
        "atr14": 2.0,
    }
    values.update(overrides)
    return IndicatorPoint(**values)


def test_classifies_trend_stabilizing_after_reclaiming_ma20() -> None:
    previous = point(close=98, ma5=98.5, ma10=99, ma20=100, rsi14=35)
    current = point(close=101, ma5=100.5, ma10=100.4, ma20=100, rsi14=45)

    assert classify_kline_signal(previous, current) is KlineSignalKind.TREND_STABILIZING


def test_classifies_new_bull_confirmation() -> None:
    previous = point(close=100, ma5=99, ma10=100, ma20=101, rsi14=48)
    current = point(close=104, ma5=103, ma10=102, ma20=101, rsi14=58)

    assert classify_kline_signal(previous, current) is KlineSignalKind.BULL_CONFIRMED


def test_classifies_pullback_warning_from_atr_extension() -> None:
    previous = point(close=104, ma5=103, ma10=102, ma20=100, rsi14=62, atr14=5)
    current = point(close=110, ma5=105, ma10=103, ma20=100, rsi14=65, atr14=5)

    assert classify_kline_signal(previous, current) is KlineSignalKind.PULLBACK_WARNING


def test_trend_weakening_has_priority_over_other_conditions() -> None:
    previous = point(close=101, ma5=102, ma10=101, ma20=100, rsi14=55)
    current = point(close=95, ma5=99, ma10=100, ma20=100, rsi14=44)

    assert classify_kline_signal(previous, current) is KlineSignalKind.TREND_WEAKENING