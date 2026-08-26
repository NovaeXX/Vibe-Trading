from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from novae_api.models.common import MarketPhase
from novae_api.services.trading_calendar import (
    ChinaTradingCalendar,
    resolve_auction_session_dates,
)

SHANGHAI = ZoneInfo("Asia/Shanghai")


@pytest.mark.parametrize(
    ("hour", "minute", "phase"),
    [
        (8, 30, MarketPhase.PRE_MARKET),
        (10, 0, MarketPhase.INTRADAY),
        (12, 0, MarketPhase.LUNCH_BREAK),
        (14, 0, MarketPhase.INTRADAY),
        (15, 1, MarketPhase.AFTER_CLOSE),
    ],
)
def test_trading_day_phase_changes_with_local_time(hour, minute, phase) -> None:
    calendar = ChinaTradingCalendar()

    moment = calendar.inspect(datetime(2026, 7, 13, hour, minute, tzinfo=SHANGHAI))

    assert moment.phase is phase
    assert moment.trade_date == date(2026, 7, 13)


def test_weekend_uses_previous_trading_day_close() -> None:
    calendar = ChinaTradingCalendar()

    moment = calendar.inspect(datetime(2026, 7, 11, 10, 0, tzinfo=SHANGHAI))

    assert moment.phase is MarketPhase.HOLIDAY
    assert moment.trade_date == date(2026, 7, 10)
    assert moment.next_trade_date == date(2026, 7, 13)


def test_exchange_holiday_is_not_treated_as_weekday_session() -> None:
    calendar = ChinaTradingCalendar()

    assert calendar.is_trading_day(date(2026, 2, 17)) is False


@pytest.mark.parametrize(
    ("moment", "target", "source"),
    [
        (datetime(2026, 8, 5, 8, 30, tzinfo=SHANGHAI), date(2026, 8, 5), date(2026, 8, 4)),
        (datetime(2026, 8, 5, 9, 15, tzinfo=SHANGHAI), date(2026, 8, 5), date(2026, 8, 4)),
        (datetime(2026, 8, 5, 9, 24, 59, tzinfo=SHANGHAI), date(2026, 8, 5), date(2026, 8, 4)),
        (datetime(2026, 8, 5, 9, 25, tzinfo=SHANGHAI), date(2026, 8, 5), date(2026, 8, 4)),
        (datetime(2026, 8, 5, 9, 30, tzinfo=SHANGHAI), date(2026, 8, 5), date(2026, 8, 4)),
        (datetime(2026, 8, 5, 12, 0, tzinfo=SHANGHAI), date(2026, 8, 5), date(2026, 8, 4)),
        (datetime(2026, 8, 5, 15, 0, tzinfo=SHANGHAI), date(2026, 8, 6), date(2026, 8, 5)),
        (datetime(2026, 8, 5, 15, 1, tzinfo=SHANGHAI), date(2026, 8, 6), date(2026, 8, 5)),
        (datetime(2026, 8, 8, 10, 0, tzinfo=SHANGHAI), date(2026, 8, 10), date(2026, 8, 7)),
    ],
)
def test_auction_session_dates_share_one_target_and_source_resolver(moment, target, source) -> None:
    session_dates = resolve_auction_session_dates(ChinaTradingCalendar(), moment)

    assert session_dates.target_trade_date == target
    assert session_dates.source_trade_date == source
