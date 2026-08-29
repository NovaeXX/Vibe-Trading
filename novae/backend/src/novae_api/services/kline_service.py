from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from threading import RLock
from typing import Protocol
from zoneinfo import ZoneInfo

from novae_api.models.common import CacheState, DataMeta, MarketPhase
from novae_api.models.market import (
    KlineBar,
    KlineInterval,
    KlineSeries,
    SparklineBatch,
    SparklinePoint,
    SparklineSeries,
)
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import ProviderError, ProviderResult, SourceUnavailable
from novae_api.services.kline_signals import detect_kline_signals
from novae_api.services.trading_calendar import ChinaTradingCalendar

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class MinuteProvider(Protocol):
    name: str

    def fetch_many(
        self,
        symbols: Sequence[AStockSymbol],
        *,
        limit: int,
    ) -> ProviderResult[dict[str, list]]: ...


class DailyProvider(Protocol):
    def fetch_daily(self, symbol: AStockSymbol, *, limit: int): ...


@dataclass(slots=True)
class _MinuteCacheEntry:
    fetched_at: datetime
    fetch_limit: int
    source: str
    as_of: datetime
    bars: list
    warnings: tuple[str, ...]


class KlineService:
    def __init__(
        self,
        *,
        minute_provider: MinuteProvider,
        daily_provider: DailyProvider,
        ttl_seconds: int = 20,
        calendar: ChinaTradingCalendar | None = None,
        signal_detector=None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not 0 <= ttl_seconds <= 300:
            raise ValueError("ttl_seconds must be between 0 and 300")
        self._minute_provider = minute_provider
        self._daily_provider = daily_provider
        self._ttl = timedelta(seconds=ttl_seconds)
        self._calendar = calendar or ChinaTradingCalendar()
        self._signal_detector = signal_detector or detect_kline_signals
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._minute_cache: dict[str, _MinuteCacheEntry] = {}
        self._lock = RLock()

    def get_kline(
        self,
        symbol: AStockSymbol,
        *,
        interval: KlineInterval,
        limit: int,
    ) -> KlineSeries:
        now = self._now()
        moment = self._calendar.inspect(now)
        if interval in {
            KlineInterval.DAY_1,
            KlineInterval.WEEK_1,
            KlineInterval.MONTH_1,
        }:
            multiplier = {
                KlineInterval.DAY_1: 1,
                KlineInterval.WEEK_1: 6,
                KlineInterval.MONTH_1: 24,
            }[interval]
            result = self._daily_provider.fetch_daily(
                symbol, limit=min(800, limit * multiplier + 1)
            )
            end_date = self._target_session(moment.phase, moment.trade_date, moment.previous_trade_date)
            eligible_bars = [bar for bar in result.data if bar.timestamp.date() <= end_date]
            bars = (
                eligible_bars[-limit:]
                if interval is KlineInterval.DAY_1
                else self._aggregate_daily(eligible_bars, interval)[-limit:]
            )
            signal_end_date = (
                moment.previous_trade_date
                if moment.phase in {MarketPhase.INTRADAY, MarketPhase.LUNCH_BREAK}
                else end_date
            )
            signal_bars = [
                bar for bar in eligible_bars if bar.timestamp.date() <= signal_end_date
            ][-limit:]
            if not bars:
                raise SourceUnavailable(f"{symbol.qualified} 暂无可展示的日 K 数据")
            visible_timestamps = {bar.timestamp for bar in bars}
            signals = (
                [
                    signal
                    for signal in self._signal_detector(signal_bars)
                    if signal.timestamp in visible_timestamps
                ]
                if interval is KlineInterval.DAY_1 else []
            )
            return KlineSeries(
                meta=DataMeta(
                    source=result.source,
                    as_of=bars[-1].timestamp,
                    trade_date=moment.trade_date,
                    market_phase=moment.phase,
                    cache_state=CacheState.FRESH,
                    warnings=list(result.warnings),
                ),
                code=symbol.code,
                exchange=symbol.exchange.value,
                interval=interval,
                bars=bars,
                signals=signals,
            )

        fetched, state = self._minute_rows([symbol], fetch_limit=max(260, limit))
        entry = fetched.get(symbol.qualified)
        if entry is None:
            raise SourceUnavailable(f"{symbol.qualified} 暂无可展示的 1 分钟 K 线")
        minute_bars = self._filter_minute(entry.bars, now)
        minute_size = {
            KlineInterval.MINUTE_1: 1,
            KlineInterval.MINUTE_5: 5,
            KlineInterval.MINUTE_15: 15,
            KlineInterval.MINUTE_30: 30,
            KlineInterval.MINUTE_60: 60,
        }[interval]
        bars = (
            minute_bars[-limit:]
            if minute_size == 1
            else self._aggregate_minutes(minute_bars, minute_size)[-limit:]
        )
        if not bars:
            raise SourceUnavailable(f"{symbol.qualified} 当前交易阶段暂无 1 分钟 K 线")
        return KlineSeries(
            meta=DataMeta(
                source=entry.source,
                as_of=bars[-1].timestamp,
                trade_date=moment.trade_date,
                market_phase=moment.phase,
                cache_state=state,
                warnings=list(entry.warnings),
            ),
            code=symbol.code,
            exchange=symbol.exchange.value,
            interval=interval,
            bars=bars,
        )

    @staticmethod
    def _combine(rows: list[KlineBar]) -> KlineBar:
        last = rows[-1]
        amounts = [row.amount for row in rows if row.amount is not None]
        return KlineBar(
            timestamp=last.timestamp,
            open=rows[0].open,
            high=max(row.high for row in rows),
            low=min(row.low for row in rows),
            close=last.close,
            volume=sum(row.volume for row in rows),
            amount=sum(amounts) if amounts else None,
            provenance=last.provenance,
        )

    @classmethod
    def _aggregate_daily(
        cls, rows: list[KlineBar], interval: KlineInterval
    ) -> list[KlineBar]:
        grouped: dict[tuple[int, int], list[KlineBar]] = {}
        for row in rows:
            local = row.timestamp.astimezone(SHANGHAI_TZ)
            key = (
                (local.isocalendar().year, local.isocalendar().week)
                if interval is KlineInterval.WEEK_1
                else (local.year, local.month)
            )
            grouped.setdefault(key, []).append(row)
        return [cls._combine(grouped[key]) for key in sorted(grouped)]

    @classmethod
    def _aggregate_minutes(
        cls, rows: list[KlineBar], minutes: int
    ) -> list[KlineBar]:
        grouped: dict[tuple[date, int], list[KlineBar]] = {}
        for row in rows:
            local = row.timestamp.astimezone(SHANGHAI_TZ)
            session_minute = local.hour * 60 + local.minute
            grouped.setdefault(
                (local.date(), session_minute // minutes), []
            ).append(row)
        return [cls._combine(grouped[key]) for key in sorted(grouped)]

    def get_sparklines(
        self,
        symbols: Sequence[AStockSymbol],
    ) -> SparklineBatch:
        requested = list(dict.fromkeys(symbols))
        now = self._now()
        moment = self._calendar.inspect(now)
        fetched, state = self._minute_rows(requested, fetch_limit=260)
        series: list[SparklineSeries] = []
        missing: list[str] = []
        warnings: list[str] = []
        times: list[datetime] = []
        sources: list[str] = []
        for symbol in requested:
            entry = fetched.get(symbol.qualified)
            if entry is None:
                missing.append(symbol.qualified)
                continue
            bars = self._filter_minute(entry.bars, now)
            if not bars:
                missing.append(symbol.qualified)
                continue
            sources.append(entry.source)
            warnings.extend(entry.warnings)
            times.append(bars[-1].timestamp)
            series.append(
                SparklineSeries(
                    code=symbol.code,
                    exchange=symbol.exchange.value,
                    points=[
                        SparklinePoint(timestamp=bar.timestamp, price=bar.close)
                        for bar in bars
                    ],
                )
            )
        if missing:
            warnings.append(f"{len(missing)} 只股票暂无分时走势")
            state = CacheState.STALE
        return SparklineBatch(
            meta=DataMeta(
                source="+".join(dict.fromkeys(sources)) or self._minute_provider.name,
                as_of=max(times) if times else now,
                trade_date=moment.trade_date,
                market_phase=moment.phase,
                cache_state=state,
                warnings=list(dict.fromkeys(warnings)),
            ),
            requested_count=len(requested),
            series=series,
            missing_symbols=missing,
        )

    def _minute_rows(
        self,
        symbols: Sequence[AStockSymbol],
        *,
        fetch_limit: int,
    ) -> tuple[dict[str, _MinuteCacheEntry], CacheState]:
        now = self._now()
        with self._lock:
            stale = [
                symbol
                for symbol in symbols
                if symbol.qualified not in self._minute_cache
                or now - self._minute_cache[symbol.qualified].fetched_at > self._ttl
                or self._minute_cache[symbol.qualified].fetch_limit < fetch_limit
            ]
            state = CacheState.CACHED
            if stale:
                try:
                    result = self._minute_provider.fetch_many(stale, limit=fetch_limit)
                except ProviderError:
                    if any(symbol.qualified not in self._minute_cache for symbol in stale):
                        raise
                    state = CacheState.STALE
                else:
                    state = CacheState.FRESH
                    for symbol in stale:
                        bars = result.data.get(symbol.qualified)
                        if not bars:
                            continue
                        self._minute_cache[symbol.qualified] = _MinuteCacheEntry(
                            fetched_at=now,
                            fetch_limit=fetch_limit,
                            source=result.source,
                            as_of=bars[-1].timestamp,
                            bars=bars,
                            warnings=result.warnings,
                        )
            return (
                {
                    symbol.qualified: self._minute_cache[symbol.qualified]
                    for symbol in symbols
                    if symbol.qualified in self._minute_cache
                },
                state,
            )

    def _filter_minute(self, bars: list, now: datetime) -> list:
        moment = self._calendar.inspect(now)
        target_date = self._target_session(
            moment.phase,
            moment.trade_date,
            moment.previous_trade_date,
        )
        cutoff = self._cutoff(moment.phase, target_date, now)
        return [
            bar
            for bar in bars
            if bar.timestamp.astimezone(SHANGHAI_TZ).date() == target_date
            and bar.timestamp.astimezone(SHANGHAI_TZ) <= cutoff
        ]

    @staticmethod
    def _target_session(
        phase: MarketPhase,
        trade_date: date,
        previous_trade_date: date,
    ) -> date:
        return previous_trade_date if phase is MarketPhase.PRE_MARKET else trade_date

    @staticmethod
    def _cutoff(phase: MarketPhase, target_date: date, now: datetime) -> datetime:
        if phase in (MarketPhase.PRE_MARKET, MarketPhase.AFTER_CLOSE, MarketPhase.HOLIDAY):
            return datetime.combine(target_date, time(15, 0), tzinfo=SHANGHAI_TZ)
        return now.astimezone(SHANGHAI_TZ)
