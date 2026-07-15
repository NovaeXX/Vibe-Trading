from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from novae_api.models.common import CacheState, DataMeta, MarketPhase
from novae_api.services.ranking_freshness import ranking_needs_refresh


SHANGHAI = ZoneInfo("Asia/Shanghai")


def make_meta(*, as_of: datetime, trade_date: date) -> DataMeta:
    return DataMeta(
        source="test",
        as_of=as_of,
        trade_date=trade_date,
        market_phase=MarketPhase.AFTER_CLOSE,
        cache_state=CacheState.FRESH,
    )


def test_premarket_accepts_the_previous_trading_day_close() -> None:
    now = datetime(2026, 7, 15, 8, 30, tzinfo=SHANGHAI)
    meta = make_meta(
        as_of=datetime(2026, 7, 14, 15, 0, tzinfo=SHANGHAI),
        trade_date=date(2026, 7, 14),
    )

    assert ranking_needs_refresh(meta, now=now) is False


def test_intraday_marks_an_old_overlay_stale_but_keeps_recent_data() -> None:
    now = datetime(2026, 7, 15, 10, 0, tzinfo=SHANGHAI)
    old_meta = make_meta(
        as_of=datetime(2026, 7, 15, 9, 30, tzinfo=SHANGHAI),
        trade_date=date(2026, 7, 15),
    )
    recent_meta = make_meta(
        as_of=datetime(2026, 7, 15, 9, 50, tzinfo=SHANGHAI),
        trade_date=date(2026, 7, 15),
    )

    assert ranking_needs_refresh(
        old_meta,
        now=now,
        intraday_max_age=timedelta(minutes=15),
    ) is True
    assert ranking_needs_refresh(
        recent_meta,
        now=now,
        intraday_max_age=timedelta(minutes=15),
    ) is False


def test_future_cache_timestamp_is_rebuilt() -> None:
    now = datetime(2026, 7, 15, 11, 30, tzinfo=SHANGHAI)
    meta = make_meta(
        as_of=datetime(2026, 7, 15, 15, 0, tzinfo=SHANGHAI),
        trade_date=date(2026, 7, 15),
    )

    assert ranking_needs_refresh(meta, now=now) is True
