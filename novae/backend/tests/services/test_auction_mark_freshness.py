from datetime import datetime
from zoneinfo import ZoneInfo

from novae_api.services.auction_mark_freshness import is_auction_mark_fresh
from novae_api.services.trading_calendar import ChinaTradingCalendar


SHANGHAI = ZoneInfo("Asia/Shanghai")


def _at(day: int, hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 8, day, hour, minute, second, tzinfo=SHANGHAI)


def test_intraday_mark_must_be_within_120_seconds() -> None:
    calendar = ChinaTradingCalendar()

    assert is_auction_mark_fresh(
        _at(3, 9, 58), as_of=_at(3, 10, 0), calendar=calendar
    )
    assert not is_auction_mark_fresh(
        _at(3, 9, 57, 59), as_of=_at(3, 10, 0), calendar=calendar
    )


def test_lunch_break_accepts_only_the_midday_closing_window_until_reopen() -> None:
    calendar = ChinaTradingCalendar()

    assert is_auction_mark_fresh(
        _at(3, 11, 25), as_of=_at(3, 12, 59, 59), calendar=calendar
    )
    assert is_auction_mark_fresh(
        _at(3, 11, 30), as_of=_at(3, 12, 0), calendar=calendar
    )
    assert not is_auction_mark_fresh(
        _at(3, 11, 24, 59), as_of=_at(3, 12, 0), calendar=calendar
    )
    assert not is_auction_mark_fresh(
        _at(3, 11, 30), as_of=_at(3, 13, 0), calendar=calendar
    )


def test_after_close_only_accepts_same_session_closing_marks() -> None:
    calendar = ChinaTradingCalendar()

    assert is_auction_mark_fresh(
        _at(3, 14, 55), as_of=_at(3, 18, 0), calendar=calendar
    )
    assert not is_auction_mark_fresh(
        _at(3, 10, 0), as_of=_at(3, 18, 0), calendar=calendar
    )


def test_pre_market_accepts_previous_session_close_but_not_morning_snapshot() -> None:
    calendar = ChinaTradingCalendar()

    assert is_auction_mark_fresh(
        _at(3, 14, 55), as_of=_at(4, 9, 0), calendar=calendar
    )
    assert not is_auction_mark_fresh(
        _at(3, 10, 0), as_of=_at(4, 9, 0), calendar=calendar
    )