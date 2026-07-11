from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from novae_api.models.common import MarketPhase
from novae_api.services.trading_calendar import ChinaTradingCalendar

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
