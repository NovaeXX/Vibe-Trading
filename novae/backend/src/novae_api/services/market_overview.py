from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from threading import Lock
from typing import Any
from zoneinfo import ZoneInfo

from novae_api.models.common import CacheState, DataMeta, MarketPhase
from novae_api.models.market import (
    BoardKind,
    BoardSnapshot,
    DataMode,
    MarketOverview,
    MarketSentiment,
    Quote,
    SectionState,
)
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderError, ProviderResult
from novae_api.services.trading_calendar import ChinaTradingCalendar
from novae_api.storage.cache import CacheStore

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
INDEX_SYMBOLS = tuple(
    normalize_symbol(symbol)
    for symbol in (
        "SH000001",
        "SZ399001",
        "SZ399006",
        "SH000688",
        "SH000300",
        "SH000905",
    )
)


@dataclass(slots=True)
class _CacheEntry:
    result: ProviderResult
    fetched_at: datetime


class MarketOverviewService:
    def __init__(
        self,
        *,
        quote_provider,
        market_provider,
        calendar: ChinaTradingCalendar,
        persistent_cache: CacheStore | None = None,
        now: Callable[[], datetime] | None = None,
        light_ttl_seconds: int = 30,
        heavy_ttl_seconds: int = 120,
    ) -> None:
        self._quote_provider = quote_provider
        self._market_provider = market_provider
        self._calendar = calendar
        self._persistent_cache = persistent_cache
        self._now = now or (lambda: datetime.now(SHANGHAI_TZ))
        self._light_ttl = light_ttl_seconds
        self._heavy_ttl = heavy_ttl_seconds
        self._cache: dict[str, _CacheEntry] = {}
        self._refresh_lock = Lock()

    def get_overview(self, *, force_refresh: bool = False) -> MarketOverview:
        with self._refresh_lock:
            return self._build_overview(force_refresh=force_refresh)

    def _build_overview(self, *, force_refresh: bool) -> MarketOverview:
        now = self._now()
        moment = self._calendar.inspect(now)
        data_mode, trade_date = self._data_context(moment.phase, moment)

        index_result, index_state, index_warnings = self._load_section(
            "indices",
            self._light_ttl,
            lambda: self._quote_provider.fetch_quotes(list(INDEX_SYMBOLS)),
            now,
            force_refresh,
            trade_date,
            moment.phase,
        )
        industry_result, industry_state, industry_warnings = self._load_section(
            "industries",
            self._heavy_ttl,
            lambda: self._market_provider.fetch_boards(BoardKind.INDUSTRY, limit=12),
            now,
            force_refresh,
            trade_date,
            moment.phase,
        )
        concept_result, concept_state, concept_warnings = self._load_section(
            "concepts",
            self._heavy_ttl,
            lambda: self._market_provider.fetch_boards(BoardKind.CONCEPT, limit=12),
            now,
            force_refresh,
            trade_date,
            moment.phase,
        )
        sentiment_result, sentiment_state, sentiment_warnings = self._load_section(
            "sentiment",
            self._heavy_ttl,
            lambda: self._market_provider.fetch_sentiment(trade_date),
            now,
            force_refresh,
            trade_date,
            moment.phase,
        )

        sections = {
            "indices": index_state,
            "industries": industry_state,
            "concepts": concept_state,
            "sentiment": sentiment_state,
        }
        results = [
            result
            for result in (
                index_result,
                industry_result,
                concept_result,
                sentiment_result,
            )
            if result is not None
        ]
        warnings = [
            *index_warnings,
            *industry_warnings,
            *concept_warnings,
            *sentiment_warnings,
        ]
        for result in results:
            warnings.extend(result.warnings)

        sources: list[str] = []
        for result in results:
            for source in result.source.split("+"):
                if source and source not in sources:
                    sources.append(source)
        as_of = max((result.as_of for result in results), default=now)
        cache_state = self._overall_cache_state(sections)

        index_data = index_result.data if index_result is not None else {}
        indices = [
            index_data[symbol.qualified]
            for symbol in INDEX_SYMBOLS
            if symbol.qualified in index_data
        ]
        return MarketOverview(
            meta=DataMeta(
                source="+".join(sources) or "unavailable",
                as_of=as_of,
                trade_date=trade_date,
                market_phase=moment.phase,
                cache_state=cache_state,
                warnings=warnings,
            ),
            data_mode=data_mode,
            indices=indices,
            industries=industry_result.data if industry_result is not None else [],
            concepts=concept_result.data if concept_result is not None else [],
            sentiment=sentiment_result.data if sentiment_result is not None else None,
            sections=sections,
        )

    def _load_section(
        self,
        key: str,
        ttl_seconds: int,
        loader: Callable[[], ProviderResult[Any]],
        now: datetime,
        force_refresh: bool,
        trade_date: date,
        market_phase: MarketPhase,
    ) -> tuple[ProviderResult[Any] | None, SectionState, list[str]]:
        cached = self._cache.get(key)
        persistence_warnings: list[str] = []
        if cached is None and self._persistent_cache is not None:
            try:
                persisted = self._persistent_cache.get(key, self._parser_for(key))
            except Exception as error:
                persisted = None
                persistence_warnings.append(f"{key}: persistent cache read failed: {error}")
            if persisted is not None:
                cached = _CacheEntry(
                    result=persisted.result,
                    fetched_at=persisted.updated_at,
                )
                self._cache[key] = cached
        if cached is not None and not force_refresh:
            age = (now - cached.fetched_at).total_seconds()
            if age <= ttl_seconds:
                return cached.result, SectionState.CACHED, persistence_warnings
        try:
            result = loader()
        except ProviderError as error:
            warning = f"{key}: {error}"
        except Exception as error:
            warning = f"{key}: unexpected failure: {error}"
        else:
            self._cache[key] = _CacheEntry(result=result, fetched_at=now)
            if self._persistent_cache is not None:
                try:
                    self._persistent_cache.put(
                        key,
                        result,
                        trade_date=trade_date,
                        market_phase=market_phase,
                        updated_at=now,
                        ttl_seconds=ttl_seconds,
                    )
                except Exception as error:
                    persistence_warnings.append(
                        f"{key}: persistent cache write failed: {error}"
                    )
            return result, SectionState.FRESH, persistence_warnings

        if cached is not None:
            return cached.result, SectionState.STALE, [*persistence_warnings, warning]
        return None, SectionState.UNAVAILABLE, [*persistence_warnings, warning]

    @staticmethod
    def _parser_for(key: str) -> Callable[[Any], Any]:
        if key == "indices":
            return lambda payload: {
                str(symbol): Quote.model_validate(quote)
                for symbol, quote in payload.items()
            }
        if key in {"industries", "concepts"}:
            return lambda payload: [BoardSnapshot.model_validate(row) for row in payload]
        if key == "sentiment":
            return MarketSentiment.model_validate
        raise ValueError(f"unsupported market cache section: {key}")

    @staticmethod
    def _data_context(phase: MarketPhase, moment) -> tuple[DataMode, Any]:
        if phase in {MarketPhase.INTRADAY, MarketPhase.LUNCH_BREAK}:
            return DataMode.LIVE, moment.trade_date
        if phase is MarketPhase.AFTER_CLOSE:
            return DataMode.OFFICIAL_CLOSE, moment.trade_date
        if phase is MarketPhase.PRE_MARKET:
            return DataMode.PREVIOUS_CLOSE, moment.previous_trade_date
        return DataMode.PREVIOUS_CLOSE, moment.trade_date

    @staticmethod
    def _overall_cache_state(sections: dict[str, SectionState]) -> CacheState:
        states = set(sections.values())
        if states == {SectionState.UNAVAILABLE}:
            return CacheState.UNAVAILABLE
        if SectionState.STALE in states or SectionState.UNAVAILABLE in states:
            return CacheState.STALE
        if SectionState.FRESH in states:
            return CacheState.FRESH
        return CacheState.CACHED
