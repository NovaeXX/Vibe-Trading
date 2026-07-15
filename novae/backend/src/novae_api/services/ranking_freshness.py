from datetime import datetime, timedelta

from novae_api.models.common import DataMeta, MarketPhase
from novae_api.services.trading_calendar import ChinaTradingCalendar


def ranking_needs_refresh(
    meta: DataMeta,
    *,
    now: datetime,
    intraday_max_age: timedelta | None = None,
    calendar: ChinaTradingCalendar | None = None,
) -> bool:
    if meta.as_of > now + timedelta(minutes=1):
        return True
    moment = (calendar or ChinaTradingCalendar()).inspect(now)
    expected_trade_date = (
        moment.previous_trade_date
        if moment.phase is MarketPhase.PRE_MARKET
        else moment.trade_date
    )
    if meta.trade_date < expected_trade_date:
        return True
    if (
        intraday_max_age is not None
        and moment.phase in (MarketPhase.INTRADAY, MarketPhase.LUNCH_BREAK)
        and now - meta.as_of > intraday_max_age
    ):
        return True
    return False
