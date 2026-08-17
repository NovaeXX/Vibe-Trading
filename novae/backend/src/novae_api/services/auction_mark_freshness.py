from datetime import datetime, time

from novae_api.models.auction import AuctionSimulatedTrade, AuctionTradeState
from novae_api.models.common import MarketPhase, require_timezone
from novae_api.services.trading_calendar import ChinaTradingCalendar, SHANGHAI_TZ


INTRADAY_MAX_AGE_SECONDS = 120
MIDDAY_MARK_START = time(11, 25)
MIDDAY_MARK_END = time(11, 30)
CLOSING_MARK_START = time(14, 55)


def is_auction_mark_fresh(
    timestamp: datetime | None,
    *,
    as_of: datetime,
    calendar: ChinaTradingCalendar,
) -> bool:
    """Validate a quote or persisted mark against the active market session."""

    if timestamp is None:
        return False
    require_timezone(timestamp)
    require_timezone(as_of)

    local_mark = timestamp.astimezone(SHANGHAI_TZ)
    local_now = as_of.astimezone(SHANGHAI_TZ)
    if local_mark > local_now:
        return False

    market = calendar.inspect(local_now)
    if market.phase is MarketPhase.LUNCH_BREAK:
        return (
            local_mark.date() == market.trade_date
            and MIDDAY_MARK_START <= local_mark.time() <= MIDDAY_MARK_END
        )
    if market.phase is MarketPhase.PRE_MARKET:
        closing_session = market.previous_trade_date
    elif market.phase in {MarketPhase.AFTER_CLOSE, MarketPhase.HOLIDAY}:
        closing_session = market.trade_date
    else:
        age_seconds = (local_now - local_mark).total_seconds()
        return (
            local_mark.date() == market.trade_date
            and 0 <= age_seconds <= INTRADAY_MAX_AGE_SECONDS
        )

    return (
        local_mark.date() == closing_session
        and local_mark.time() >= CLOSING_MARK_START
    )

def sanitize_auction_trade_mark(
    trade: AuctionSimulatedTrade,
    *,
    as_of: datetime,
    calendar: ChinaTradingCalendar,
) -> AuctionSimulatedTrade:
    """Hide an incomplete or stale current valuation on an open trade."""

    if trade.state is AuctionTradeState.CLOSED:
        return trade
    if (
        trade.mark_price is not None
        and trade.mark_return_pct is not None
        and is_auction_mark_fresh(
            trade.mark_timestamp,
            as_of=as_of,
            calendar=calendar,
        )
    ):
        return trade
    return trade.model_copy(
        update={
            "mark_price": None,
            "mark_return_pct": None,
            "mark_timestamp": None,
        }
    )