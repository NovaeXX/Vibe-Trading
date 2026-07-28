from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from hashlib import blake2b

import pandas as pd
from stockstats import StockDataFrame

from novae_api.models.market import KlineBar, KlineSignalKind
from novae_api.models.radar import (
    RsiState,
    TechnicalSnapshot,
    TrendState,
)
from novae_api.scoring.fibonacci import analyze_fibonacci
from novae_api.services.kline_signals import IndicatorPoint, classify_kline_signal


@dataclass(frozen=True)
class _IndicatorCacheEntry:
    fingerprint: str
    snapshot: TechnicalSnapshot


class TechnicalIndicatorService:
    """Build reusable daily technical indicators from completed trading bars."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, date], _IndicatorCacheEntry] = {}

    @property
    def cache_size(self) -> int:
        return len(self._cache)

    def calculate(
        self,
        symbol: str,
        bars: list[KlineBar],
        *,
        completed_through: date,
    ) -> TechnicalSnapshot:
        completed = sorted(
            (
                bar
                for bar in bars
                if bar.timestamp.date() <= completed_through
            ),
            key=lambda bar: bar.timestamp,
        )
        if len(completed) < 60:
            raise ValueError("at least 60 completed daily bars are required")

        cache_key = (symbol, completed_through)
        fingerprint = self._fingerprint(completed)
        cached = self._cache.get(cache_key)
        if cached is not None and cached.fingerprint == fingerprint:
            return cached.snapshot

        snapshot = self._calculate_snapshot(completed)
        self._cache[cache_key] = _IndicatorCacheEntry(
            fingerprint=fingerprint,
            snapshot=snapshot,
        )
        return snapshot

    @staticmethod
    def _fingerprint(bars: list[KlineBar]) -> str:
        digest = blake2b(digest_size=16)
        for bar in bars:
            digest.update(
                (
                    f"{bar.timestamp.isoformat()}|{bar.open:.10g}|{bar.high:.10g}|"
                    f"{bar.low:.10g}|{bar.close:.10g}|{bar.volume:.10g};"
                ).encode("ascii")
            )
        return digest.hexdigest()

    @staticmethod
    def _calculate_snapshot(bars: list[KlineBar]) -> TechnicalSnapshot:
        frame = pd.DataFrame(
            {
                "open": [bar.open for bar in bars],
                "high": [bar.high for bar in bars],
                "low": [bar.low for bar in bars],
                "close": [bar.close for bar in bars],
                "volume": [bar.volume for bar in bars],
            }
        )
        stock = StockDataFrame.retype(frame.copy())

        ma5_series = stock["close_5_sma"]
        ma10_series = stock["close_10_sma"]
        ma20_series = stock["close_20_sma"]
        rsi14_series = stock["rsi_14"]
        atr14_series = stock["atr_14"]
        ma5 = float(ma5_series.iloc[-1])
        ma10 = float(ma10_series.iloc[-1])
        ma20 = float(ma20_series.iloc[-1])
        ma60 = float(stock["close_60_sma"].iloc[-1])
        ma200 = (
            float(stock["close_200_sma"].iloc[-1])
            if len(bars) >= 200
            else None
        )
        atr14 = float(atr14_series.iloc[-1])
        rsi14 = float(rsi14_series.iloc[-1])
        close = bars[-1].close

        trend_state = TechnicalIndicatorService._classify_trend(
            close=close,
            ma20=ma20,
            ma60=ma60,
            prior_ma20=float(ma20_series.iloc[-6]),
        )
        rsi_state = TechnicalIndicatorService._classify_rsi(rsi14)
        fibonacci = analyze_fibonacci(bars, trend_state=trend_state)
        bull_confirmation_sessions_ago = TechnicalIndicatorService._recent_bull_confirmation(
            bars, ma5_series, ma10_series, ma20_series, rsi14_series, atr14_series
        )

        return TechnicalSnapshot(
            ma5=ma5,
            ma10=ma10,
            ma20=ma20,
            ma60=ma60,
            ma200=ma200,
            atr14=atr14,
            atr_percent=atr14 / close * 100,
            atr_lower=max(0.01, ma20 - atr14 * 1.5),
            atr_upper=ma20 + atr14 * 1.5,
            rsi14=rsi14,
            rsi_state=rsi_state,
            bull_confirmation_sessions_ago=bull_confirmation_sessions_ago,
            trend_state=trend_state,
            support=min(bar.low for bar in bars[-20:]),
            resistance=max(bar.high for bar in bars[-20:]),
            trend_score={
                TrendState.BULL: 80.0,
                TrendState.RANGE: 50.0,
                TrendState.BEAR: 20.0,
            }[trend_state],
            fibonacci_score=fibonacci.score if fibonacci else None,
            fibonacci_state=fibonacci.state if fibonacci else None,
            fibonacci_swing_low=fibonacci.swing_low if fibonacci else None,
            fibonacci_swing_high=fibonacci.swing_high if fibonacci else None,
            fibonacci_23_6=fibonacci.level_23_6 if fibonacci else None,
            fibonacci_38_2=fibonacci.level_38_2 if fibonacci else None,
            fibonacci_50=fibonacci.level_50 if fibonacci else None,
            fibonacci_61_8=fibonacci.level_61_8 if fibonacci else None,
            fibonacci_78_6=fibonacci.level_78_6 if fibonacci else None,
            as_of=bars[-1].timestamp,
        )

    @staticmethod
    def _recent_bull_confirmation(
        bars: list[KlineBar],
        ma5_series,
        ma10_series,
        ma20_series,
        rsi14_series,
        atr14_series,
    ) -> int | None:
        last_index = len(bars) - 1
        for current_index in range(last_index, max(0, last_index - 4), -1):
            previous_index = current_index - 1
            values = (
                ma5_series.iloc[previous_index],
                ma10_series.iloc[previous_index],
                ma20_series.iloc[previous_index],
                rsi14_series.iloc[previous_index],
                atr14_series.iloc[previous_index],
                ma5_series.iloc[current_index],
                ma10_series.iloc[current_index],
                ma20_series.iloc[current_index],
                rsi14_series.iloc[current_index],
                atr14_series.iloc[current_index],
            )
            if not all(pd.notna(value) for value in values):
                continue
            previous = IndicatorPoint(
                timestamp=bars[previous_index].timestamp,
                close=bars[previous_index].close,
                ma5=float(values[0]),
                ma10=float(values[1]),
                ma20=float(values[2]),
                rsi14=float(values[3]),
                atr14=float(values[4]),
            )
            current = IndicatorPoint(
                timestamp=bars[current_index].timestamp,
                close=bars[current_index].close,
                ma5=float(values[5]),
                ma10=float(values[6]),
                ma20=float(values[7]),
                rsi14=float(values[8]),
                atr14=float(values[9]),
            )
            if classify_kline_signal(previous, current) is KlineSignalKind.BULL_CONFIRMED:
                return last_index - current_index
        return None

    @staticmethod
    def _classify_trend(
        *,
        close: float,
        ma20: float,
        ma60: float,
        prior_ma20: float,
    ) -> TrendState:
        if close > ma20 > ma60 and ma20 > prior_ma20:
            return TrendState.BULL
        if close < ma20 < ma60 and ma20 < prior_ma20:
            return TrendState.BEAR
        return TrendState.RANGE

    @staticmethod
    def _classify_rsi(rsi14: float) -> RsiState:
        if rsi14 < 30:
            return RsiState.EXTREME_OVERSOLD
        if rsi14 < 40:
            return RsiState.RECOVERING
        if rsi14 <= 55:
            return RsiState.PULLBACK
        if rsi14 <= 70:
            return RsiState.STRONG
        return RsiState.OVERHEATED
