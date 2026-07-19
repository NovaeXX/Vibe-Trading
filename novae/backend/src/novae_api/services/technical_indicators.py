from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from hashlib import blake2b

import pandas as pd
from stockstats import StockDataFrame

from novae_api.models.market import KlineBar
from novae_api.models.radar import (
    RsiState,
    TechnicalSnapshot,
    TrendState,
)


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

        ma5 = float(stock["close_5_sma"].iloc[-1])
        ma10 = float(stock["close_10_sma"].iloc[-1])
        ma20_series = stock["close_20_sma"]
        ma20 = float(ma20_series.iloc[-1])
        ma60 = float(stock["close_60_sma"].iloc[-1])
        ma200 = (
            float(stock["close_200_sma"].iloc[-1])
            if len(bars) >= 200
            else None
        )
        atr14 = float(stock["atr_14"].iloc[-1])
        rsi14 = float(stock["rsi_14"].iloc[-1])
        close = bars[-1].close

        trend_state = TechnicalIndicatorService._classify_trend(
            close=close,
            ma20=ma20,
            ma60=ma60,
            prior_ma20=float(ma20_series.iloc[-6]),
        )
        rsi_state = TechnicalIndicatorService._classify_rsi(rsi14)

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
            trend_state=trend_state,
            support=min(bar.low for bar in bars[-20:]),
            resistance=max(bar.high for bar in bars[-20:]),
            trend_score={
                TrendState.BULL: 80.0,
                TrendState.RANGE: 50.0,
                TrendState.BEAR: 20.0,
            }[trend_state],
            as_of=bars[-1].timestamp,
        )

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
