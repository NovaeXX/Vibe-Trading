from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock

from pydantic import TypeAdapter

from novae_api.models.common import MarketPhase
from novae_api.models.global_observation import (
    AiIndustryCategory,
    DataAvailability,
    DataStamp,
    DataWarning,
    GlobalObservationSnapshot,
    IndustryIndexDetail,
    ObservationValue,
)
from novae_api.models.instruments import InstrumentId, MarketCode
from novae_api.providers.base import ProviderResult
from novae_api.providers.global_market.base import instrument_key
from novae_api.providers.global_market.indices import MARKET_INDEX_FACTORS
from novae_api.providers.global_market.macro import MACRO_FACTORS, SINA_MACRO_FACTORS
from novae_api.services.industry_catalog import IndustryCatalog, IndustryDefinition
from novae_api.services.industry_index import IndustryIndexEngine
from novae_api.storage.cache import CacheStore


VALUE_MAP_ADAPTER = TypeAdapter(dict[str, ObservationValue])
ALL_MACRO_FACTORS = {**MACRO_FACTORS, **SINA_MACRO_FACTORS}
DEFAULT_MACRO_FACTOR_IDS = tuple(ALL_MACRO_FACTORS)
DEFAULT_MARKET_INDEX_FACTOR_IDS = tuple(MARKET_INDEX_FACTORS)
DEFAULT_QUOTE_TTLS = {
    MarketCode.A: 30,
    MarketCode.US: 30,
    MarketCode.KR: 30,
    MarketCode.JP: 30,
}


@dataclass(slots=True)
class _CacheEntry:
    values: dict[str, ObservationValue]
    fetched_at: datetime
    warnings: tuple[DataWarning, ...] = ()


def _is_usable(
    value: ObservationValue | None,
    *,
    require_change: bool = False,
) -> bool:
    return bool(
        value is not None
        and value.value is not None
        and (not require_change or value.change_pct is not None)
        and value.stamp.availability is not DataAvailability.UNAVAILABLE
    )


def _stale_copy(value: ObservationValue) -> ObservationValue:
    previous_message = value.stamp.message
    suffix = "上游刷新失败，使用上次成功数据"
    message = f"{previous_message}；{suffix}" if previous_message else suffix
    stamp = value.stamp.model_copy(
        update={
            "availability": DataAvailability.STALE,
            "message": message,
        },
    )
    return value.model_copy(update={"stamp": stamp})


class GlobalObservationService:
    def __init__(
        self,
        *,
        catalog: IndustryCatalog,
        macro_provider,
        quote_providers: Mapping[MarketCode, object],
        market_index_provider=None,
        persistent_cache: CacheStore | None = None,
        index_engine: IndustryIndexEngine | None = None,
        now: Callable[[], datetime] | None = None,
        macro_factor_ids: Sequence[str] = DEFAULT_MACRO_FACTOR_IDS,
        market_index_factor_ids: Sequence[str] = DEFAULT_MARKET_INDEX_FACTOR_IDS,
        macro_ttl_seconds: int = 300,
        market_index_ttl_seconds: int = 30,
        quote_ttl_seconds: Mapping[MarketCode, int] | None = None,
        refresh_cooldown_seconds: int = 5,
    ) -> None:
        self._catalog = catalog
        self._macro_provider = macro_provider
        self._market_index_provider = market_index_provider
        self._quote_providers = dict(quote_providers)
        self._persistent_cache = persistent_cache
        self._index_engine = index_engine or IndustryIndexEngine()
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._macro_factor_ids = tuple(dict.fromkeys(macro_factor_ids))
        self._market_index_factor_ids = (
            tuple(dict.fromkeys(market_index_factor_ids))
            if market_index_provider is not None
            else ()
        )
        self._macro_ttl = macro_ttl_seconds
        self._market_index_ttl = market_index_ttl_seconds
        self._quote_ttls = {**DEFAULT_QUOTE_TTLS, **(quote_ttl_seconds or {})}
        self._refresh_cooldown = refresh_cooldown_seconds
        self._cache: dict[str, _CacheEntry] = {}
        self._industry_contexts = self._build_industry_contexts()
        self._latest_details: dict[tuple[str, str], IndustryIndexDetail] = {}
        self._last_forced_refresh_at: datetime | None = None
        self._refresh_lock = Lock()

    def get_snapshot(self, *, force_refresh: bool = False) -> GlobalObservationSnapshot:
        with self._refresh_lock:
            now = self._now()
            effective_force = self._allow_force_refresh(force_refresh, now)
            return self._build_snapshot(now=now, force_refresh=effective_force)

    def get_industry(
        self,
        industry_id: str,
        *,
        category: str | None = None,
        force_refresh: bool = False,
    ) -> IndustryIndexDetail:
        context_key = self._resolve_industry_context(industry_id, category)
        self.get_snapshot(force_refresh=force_refresh)
        try:
            return self._latest_details[context_key]
        except KeyError as exc:
            raise KeyError(industry_id) from exc

    def _resolve_industry_context(
        self,
        industry_id: str,
        category: str | None,
    ) -> tuple[str, str]:
        if category is not None:
            key = (industry_id, category)
            if key not in self._industry_contexts:
                raise KeyError(industry_id)
            return key
        global_key = (industry_id, "全球产业")
        if global_key in self._industry_contexts:
            return global_key
        for key in self._industry_contexts:
            if key[0] == industry_id:
                return key
        raise KeyError(industry_id)

    def _allow_force_refresh(self, requested: bool, now: datetime) -> bool:
        if not requested:
            return False
        if self._last_forced_refresh_at is not None:
            elapsed = (now - self._last_forced_refresh_at).total_seconds()
            if elapsed < self._refresh_cooldown:
                return False
        self._last_forced_refresh_at = now
        return True

    def _build_snapshot(
        self,
        *,
        now: datetime,
        force_refresh: bool,
    ) -> GlobalObservationSnapshot:
        warnings: list[DataWarning] = []
        macro_values, section_warnings = self._load_section(
            key="macro",
            scope="macro",
            expected_ids=self._macro_factor_ids,
            ttl_seconds=self._macro_ttl,
            loader=lambda: self._macro_provider.snapshot(self._macro_factor_ids),
            missing_factory=self._missing_macro,
            now=now,
            force_refresh=force_refresh,
            require_change=False,
        )
        warnings.extend(section_warnings)

        market_index_values: dict[str, ObservationValue] = {}
        if self._market_index_factor_ids:
            market_index_values, section_warnings = self._load_section(
                key="market-indices",
                scope="market-indices",
                expected_ids=self._market_index_factor_ids,
                ttl_seconds=self._market_index_ttl,
                loader=lambda: self._market_index_provider.snapshot(
                    self._market_index_factor_ids,
                ),
                missing_factory=self._missing_market_index,
                now=now,
                force_refresh=force_refresh,
                require_change=True,
            )
            warnings.extend(section_warnings)

        instruments = self._catalog_instruments()
        quote_values: dict[str, ObservationValue] = {}
        for market in MarketCode:
            market_instruments = instruments.get(market, ())
            if not market_instruments:
                continue
            provider = self._quote_providers.get(market)
            loader = (
                (lambda provider=provider, items=market_instruments: provider.quotes(items))
                if provider is not None
                else lambda: {}
            )
            market_values, section_warnings = self._load_section(
                key=f"quotes:{market.value}",
                scope=market.value,
                expected_ids=tuple(instrument_key(item) for item in market_instruments),
                ttl_seconds=self._quote_ttls[market],
                loader=loader,
                missing_factory=lambda key, market=market: self._missing_quote(
                    key,
                    market,
                    "该市场尚未配置可用数据源" if provider is None else "数据源未返回该标的",
                ),
                now=now,
                force_refresh=force_refresh,
                require_change=True,
            )
            quote_values.update(market_values)
            warnings.extend(section_warnings)

        details: dict[tuple[str, str], IndustryIndexDetail] = {}
        global_summaries = []
        for industry in self._catalog.global_industries:
            detail = self._calculate_industry(
                industry,
                category="全球产业",
                quotes=quote_values,
            )
            details[(industry.id, "全球产业")] = detail
            global_summaries.append(detail.summary)
            self._append_index_warning(warnings, detail)

        ai_categories = []
        for category in self._catalog.ai_categories:
            summaries = []
            for industry in category.industries:
                detail = self._calculate_industry(
                    industry,
                    category=category.name,
                    quotes=quote_values,
                )
                details[(industry.id, category.name)] = detail
                summaries.append(detail.summary)
                self._append_index_warning(warnings, detail)
            ai_categories.append(
                AiIndustryCategory(
                    id=category.id,
                    name=category.name,
                    industries=summaries,
                ),
            )

        self._latest_details = details
        return GlobalObservationSnapshot(
            generated_at=now,
            macro_factors=[
                macro_values[factor_id]
                for factor_id in self._macro_factor_ids
                if factor_id in macro_values
            ] + [
                market_index_values[factor_id]
                for factor_id in self._market_index_factor_ids
                if factor_id in market_index_values
            ],
            global_industries=global_summaries,
            ai_categories=ai_categories,
            warnings=self._deduplicate_warnings(warnings),
        )

    def _load_section(
        self,
        *,
        key: str,
        scope: str,
        expected_ids: Sequence[str],
        ttl_seconds: int,
        loader: Callable[[], Mapping[str, ObservationValue]],
        missing_factory: Callable[[str], ObservationValue],
        now: datetime,
        force_refresh: bool,
        require_change: bool,
    ) -> tuple[dict[str, ObservationValue], list[DataWarning]]:
        cached = self._load_cached(key)
        if cached is not None and not force_refresh:
            age = (now - cached.fetched_at).total_seconds()
            if age <= ttl_seconds:
                return cached.values, list(cached.warnings)

        loader_failed = False
        try:
            loaded = dict(loader())
        except Exception:
            loaded = {}
            loader_failed = True

        values: dict[str, ObservationValue] = {}
        used_stale_cache = False
        upstream_unavailable = loader_failed
        for item_id in expected_ids:
            current = loaded.get(item_id)
            previous = cached.values.get(item_id) if cached is not None else None
            if _is_usable(current, require_change=require_change):
                values[item_id] = current
            elif _is_usable(previous, require_change=require_change):
                values[item_id] = _stale_copy(previous)
                used_stale_cache = True
            else:
                values[item_id] = current or missing_factory(item_id)
                upstream_unavailable = True

        warnings: list[DataWarning] = []
        if used_stale_cache:
            warnings.append(
                DataWarning(
                    scope=scope,
                    code="stale_cache_used",
                    message=f"{scope} 上游刷新失败，已保留上次成功数据",
                ),
            )
        elif upstream_unavailable:
            warnings.append(
                DataWarning(
                    scope=scope,
                    code="upstream_unavailable",
                    message=f"{scope} 数据源暂不可用",
                ),
            )

        completed_at = self._now()
        warning_tuple = tuple(warnings)
        self._cache[key] = _CacheEntry(
            values=values,
            fetched_at=completed_at,
            warnings=warning_tuple,
        )
        self._persist(
            key,
            values,
            warnings=warning_tuple,
            now=completed_at,
            ttl_seconds=ttl_seconds,
        )
        return values, warnings

    def _load_cached(self, key: str) -> _CacheEntry | None:
        cached = self._cache.get(key)
        if cached is not None or self._persistent_cache is None:
            return cached
        try:
            persisted = self._persistent_cache.get(
                f"global-observation:{key}",
                VALUE_MAP_ADAPTER.validate_python,
            )
        except Exception:
            return None
        if persisted is None:
            return None
        cached = _CacheEntry(
            values=persisted.result.data,
            fetched_at=persisted.updated_at,
            warnings=tuple(
                warning
                for raw in persisted.result.warnings
                if (warning := self._parse_warning(raw)) is not None
            ),
        )
        self._cache[key] = cached
        return cached

    def _persist(
        self,
        key: str,
        values: dict[str, ObservationValue],
        *,
        warnings: tuple[DataWarning, ...],
        now: datetime,
        ttl_seconds: int,
    ) -> None:
        if self._persistent_cache is None:
            return
        sources = sorted({value.stamp.source for value in values.values()})
        timestamps = [
            value.stamp.as_of
            for value in values.values()
            if value.stamp.as_of is not None
        ]
        result = ProviderResult(
            source="+".join(sources) or "unavailable",
            as_of=max(timestamps, default=now),
            data=values,
            warnings=tuple(warning.model_dump_json() for warning in warnings),
        )
        try:
            self._persistent_cache.put(
                f"global-observation:{key}",
                result,
                trade_date=now.date(),
                market_phase=MarketPhase.AFTER_CLOSE,
                updated_at=now,
                ttl_seconds=ttl_seconds,
            )
        except Exception:
            return

    def _catalog_instruments(self) -> dict[MarketCode, tuple[InstrumentId, ...]]:
        grouped: dict[MarketCode, dict[str, InstrumentId]] = {
            market: {} for market in MarketCode
        }
        for industry in self._all_industries():
            for constituent in industry.constituents:
                key = instrument_key(constituent.instrument)
                grouped[constituent.instrument.market][key] = constituent.instrument
            for market, symbol in industry.official_indices.items():
                instrument = InstrumentId(market=market, symbol=symbol)
                grouped[market][instrument_key(instrument)] = instrument
        return {
            market: tuple(values.values())
            for market, values in grouped.items()
            if values
        }

    def _all_industries(self) -> tuple[IndustryDefinition, ...]:
        unique: dict[str, IndustryDefinition] = {
            industry.id: industry for industry in self._catalog.global_industries
        }
        for category in self._catalog.ai_categories:
            for industry in category.industries:
                unique.setdefault(industry.id, industry)
        return tuple(unique.values())

    def _calculate_industry(
        self,
        industry: IndustryDefinition,
        *,
        category: str,
        quotes: Mapping[str, ObservationValue],
    ) -> IndustryIndexDetail:
        official_by_market = {
            market: quote
            for market, symbol in industry.official_indices.items()
            if _is_usable(
                (quote := quotes.get(f"{market.value}:{symbol}")),
                require_change=True,
            )
        }
        official = next(
            (
                official_by_market[market]
                for market in industry.official_indices
                if market in official_by_market
            ),
            None,
        )
        return self._index_engine.calculate(
            industry,
            category=category,
            quotes=quotes,
            official=official,
            official_by_market=official_by_market,
        )

    def _build_industry_contexts(
        self,
    ) -> dict[tuple[str, str], IndustryDefinition]:
        contexts = {
            (industry.id, "全球产业"): industry
            for industry in self._catalog.global_industries
        }
        for category in self._catalog.ai_categories:
            for industry in category.industries:
                contexts[(industry.id, category.name)] = industry
        return contexts

    @staticmethod
    def _parse_warning(raw: str) -> DataWarning | None:
        try:
            return DataWarning.model_validate_json(raw)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _append_index_warning(
        warnings: list[DataWarning],
        detail: IndustryIndexDetail,
    ) -> None:
        if detail.summary.stamp.availability is DataAvailability.UNAVAILABLE:
            warnings.append(
                DataWarning(
                    scope=detail.summary.id,
                    code="insufficient_coverage",
                    message=f"{detail.summary.name} 有效权重覆盖不足 60%",
                ),
            )

    @staticmethod
    def _deduplicate_warnings(warnings: Sequence[DataWarning]) -> list[DataWarning]:
        unique: dict[tuple[str, str, str], DataWarning] = {}
        for warning in warnings:
            unique[(warning.scope, warning.code, warning.message)] = warning
        return list(unique.values())

    @staticmethod
    def _missing_macro(factor_id: str) -> ObservationValue:
        factor = ALL_MACRO_FACTORS.get(factor_id)
        return ObservationValue(
            id=factor_id,
            name=factor.name if factor is not None else factor_id,
            value=None,
            change_pct=None,
            unit=factor.unit if factor is not None else None,
            stamp=DataStamp(
                source="macro",
                as_of=None,
                availability=DataAvailability.UNAVAILABLE,
                message="宏观数据源未返回该指标",
            ),
        )

    @staticmethod
    def _missing_market_index(factor_id: str) -> ObservationValue:
        factor = MARKET_INDEX_FACTORS.get(factor_id)
        return ObservationValue(
            id=factor_id,
            name=factor.name if factor is not None else factor_id,
            value=None,
            change_pct=None,
            market=factor.market if factor is not None else None,
            unit=factor.unit if factor is not None else None,
            stamp=DataStamp(
                source="global_market_indices",
                as_of=None,
                availability=DataAvailability.UNAVAILABLE,
                message="市场指数数据源未返回该指标",
            ),
        )

    @staticmethod
    def _missing_quote(
        item_id: str,
        market: MarketCode,
        message: str,
    ) -> ObservationValue:
        symbol = item_id.split(":", 1)[-1]
        return ObservationValue(
            id=item_id,
            name=symbol,
            value=None,
            change_pct=None,
            stamp=DataStamp(
                source=f"{market.value.lower()}_market",
                as_of=None,
                availability=DataAvailability.UNAVAILABLE,
                message=message,
            ),
        )
