from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

import pandas as pd
from stockstats import StockDataFrame

from novae_api.models.market import (
    KlineBar,
    KlineSignal,
    KlineSignalKind,
    KlineSignalPosition,
)


@dataclass(frozen=True, slots=True)
class IndicatorPoint:
    timestamp: datetime
    close: float
    ma5: float
    ma10: float
    ma20: float
    rsi14: float
    atr14: float


def classify_kline_signal(
    previous: IndicatorPoint,
    current: IndicatorPoint,
) -> KlineSignalKind | None:
    weakening = (
        current.close < current.ma20
        and (current.ma5 <= current.ma10 or current.rsi14 < 45)
    )
    if weakening:
        return KlineSignalKind.TREND_WEAKENING

    extended = current.close > current.ma20 + current.atr14 * 1.5
    if current.rsi14 >= 70 or extended:
        return KlineSignalKind.PULLBACK_WARNING

    current_bull = (
        current.ma5 > current.ma10 > current.ma20
        and current.close >= current.ma5
        and 50 <= current.rsi14 <= 70
    )
    previous_bull = (
        previous.ma5 > previous.ma10 > previous.ma20
        and previous.close >= previous.ma5
        and 50 <= previous.rsi14 <= 70
    )
    if current_bull and not previous_bull:
        return KlineSignalKind.BULL_CONFIRMED

    previous_weak = (
        previous.close < previous.ma20 or previous.ma5 <= previous.ma10
    )
    stabilizing = (
        previous_weak
        and current.close >= current.ma20
        and current.ma5 > previous.ma5
        and current.rsi14 >= 40
        and current.rsi14 > previous.rsi14
    )
    if stabilizing:
        return KlineSignalKind.TREND_STABILIZING
    return None


def detect_kline_signals(
    bars: list[KlineBar],
    *,
    cooldown_sessions: int = 10,
    limit: int = 12,
) -> list[KlineSignal]:
    if cooldown_sessions < 1:
        raise ValueError("cooldown_sessions must be positive")
    if limit < 1:
        raise ValueError("limit must be positive")
    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    if len(ordered) < 20:
        return []

    frame = pd.DataFrame(
        {
            "open": [bar.open for bar in ordered],
            "high": [bar.high for bar in ordered],
            "low": [bar.low for bar in ordered],
            "close": [bar.close for bar in ordered],
            "volume": [bar.volume for bar in ordered],
        }
    )
    stock = StockDataFrame.retype(frame.copy())
    values = {
        "ma5": stock["close_5_sma"].tolist(),
        "ma10": stock["close_10_sma"].tolist(),
        "ma20": stock["close_20_sma"].tolist(),
        "rsi14": stock["rsi_14"].tolist(),
        "atr14": stock["atr_14"].tolist(),
    }

    points: list[IndicatorPoint | None] = []
    for index, bar in enumerate(ordered):
        row = [values[key][index] for key in ("ma5", "ma10", "ma20", "rsi14", "atr14")]
        if not all(math.isfinite(float(value)) for value in row):
            points.append(None)
            continue
        points.append(
            IndicatorPoint(
                timestamp=bar.timestamp,
                close=bar.close,
                ma5=float(row[0]),
                ma10=float(row[1]),
                ma20=float(row[2]),
                rsi14=float(row[3]),
                atr14=float(row[4]),
            )
        )

    signals: list[KlineSignal] = []
    last_index: dict[KlineSignalKind, int] = {}
    for index in range(1, len(points)):
        previous = points[index - 1]
        current = points[index]
        if previous is None or current is None:
            continue
        kind = classify_kline_signal(previous, current)
        if kind is None:
            continue
        prior = last_index.get(kind)
        if prior is not None and index - prior < cooldown_sessions:
            continue
        last_index[kind] = index
        signals.append(
            KlineSignal(
                timestamp=current.timestamp,
                kind=kind,
                price=current.close,
                position=(
                    KlineSignalPosition.ABOVE
                    if kind in {
                        KlineSignalKind.PULLBACK_WARNING,
                        KlineSignalKind.TREND_WEAKENING,
                    }
                    else KlineSignalPosition.BELOW
                ),
            )
        )
    return signals[-limit:]