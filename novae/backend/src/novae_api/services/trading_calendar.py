from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import exchange_calendars as exchange_calendars
from pydantic import field_validator

from novae_api.models.common import ContractModel, MarketPhase, require_timezone

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
OPEN_TIME = time(9, 30)
LUNCH_START = time(11, 30)
LUNCH_END = time(13, 0)
CLOSE_TIME = time(15, 0)


class TradingMoment(ContractModel):
    as_of: datetime
    phase: MarketPhase
    trade_date: date
    previous_trade_date: date
    next_trade_date: date

    _validate_as_of = field_validator("as_of")(require_timezone)


@dataclass(frozen=True, slots=True)
class AuctionSessionDates:
    """One consistent target/source-date set for the auction strategy."""

    target_trade_date: date
    source_trade_date: date
    prior_source_trade_date: date
    is_trading_session: bool


class ChinaTradingCalendar:
    def __init__(self, calendar=None) -> None:
        self._calendar = calendar or exchange_calendars.get_calendar("XSHG")

    def is_trading_day(self, day: date) -> bool:
        return bool(self._calendar.is_session(day.isoformat()))

    def previous_trade_date(self, day: date) -> date:
        """Return the trading session immediately before ``day``."""

        return self._calendar.previous_session(day.isoformat()).date()

    def next_trading_day(self, day: date) -> date:
        """Return the first exchange session after a calendar date."""
        if self.is_trading_day(day):
            return self._calendar.next_session(day.isoformat()).date()
        return self._calendar.date_to_session(
            day.isoformat(), direction="next"
        ).date()

    def inspect(self, as_of: datetime) -> TradingMoment:
        require_timezone(as_of)
        local_time = as_of.astimezone(SHANGHAI_TZ)
        local_date = local_time.date()
        is_session = self.is_trading_day(local_date)

        if is_session:
            trade_date = local_date
            previous_trade_date = self._calendar.previous_session(
                local_date.isoformat()
            ).date()
            next_trade_date = self._calendar.next_session(local_date.isoformat()).date()
            phase = self._phase_for_time(local_time.time())
        else:
            previous_session = self._calendar.date_to_session(
                local_date.isoformat(), direction="previous"
            )
            next_session = self._calendar.date_to_session(
                local_date.isoformat(), direction="next"
            )
            trade_date = previous_session.date()
            previous_trade_date = previous_session.date()
            next_trade_date = next_session.date()
            phase = MarketPhase.HOLIDAY

        return TradingMoment(
            as_of=local_time,
            phase=phase,
            trade_date=trade_date,
            previous_trade_date=previous_trade_date,
            next_trade_date=next_trade_date,
        )

    @staticmethod
    def _phase_for_time(local_time: time) -> MarketPhase:
        if local_time < OPEN_TIME:
            return MarketPhase.PRE_MARKET
        if OPEN_TIME <= local_time <= LUNCH_START:
            return MarketPhase.INTRADAY
        if LUNCH_START < local_time < LUNCH_END:
            return MarketPhase.LUNCH_BREAK
        if LUNCH_END <= local_time < CLOSE_TIME:
            return MarketPhase.INTRADAY
        return MarketPhase.AFTER_CLOSE


def resolve_auction_session_dates(
    calendar: ChinaTradingCalendar,
    as_of: datetime,
) -> AuctionSessionDates:
    """Resolve auction dates once so every stage reads the same persisted pool."""

    moment = calendar.inspect(as_of)
    if moment.phase is MarketPhase.HOLIDAY:
        target_trade_date = moment.next_trade_date
        source_trade_date = moment.trade_date
        is_trading_session = False
    elif moment.phase is MarketPhase.AFTER_CLOSE:
        target_trade_date = moment.next_trade_date
        source_trade_date = moment.trade_date
        is_trading_session = True
    else:
        target_trade_date = moment.trade_date
        source_trade_date = moment.previous_trade_date
        is_trading_session = True

    return AuctionSessionDates(
        target_trade_date=target_trade_date,
        source_trade_date=source_trade_date,
        prior_source_trade_date=calendar.previous_trade_date(source_trade_date),
        is_trading_session=is_trading_session,
    )
