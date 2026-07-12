from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from threading import RLock

from novae_api.models.market import Quote
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import ProviderError, ProviderResult, QuoteProvider, SourceUnavailable


class QuoteSnapshotCache:
    def __init__(
        self,
        *,
        provider: QuoteProvider,
        batch_size: int = 200,
        ttl_seconds: int = 30,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if ttl_seconds < 0:
            raise ValueError("ttl_seconds cannot be negative")
        self._provider = provider
        self._batch_size = batch_size
        self._ttl = timedelta(seconds=ttl_seconds)
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._lock = RLock()
        self._quotes: dict[str, Quote] = {}
        self._covered_symbols: set[str] = set()
        self._last_refresh: datetime | None = None
        self._as_of: datetime | None = None
        self._source = provider.name
        self._warnings: tuple[str, ...] = ()

    def get(
        self,
        symbols: Sequence[AStockSymbol],
        *,
        force_refresh: bool = False,
    ) -> ProviderResult[dict[str, Quote]]:
        requested = list(dict.fromkeys(symbols))
        requested_keys = {symbol.qualified for symbol in requested}
        if not requested:
            return ProviderResult(
                source=self._provider.name,
                as_of=self._now(),
                data={},
            )

        with self._lock:
            now = self._now()
            cache_is_fresh = (
                self._last_refresh is not None and now - self._last_refresh <= self._ttl
            )
            if not force_refresh and cache_is_fresh and requested_keys <= self._covered_symbols:
                return self._result_for(requested_keys, now)

            if force_refresh or not cache_is_fresh:
                to_fetch = requested
            else:
                to_fetch = [
                    symbol for symbol in requested if symbol.qualified not in self._covered_symbols
                ]

            warnings: list[str] = []
            sources: list[str] = []
            batch_times: list[datetime] = []
            successful_batches = 0
            first_error: ProviderError | None = None

            for start in range(0, len(to_fetch), self._batch_size):
                batch = to_fetch[start : start + self._batch_size]
                try:
                    result = self._provider.fetch_quotes(batch)
                except ProviderError as error:
                    first_error = first_error or error
                    warnings.append(str(error))
                    continue
                successful_batches += 1
                sources.append(result.source)
                batch_times.append(result.as_of)
                warnings.extend(result.warnings)
                self._quotes.update(result.data)

            if to_fetch and successful_batches == 0 and not self._quotes:
                if first_error is not None:
                    raise first_error
                raise SourceUnavailable("quote provider returned no usable batches")

            self._covered_symbols.update(symbol.qualified for symbol in to_fetch)
            self._last_refresh = now
            if batch_times:
                self._as_of = max(batch_times)
            elif self._as_of is None:
                self._as_of = now
            if sources:
                self._source = "+".join(dict.fromkeys(sources))
            self._warnings = tuple(dict.fromkeys(warnings))
            return self._result_for(requested_keys, now)

    def _result_for(
        self,
        requested_keys: set[str],
        fallback_time: datetime,
    ) -> ProviderResult[dict[str, Quote]]:
        return ProviderResult(
            source=self._source,
            as_of=self._as_of or fallback_time,
            data={key: self._quotes[key] for key in requested_keys if key in self._quotes},
            warnings=self._warnings,
        )

