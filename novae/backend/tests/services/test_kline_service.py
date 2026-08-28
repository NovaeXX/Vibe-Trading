from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from novae_api.models.market import (
    KlineBar,
    KlineInterval,
    KlineSignal,
    KlineSignalKind,
    KlineSignalPosition,
)
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderResult
from novae_api.services.kline_service import KlineService

SHANGHAI = ZoneInfo("Asia/Shanghai")


def bar(day: int, hour: int, minute: int, price: float) -> KlineBar:
    return KlineBar(
        timestamp=datetime(2026, 7, day, hour, minute, tzinfo=SHANGHAI),
        open=price,
        high=price + 0.1,
        low=price - 0.1,
        close=price,
        volume=100,
        amount=1_000,
    )


ALL_BARS = [
    bar(10, 14, 59, 9.9),
    bar(10, 15, 0, 10.0),
    bar(13, 9, 30, 10.1),
    bar(13, 10, 0, 10.2),
    bar(13, 14, 0, 10.3),
    bar(13, 15, 0, 10.4),
]


class RecordingMinuteProvider:
    name = "mootdx"

    def __init__(self, rows: list[KlineBar] | None = None) -> None:
        self.calls = []
        self.rows = list(rows) if rows is not None else list(ALL_BARS)

    def fetch_many(self, symbols, *, limit: int):
        self.calls.append(([symbol.qualified for symbol in symbols], limit))
        return ProviderResult(
            source=self.name,
            as_of=self.rows[-1].timestamp,
            data={symbol.qualified: list(self.rows) for symbol in symbols},
        )


class EmptyDailyProvider:
    def fetch_daily(self, symbol, *, limit: int):
        raise AssertionError("minute tests must not call daily provider")


@pytest.mark.parametrize(
    ("now", "expected_date", "expected_last_time"),
    [
        (
            datetime(2026, 7, 13, 8, 30, tzinfo=SHANGHAI),
            date(2026, 7, 10),
            (15, 0),
        ),
        (
            datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI),
            date(2026, 7, 13),
            (10, 0),
        ),
        (
            datetime(2026, 7, 13, 15, 1, tzinfo=SHANGHAI),
            date(2026, 7, 13),
            (15, 0),
        ),
    ],
)
def test_minute_kline_respects_market_phase_cutoff(
    now,
    expected_date,
    expected_last_time,
) -> None:
    service = KlineService(
        minute_provider=RecordingMinuteProvider(),
        daily_provider=EmptyDailyProvider(),
        now=lambda: now,
        ttl_seconds=0,
    )

    result = service.get_kline(
        normalize_symbol("600519"),
        interval=KlineInterval.MINUTE_1,
        limit=240,
    )

    assert {item.timestamp.date() for item in result.bars} == {expected_date}
    last = result.bars[-1].timestamp
    assert (last.hour, last.minute) == expected_last_time


def test_sparklines_fetch_visible_symbols_with_one_provider_call() -> None:
    provider = RecordingMinuteProvider()
    service = KlineService(
        minute_provider=provider,
        daily_provider=EmptyDailyProvider(),
        now=lambda: datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI),
    )

    result = service.get_sparklines(
        [normalize_symbol("600519"), normalize_symbol("000001")]
    )

    assert len(provider.calls) == 1
    assert [series.code for series in result.series] == ["600519", "000001"]
    assert all(series.points[-1].timestamp.hour == 10 for series in result.series)


class StaticDailyProvider:
    def fetch_daily(self, symbol, *, limit: int):
        rows = [
            bar(1 + index, 15, 0, 10 + index * 0.01)
            for index in range(20)
        ]
        return ProviderResult(source="daily", as_of=rows[-1].timestamp, data=rows)


def test_daily_kline_includes_static_signals_but_minute_contract_stays_empty() -> None:
    signal = KlineSignal(
        timestamp=ALL_BARS[-1].timestamp,
        kind=KlineSignalKind.BULL_CONFIRMED,
        price=10.4,
        position=KlineSignalPosition.BELOW,
    )
    service = KlineService(
        minute_provider=RecordingMinuteProvider(),
        daily_provider=StaticDailyProvider(),
        signal_detector=lambda rows: [signal],
        now=lambda: datetime(2026, 7, 13, 16, 0, tzinfo=SHANGHAI),
    )

    daily = service.get_kline(
        normalize_symbol("600519"),
        interval=KlineInterval.DAY_1,
        limit=20,
    )
    minute = service.get_kline(
        normalize_symbol("600519"),
        interval=KlineInterval.MINUTE_1,
        limit=20,
    )

    assert daily.signals == [signal]
    assert minute.signals == []

def test_after_close_signals_use_the_same_visible_bar_window() -> None:
    detected: list[list[KlineBar]] = []

    class LimitAwareDailyProvider:
        def fetch_daily(self, symbol, *, limit: int):
            rows = [bar(1 + index, 15, 0, 10 + index * 0.01) for index in range(limit)]
            return ProviderResult(source="daily", as_of=rows[-1].timestamp, data=rows)

    service = KlineService(
        minute_provider=RecordingMinuteProvider(),
        daily_provider=LimitAwareDailyProvider(),
        signal_detector=lambda rows: detected.append(rows) or [],
        now=lambda: datetime(2026, 7, 31, 16, 0, tzinfo=SHANGHAI),
    )

    result = service.get_kline(
        normalize_symbol("600519"),
        interval=KlineInterval.DAY_1,
        limit=20,
    )

    assert len(result.bars) == 20
    assert len(detected[0]) == 20
    assert detected[0][0].timestamp == result.bars[0].timestamp


def test_intraday_daily_chart_filters_signals_outside_the_visible_window() -> None:
    def detect(rows: list[KlineBar]) -> list[KlineSignal]:
        return [
            KlineSignal(
                timestamp=rows[0].timestamp,
                kind=KlineSignalKind.TREND_STABILIZING,
                price=rows[0].close,
                position=KlineSignalPosition.BELOW,
            )
        ]

    service = KlineService(
        minute_provider=RecordingMinuteProvider(),
        daily_provider=StaticDailyProvider(),
        signal_detector=detect,
        now=lambda: datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI),
    )

    result = service.get_kline(
        normalize_symbol("600519"),
        interval=KlineInterval.DAY_1,
        limit=5,
    )

    assert result.bars[0].timestamp.date() == date(2026, 7, 9)
    assert result.signals == []


def test_intraday_daily_chart_only_builds_signals_from_completed_sessions() -> None:
    detected: list[list[KlineBar]] = []

    def record(rows: list[KlineBar]) -> list[KlineSignal]:
        detected.append(rows)
        return []

    service = KlineService(
        minute_provider=RecordingMinuteProvider(),
        daily_provider=StaticDailyProvider(),
        signal_detector=record,
        now=lambda: datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI),
    )

    result = service.get_kline(
        normalize_symbol("600519"),
        interval=KlineInterval.DAY_1,
        limit=20,
    )

    assert result.bars[-1].timestamp.date() == date(2026, 7, 13)
    assert detected[0][-1].timestamp.date() == date(2026, 7, 10)


def test_weekly_and_multiminute_periods_aggregate_without_losing_ohlcv() -> None:
    current_session_minutes = [
        bar(31, 9, 30, 10.0),
        bar(31, 9, 45, 10.1),
        bar(31, 10, 0, 10.2),
    ]
    service = KlineService(
        minute_provider=RecordingMinuteProvider(current_session_minutes),
        daily_provider=StaticDailyProvider(),
        now=lambda: datetime(2026, 7, 31, 16, 0, tzinfo=SHANGHAI),
    )

    weekly = service.get_kline(
        normalize_symbol("600519"),
        interval=KlineInterval.WEEK_1,
        limit=20,
    )
    minute_30 = service.get_kline(
        normalize_symbol("600519"),
        interval=KlineInterval.MINUTE_30,
        limit=20,
    )

    assert weekly.bars
    assert sum(bar.volume for bar in weekly.bars) == 2_000
    assert weekly.signals == []
    assert minute_30.bars
    assert sum(row.volume for row in minute_30.bars) == 300
    assert minute_30.interval is KlineInterval.MINUTE_30
