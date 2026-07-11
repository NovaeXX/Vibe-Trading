from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import time
from zoneinfo import ZoneInfo

from novae_api.models.common import CacheState, MarketPhase
from novae_api.models.market import (
    BoardKind,
    BoardSnapshot,
    DataMode,
    MarketSentiment,
    SectionState,
    Quote,
)
from novae_api.providers.base import ProviderResult, SourceUnavailable
from novae_api.services.market_overview import MarketOverviewService
from novae_api.services.trading_calendar import ChinaTradingCalendar
from novae_api.storage.cache import CacheStore
from novae_api.storage.database import Database

SHANGHAI = ZoneInfo("Asia/Shanghai")


class MutableClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value

    def advance(self, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


class StaticQuoteProvider:
    def __init__(self, clock: MutableClock) -> None:
        self.clock = clock
        self.calls = 0
        self.fail = False
        self.delay = 0.0

    def fetch_quotes(self, symbols):
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise SourceUnavailable("quote source unavailable")
        symbol = symbols[0]
        quote = Quote(
            code=symbol.code,
            exchange=symbol.exchange.value,
            name="上证指数",
            price=3996.16,
            pct=-1.0,
            timestamp=self.clock(),
        )
        return ProviderResult(
            source="tencent",
            as_of=self.clock(),
            data={symbol.qualified: quote},
        )


class StaticMarketProvider:
    def __init__(self, clock: MutableClock) -> None:
        self.clock = clock
        self.board_calls = []
        self.sentiment_calls = 0
        self.fail_board_kinds = set()
        self.fail_sentiment = False

    def fetch_boards(self, kind: BoardKind, *, limit: int):
        self.board_calls.append(kind)
        if kind in self.fail_board_kinds:
            raise SourceUnavailable(f"{kind.value} unavailable")
        return ProviderResult(
            source="eastmoney",
            as_of=self.clock(),
            data=[
                BoardSnapshot(
                    rank=1,
                    kind=kind,
                    code="BK001",
                    name="半导体" if kind is BoardKind.INDUSTRY else "人工智能",
                    pct=2.3,
                    up_count=45,
                    down_count=8,
                    leader="中芯国际",
                    leader_pct=6.2,
                )
            ],
        )

    def fetch_sentiment(self, trade_date: date):
        self.sentiment_calls += 1
        if self.fail_sentiment:
            raise SourceUnavailable("sentiment unavailable")
        return ProviderResult(
            source="eastmoney",
            as_of=self.clock(),
            data=MarketSentiment(
                trade_date=trade_date,
                limit_up_count=48,
                broken_limit_count=12,
                limit_down_count=6,
                break_rate=20.0,
                max_streak=5,
                streak_ladder={2: 8, 3: 4, 5: 1},
            ),
        )


def make_service(clock: MutableClock, persistent_cache: CacheStore | None = None):
    quotes = StaticQuoteProvider(clock)
    market = StaticMarketProvider(clock)
    service = MarketOverviewService(
        quote_provider=quotes,
        market_provider=market,
        calendar=ChinaTradingCalendar(),
        persistent_cache=persistent_cache,
        now=clock,
        light_ttl_seconds=30,
        heavy_ttl_seconds=120,
    )
    return service, quotes, market


def test_partial_provider_failure_keeps_other_sections_available() -> None:
    clock = MutableClock(datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI))
    service, _, market = make_service(clock)
    market.fail_board_kinds.add(BoardKind.CONCEPT)

    overview = service.get_overview()

    assert overview.data_mode is DataMode.LIVE
    assert overview.indices[0].name == "上证指数"
    assert overview.industries[0].name == "半导体"
    assert overview.concepts == []
    assert overview.sentiment.limit_up_count == 48
    assert overview.sections["concepts"] is SectionState.UNAVAILABLE
    assert overview.meta.cache_state is CacheState.STALE
    assert any("concept" in warning for warning in overview.meta.warnings)


def test_pre_market_uses_previous_trading_day_close_metadata() -> None:
    clock = MutableClock(datetime(2026, 7, 13, 8, 30, tzinfo=SHANGHAI))
    service, _, _ = make_service(clock)

    overview = service.get_overview()

    assert overview.meta.market_phase is MarketPhase.PRE_MARKET
    assert overview.data_mode is DataMode.PREVIOUS_CLOSE
    assert overview.meta.trade_date == date(2026, 7, 10)


def test_light_and_heavy_sections_use_independent_ttls() -> None:
    clock = MutableClock(datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI))
    service, quotes, market = make_service(clock)

    service.get_overview()
    cached = service.get_overview()

    assert quotes.calls == 1
    assert len(market.board_calls) == 2
    assert market.sentiment_calls == 1
    assert all(state is SectionState.CACHED for state in cached.sections.values())

    clock.advance(31)
    mixed = service.get_overview()

    assert quotes.calls == 2
    assert len(market.board_calls) == 2
    assert market.sentiment_calls == 1
    assert mixed.sections["indices"] is SectionState.FRESH
    assert mixed.sections["industries"] is SectionState.CACHED

    service.get_overview(force_refresh=True)
    assert quotes.calls == 3
    assert len(market.board_calls) == 4
    assert market.sentiment_calls == 2


def test_refresh_failure_keeps_last_success_as_stale_data() -> None:
    clock = MutableClock(datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI))
    service, quotes, _ = make_service(clock)
    first = service.get_overview()
    quotes.fail = True
    clock.advance(1)

    refreshed = service.get_overview(force_refresh=True)

    assert refreshed.indices == first.indices
    assert refreshed.sections["indices"] is SectionState.STALE
    assert refreshed.meta.cache_state is CacheState.STALE
    assert any("quote source unavailable" in warning for warning in refreshed.meta.warnings)


def test_concurrent_initial_requests_share_one_refresh() -> None:
    clock = MutableClock(datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI))
    service, quotes, market = make_service(clock)
    quotes.delay = 0.05

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(lambda _: service.get_overview(), range(2)))

    assert quotes.calls == 1
    assert len(market.board_calls) == 2
    assert market.sentiment_calls == 1
    assert responses[0].indices == responses[1].indices


def test_persistent_cache_survives_restart_and_source_failure(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    persistent_cache = CacheStore(database)
    clock = MutableClock(datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI))
    first_service, _, _ = make_service(clock, persistent_cache)
    first = first_service.get_overview()

    clock.advance(121)
    second_service, quotes, market = make_service(clock, persistent_cache)
    quotes.fail = True
    market.fail_board_kinds = {BoardKind.INDUSTRY, BoardKind.CONCEPT}
    market.fail_sentiment = True

    recovered = second_service.get_overview(force_refresh=True)

    assert recovered.indices == first.indices
    assert recovered.industries == first.industries
    assert recovered.concepts == first.concepts
    assert recovered.sentiment == first.sentiment
    assert all(state is SectionState.STALE for state in recovered.sections.values())
