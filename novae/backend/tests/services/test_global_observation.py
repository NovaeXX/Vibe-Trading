from datetime import datetime, timedelta, timezone

from novae_api.models.global_observation import (
    DataAvailability,
    DataStamp,
    ObservationValue,
)
from novae_api.models.instruments import InstrumentId, MarketCode
from novae_api.providers.global_market.base import instrument_key
from novae_api.services.global_observation import GlobalObservationService
from novae_api.services.industry_catalog import (
    AiCategoryDefinition,
    CatalogConstituent,
    IndustryCatalog,
    IndustryDefinition,
)
from novae_api.storage.cache import CacheStore
from novae_api.storage.database import Database


class MutableClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value

    def advance(self, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


def observation(
    item_id: str,
    name: str,
    value: float,
    change_pct: float,
    now: datetime,
    *,
    source: str,
) -> ObservationValue:
    return ObservationValue(
        id=item_id,
        name=name,
        value=value,
        change_pct=change_pct,
        stamp=DataStamp(
            source=source,
            as_of=now,
            availability=DataAvailability.LIVE,
            delay_minutes=0,
        ),
    )


class FakeMacroProvider:
    name = "macro-test"

    def __init__(self, clock: MutableClock) -> None:
        self.clock = clock
        self.calls = 0
        self.fail = False

    def snapshot(self, factor_ids):
        self.calls += 1
        if self.fail:
            return {
                factor_id: ObservationValue(
                    id=factor_id,
                    name=factor_id,
                    value=None,
                    change_pct=None,
                    stamp=DataStamp(
                        source=self.name,
                        as_of=None,
                        availability=DataAvailability.UNAVAILABLE,
                        message="test upstream unavailable",
                    ),
                )
                for factor_id in factor_ids
            }
        return {
            factor_id: observation(
                factor_id,
                factor_id,
                100 + index,
                0.5 + index,
                self.clock(),
                source=self.name,
            )
            for index, factor_id in enumerate(factor_ids)
        }


class FakeQuoteProvider:
    def __init__(self, market: MarketCode, clock: MutableClock) -> None:
        self.market = market
        self.clock = clock
        self.name = f"{market.value.lower()}-test"
        self.calls = 0
        self.fail = False

    def quotes(self, instruments):
        self.calls += 1
        values = {}
        for index, instrument in enumerate(instruments):
            key = instrument_key(instrument)
            if self.fail:
                values[key] = ObservationValue(
                    id=key,
                    name=instrument.symbol,
                    value=None,
                    change_pct=None,
                    stamp=DataStamp(
                        source=self.name,
                        as_of=None,
                        availability=DataAvailability.UNAVAILABLE,
                        message="test upstream unavailable",
                    ),
                )
            else:
                values[key] = observation(
                    key,
                    instrument.symbol,
                    20 + index,
                    1 + index / 10,
                    self.clock(),
                    source=self.name,
                )
        return values


def catalog() -> IndustryCatalog:
    constituents = tuple(
        CatalogConstituent(
            instrument=InstrumentId(market=market, symbol=f"{prefix}{index}"),
            name=f"{market.value}样本{index}",
            role="core",
        )
        for market, prefix in ((MarketCode.US, "US"), (MarketCode.A, "A"))
        for index in range(1, 5)
    )
    industry = IndustryDefinition(
        id="ai-compute",
        name="AI算力",
        constituents=constituents,
        official_indices={},
    )
    return IndustryCatalog(
        version="test",
        global_industries=(industry,),
        ai_categories=(
            AiCategoryDefinition(
                id="compute",
                name="算力芯片",
                industries=(industry,),
            ),
        ),
    )


def make_service(
    clock: MutableClock,
    *,
    persistent_cache: CacheStore | None = None,
):
    macro = FakeMacroProvider(clock)
    us = FakeQuoteProvider(MarketCode.US, clock)
    a_stock = FakeQuoteProvider(MarketCode.A, clock)
    service = GlobalObservationService(
        catalog=catalog(),
        macro_provider=macro,
        quote_providers={MarketCode.US: us, MarketCode.A: a_stock},
        persistent_cache=persistent_cache,
        now=clock,
        macro_ttl_seconds=300,
        quote_ttl_seconds={MarketCode.US: 30, MarketCode.A: 30},
        refresh_cooldown_seconds=5,
    )
    return service, macro, us, a_stock


def test_snapshot_aggregates_macro_global_and_ai_sections_and_uses_cache() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    service, macro, us, a_stock = make_service(clock)

    first = service.get_snapshot()
    second = service.get_snapshot()

    assert first.macro_factors
    assert first.global_industries[0].name == "AI算力"
    assert first.ai_categories[0].name == "算力芯片"
    assert first.ai_categories[0].industries[0].id == "ai-compute"
    assert first.global_industries == second.global_industries
    assert macro.calls == 1
    assert us.calls == 1
    assert a_stock.calls == 1


def test_manual_refresh_is_rate_limited_by_short_cooldown() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    service, macro, us, a_stock = make_service(clock)
    service.get_snapshot()

    clock.advance(1)
    service.get_snapshot(force_refresh=True)
    clock.advance(1)
    service.get_snapshot(force_refresh=True)

    assert macro.calls == 2
    assert us.calls == 2
    assert a_stock.calls == 2


def test_failed_refresh_uses_persisted_values_as_stale_instead_of_blank(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    persistent_cache = CacheStore(database)
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    first_service, _, _, _ = make_service(clock, persistent_cache=persistent_cache)
    first = first_service.get_snapshot()

    clock.advance(60)
    recovered_service, macro, us, a_stock = make_service(
        clock,
        persistent_cache=persistent_cache,
    )
    macro.fail = True
    us.fail = True
    a_stock.fail = True

    recovered = recovered_service.get_snapshot(force_refresh=True)

    assert recovered.macro_factors[0].value == first.macro_factors[0].value
    assert recovered.macro_factors[0].stamp.availability is DataAvailability.STALE
    assert recovered.global_industries[0].value == first.global_industries[0].value
    assert recovered.global_industries[0].stamp.availability is DataAvailability.STALE
    assert {warning.code for warning in recovered.warnings} == {"stale_cache_used"}


def test_industry_detail_is_available_after_snapshot_calculation() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    service, _, _, _ = make_service(clock)

    detail = service.get_industry("ai-compute")

    assert detail.summary.id == "ai-compute"
    assert len(detail.constituents) == 8

