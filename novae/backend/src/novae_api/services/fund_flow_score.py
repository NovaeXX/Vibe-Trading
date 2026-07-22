from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import timedelta
from threading import RLock
from typing import Protocol

from novae_api.models.signals import SignalSnapshot
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import ProviderError, ProviderResult, SourceUnavailable
from novae_api.services.radar_enrichment import fund_flow_scores


class FullMarketSignalProvider(Protocol):
    name: str

    def fetch(self) -> ProviderResult[dict[str, SignalSnapshot]]: ...


class FundFlowScoreService:
    """Score requested stocks against a cached full-market money-flow snapshot."""

    def __init__(
        self,
        providers: Sequence[FullMarketSignalProvider],
        *,
        ttl_seconds: int = 60,
        clock=time.monotonic,
    ) -> None:
        if not providers:
            raise ValueError("at least one fund-flow provider is required")
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be positive")
        self._providers = tuple(providers)
        self._ttl = timedelta(seconds=ttl_seconds).total_seconds()
        self._clock = clock
        self._cache: tuple[float, ProviderResult[dict[str, float | None]]] | None = None
        self._lock = RLock()

    def fetch(
        self,
        symbols: Sequence[AStockSymbol],
        *,
        force_refresh: bool = False,
    ) -> ProviderResult[dict[str, float | None]]:
        market = self._full_market(force_refresh=force_refresh)
        requested = dict.fromkeys(symbol.qualified for symbol in symbols)
        return ProviderResult(
            source=market.source,
            as_of=market.as_of,
            data={key: market.data.get(key) for key in requested},
            warnings=market.warnings,
        )

    def _full_market(
        self,
        *,
        force_refresh: bool,
    ) -> ProviderResult[dict[str, float | None]]:
        with self._lock:
            cached = self._cache
            if (
                not force_refresh
                and cached is not None
                and self._clock() < cached[0]
            ):
                return cached[1]

        warnings: list[str] = []
        for provider in self._providers:
            try:
                raw = provider.fetch()
                scored = ProviderResult(
                    source=raw.source,
                    as_of=raw.as_of,
                    data=fund_flow_scores(raw.data),
                    warnings=tuple(dict.fromkeys((*warnings, *raw.warnings))),
                )
                with self._lock:
                    self._cache = (self._clock() + self._ttl, scored)
                return scored
            except ProviderError as error:
                warnings.append(f"{getattr(provider, 'name', '资金流数据源')}: {error}")

        raise SourceUnavailable(
            "; ".join(warnings) or "full-market fund flow is unavailable"
        )