from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from threading import RLock

from novae_api.models.common import CacheState, DataMeta
from novae_api.models.market import LiveQuoteBatch, Quote
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import ProviderError, QuoteProvider
from novae_api.services.trading_calendar import ChinaTradingCalendar


class LiveQuoteService:
    def __init__(
        self,
        *,
        provider: QuoteProvider,
        ttl_seconds: int = 30,
        calendar: ChinaTradingCalendar | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not 0 <= ttl_seconds <= 300:
            raise ValueError("ttl_seconds must be between 0 and 300")
        self._provider = provider
        self._ttl = timedelta(seconds=ttl_seconds)
        self._calendar = calendar or ChinaTradingCalendar()
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._quotes: dict[str, Quote] = {}
        self._fetched_at: dict[str, datetime] = {}
        self._source = provider.name
        self._as_of: dict[str, datetime] = {}
        self._warnings: tuple[str, ...] = ()
        self._lock = RLock()

    def get_quotes(
        self,
        symbols: Sequence[AStockSymbol],
        *,
        force_refresh: bool = False,
    ) -> LiveQuoteBatch:
        requested = list(dict.fromkeys(symbols))
        now = self._now()
        moment = self._calendar.inspect(now)
        if not requested:
            return LiveQuoteBatch(
                meta=DataMeta(
                    source=self._provider.name,
                    as_of=now,
                    trade_date=moment.trade_date,
                    market_phase=moment.phase,
                    cache_state=CacheState.FRESH,
                ),
                requested_count=0,
                quotes=[],
            )

        with self._lock:
            stale = [
                symbol
                for symbol in requested
                if force_refresh
                or symbol.qualified not in self._fetched_at
                or now - self._fetched_at[symbol.qualified] > self._ttl
            ]
            refreshed = False
            stale_fallback = False
            stale_symbols: list[str] = []
            warnings: list[str] = []
            if stale:
                try:
                    result = self._provider.fetch_quotes(stale)
                except ProviderError as error:
                    if any(symbol.qualified not in self._quotes for symbol in stale):
                        raise
                    stale_fallback = True
                    stale_symbols = [symbol.qualified for symbol in stale]
                    warnings.append(f"实时行情刷新失败，继续显示上次数据: {error}")
                else:
                    refreshed = True
                    self._source = result.source
                    self._warnings = result.warnings
                    warnings.extend(result.warnings)
                    for symbol in stale:
                        key = symbol.qualified
                        self._fetched_at[key] = now
                        quote = result.data.get(key)
                        if quote is None:
                            self._quotes.pop(key, None)
                            self._as_of.pop(key, None)
                            continue
                        self._quotes[key] = quote
                        self._as_of[key] = quote.timestamp or result.as_of

            keys = [symbol.qualified for symbol in requested]
            quotes = [self._quotes[key] for key in keys if key in self._quotes]
            missing = [key for key in keys if key not in self._quotes]
            warnings.extend(self._warnings)
            if missing:
                warnings.append(f"{len(missing)} 只股票暂无实时报价")
            state = (
                CacheState.STALE
                if stale_fallback or missing
                else CacheState.FRESH
                if refreshed
                else CacheState.CACHED
            )
            as_of_values = [self._as_of[key] for key in keys if key in self._as_of]
            return LiveQuoteBatch(
                meta=DataMeta(
                    source=self._source,
                    as_of=max(as_of_values) if as_of_values else now,
                    trade_date=moment.trade_date,
                    market_phase=moment.phase,
                    cache_state=state,
                    warnings=list(dict.fromkeys(warnings)),
                ),
                requested_count=len(requested),
                quotes=quotes,
                missing_symbols=missing,
                stale_symbols=stale_symbols,
            )
