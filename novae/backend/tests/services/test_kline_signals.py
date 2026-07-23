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


def test_does_not_warn_while_an_extended_bull_trend_is_still_accelerating() -> None:
    previous = point(close=108, ma5=104, ma10=102, ma20=100, rsi14=72, atr14=5)
    current = point(close=110, ma5=106, ma10=103, ma20=101, rsi14=75, atr14=5)

    assert classify_kline_signal(previous, current) is None


def test_warns_after_an_extended_bull_trend_loses_price_and_momentum() -> None:
    previous = point(close=110, ma5=106, ma10=103, ma20=100, rsi14=75, atr14=5)
    current = point(close=104, ma5=105, ma10=103.5, ma20=101, rsi14=68, atr14=5)

    assert classify_kline_signal(previous, current) is KlineSignalKind.PULLBACK_WARNING


def test_does_not_warn_when_extension_first_appears_on_current_bar() -> None:
    previous = point(close=104, ma5=103, ma10=102, ma20=100, rsi14=66, atr14=5)
    current = point(close=103, ma5=104, ma10=102.5, ma20=95, rsi14=62, atr14=5)

    assert classify_kline_signal(previous, current) is None


def test_trend_weakening_has_priority_over_other_conditions() -> None:
    previous = point(close=101, ma5=102, ma10=101, ma20=100, rsi14=55)
    current = point(close=95, ma5=99, ma10=100, ma20=100, rsi14=44)

    assert classify_kline_signal(previous, current) is KlineSignalKind.TREND_WEAKENING

def test_does_not_repeat_trend_weakening_for_an_already_weak_trend() -> None:
    previous = point(close=96, ma5=98, ma10=99, ma20=100, rsi14=42)
    current = point(close=95, ma5=97, ma10=98.5, ma20=100, rsi14=40)

    assert classify_kline_signal(previous, current) is None


def test_does_not_reconfirm_bull_when_rsi_only_cools_from_overheated() -> None:
    previous = point(close=108, ma5=105, ma10=103, ma20=100, rsi14=72, atr14=5)
    current = point(close=107, ma5=105.5, ma10=103.5, ma20=101, rsi14=68, atr14=5)

    assert classify_kline_signal(previous, current) is None


def test_does_not_stabilize_without_a_real_reclaim_or_average_cross() -> None:
    previous = point(close=101, ma5=98, ma10=99, ma20=100, rsi14=42)
    current = point(close=101.5, ma5=98.5, ma10=99, ma20=100, rsi14=46)

    assert classify_kline_signal(previous, current) is None