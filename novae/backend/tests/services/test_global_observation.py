from datetime import datetime, timedelta, timezone
from time import monotonic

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


class QueuedBackgroundSubmitter:
    def __init__(self) -> None:
        self.tasks = []

    def __call__(self, task) -> None:
        self.tasks.append(task)

    def run_next(self) -> None:
        task = self.tasks.pop(0)
        task()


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
        self.missing_change = False
        self.advance_after_call = 0
        self.requested_symbols: list[str] = []

    def quotes(self, instruments):
        self.calls += 1
        self.requested_symbols = [instrument.symbol for instrument in instruments]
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
                current = observation(
                    key,
                    instrument.symbol,
                    20 + index,
                    1 + index / 10,
                    self.clock(),
                    source=self.name,
                )
                if self.missing_change:
                    current = current.model_copy(update={"change_pct": None})
                values[key] = current
        if self.advance_after_call:
            self.clock.advance(self.advance_after_call)
        return values


class FakeMarketIndexProvider:
    name = "index-test"

    def __init__(self, clock: MutableClock) -> None:
        self.clock = clock
        self.calls = 0

    def snapshot(self, factor_ids):
        self.calls += 1
        return {
            factor_id: ObservationValue(
                id=factor_id,
                name="上证指数",
                value=3510.2,
                change_pct=0.8,
                market=MarketCode.A,
                stamp=DataStamp(
                    source=self.name,
                    as_of=self.clock(),
                    availability=DataAvailability.LIVE,
                    delay_minutes=0,
                ),
            )
            for factor_id in factor_ids
        }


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
    background_submit=None,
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
        background_submit=background_submit,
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
    assert first.ai_chain_index is not None
    assert first.ai_chain_index.value is not None
    assert {item.market for item in first.global_industries[0].market_summaries} == {
        MarketCode.US,
        MarketCode.A,
    }
    assert first.global_industries == second.global_industries
    assert macro.calls == 1
    assert us.calls == 1
    assert a_stock.calls == 1


def test_snapshot_appends_market_indices_without_changing_macro_cache() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    macro = FakeMacroProvider(clock)
    indices = FakeMarketIndexProvider(clock)
    background = QueuedBackgroundSubmitter()
    service = GlobalObservationService(
        catalog=catalog(),
        macro_provider=macro,
        market_index_provider=indices,
        market_index_factor_ids=("shanghai",),
        quote_providers={
            MarketCode.US: FakeQuoteProvider(MarketCode.US, clock),
            MarketCode.A: FakeQuoteProvider(MarketCode.A, clock),
        },
        now=clock,
        macro_ttl_seconds=300,
        market_index_ttl_seconds=30,
        background_submit=background,
    )

    first = service.get_snapshot()
    clock.advance(31)
    second = service.get_snapshot()

    assert first.macro_factors[-1].id == "shanghai"
    assert first.macro_factors[-1].market is MarketCode.A
    assert second.macro_factors[-1].value == 3510.2
    assert macro.calls == 1
    assert indices.calls == 1
    assert len(background.tasks) == 1

    background.run_next()

    assert indices.calls == 2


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


def test_expired_persisted_snapshot_returns_immediately_and_refreshes_once(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    persistent_cache = CacheStore(database)
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    first_service, _, _, _ = make_service(clock, persistent_cache=persistent_cache)
    first_service.get_snapshot()

    clock.advance(301)
    background = QueuedBackgroundSubmitter()
    restarted, macro, us, a_stock = make_service(
        clock,
        persistent_cache=persistent_cache,
        background_submit=background,
    )

    started = monotonic()
    stale = restarted.get_snapshot()
    elapsed = monotonic() - started
    restarted.get_snapshot()

    assert elapsed < 0.5
    assert stale.global_industries[0].value is not None
    assert stale.global_industries[0].stamp.availability is DataAvailability.STALE
    assert "stale_cache_served" in {warning.code for warning in stale.warnings}
    assert macro.calls == 0
    assert us.calls == 0
    assert a_stock.calls == 0
    assert len(background.tasks) == 1

    background.run_next()
    refreshed = restarted.get_snapshot()

    assert macro.calls == 1
    assert us.calls == 1
    assert a_stock.calls == 1
    assert refreshed.global_industries[0].stamp.availability is DataAvailability.LIVE
    assert "stale_cache_served" not in {warning.code for warning in refreshed.warnings}


def test_industry_detail_is_available_after_snapshot_calculation() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    service, _, _, _ = make_service(clock)

    detail = service.get_industry("ai-compute")

    assert detail.summary.id == "ai-compute"
    assert len(detail.constituents) == 8


def test_quote_without_change_does_not_replace_last_complete_value() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    service, _, us, a_stock = make_service(clock)
    first = service.get_snapshot()

    clock.advance(31)
    us.missing_change = True
    a_stock.missing_change = True
    recovered = service.get_snapshot(force_refresh=True)
    detail = service.get_industry("ai-compute", category="全球产业")

    assert recovered.global_industries[0].value == first.global_industries[0].value
    assert recovered.global_industries[0].stamp.availability is DataAvailability.STALE
    assert all(item.change_pct is not None for item in detail.constituents)
    assert all(item.stamp.availability is DataAvailability.STALE for item in detail.constituents)
    assert {warning.code for warning in recovered.warnings} == {"stale_cache_used"}


def test_cached_degradation_warning_remains_visible_in_memory_and_after_restart(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    persistent_cache = CacheStore(database)
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    service, macro, us, a_stock = make_service(clock, persistent_cache=persistent_cache)
    service.get_snapshot()

    clock.advance(60)
    macro.fail = True
    us.fail = True
    a_stock.fail = True
    failed = service.get_snapshot(force_refresh=True)
    cached = service.get_snapshot()
    restarted, restarted_macro, restarted_us, restarted_a = make_service(
        clock,
        persistent_cache=persistent_cache,
    )
    restarted_macro.fail = True
    restarted_us.fail = True
    restarted_a.fail = True
    restored = restarted.get_snapshot()

    assert {warning.code for warning in failed.warnings} == {"stale_cache_used"}
    assert {warning.code for warning in cached.warnings} == {"stale_cache_used"}
    assert {warning.code for warning in restored.warnings} == {"stale_cache_used"}
    assert restarted_macro.calls == 0
    assert restarted_us.calls == 0
    assert restarted_a.calls == 0


def test_cache_ttl_starts_when_slow_provider_finishes() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    service, _, us, _ = make_service(clock)
    us.advance_after_call = 31

    service.get_snapshot()
    service.get_snapshot()

    assert us.calls == 1


def test_unknown_industry_is_rejected_before_any_upstream_request() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    service, macro, us, a_stock = make_service(clock)

    try:
        service.get_industry("missing")
    except KeyError:
        pass
    else:
        raise AssertionError("unknown industry should raise KeyError")

    assert macro.calls == 0
    assert us.calls == 0
    assert a_stock.calls == 0


def test_industry_detail_uses_requested_global_or_ai_context() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    service, _, _, _ = make_service(clock)

    global_detail = service.get_industry("ai-compute", category="全球产业")
    ai_detail = service.get_industry("ai-compute", category="算力芯片")

    assert global_detail.summary.category == "全球产业"
    assert ai_detail.summary.category == "算力芯片"


def test_official_index_symbol_is_requested_and_preferred() -> None:
    clock = MutableClock(datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc))
    base_catalog = catalog()
    industry = IndustryDefinition(
        id="ai-compute",
        name="AI算力",
        constituents=base_catalog.global_industries[0].constituents,
        official_indices={MarketCode.US: "USINDEX"},
    )
    official_catalog = IndustryCatalog(
        version="official-test",
        global_industries=(industry,),
        ai_categories=(
            AiCategoryDefinition(id="compute", name="算力芯片", industries=(industry,)),
        ),
    )
    macro = FakeMacroProvider(clock)
    us = FakeQuoteProvider(MarketCode.US, clock)
    a_stock = FakeQuoteProvider(MarketCode.A, clock)
    service = GlobalObservationService(
        catalog=official_catalog,
        macro_provider=macro,
        quote_providers={MarketCode.US: us, MarketCode.A: a_stock},
        now=clock,
    )

    snapshot = service.get_snapshot()

    assert "USINDEX" in us.requested_symbols
    assert snapshot.global_industries[0].method == "official"
