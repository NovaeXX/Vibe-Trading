from dataclasses import dataclass
from collections.abc import Callable, Iterable
from datetime import datetime, time, timedelta, timezone
from enum import Enum
from zoneinfo import ZoneInfo

from novae_api.providers.base import ProviderError
from novae_api.providers.news.base import NewsItem, NewsProvider
from novae_api.services.trading_calendar import ChinaTradingCalendar


SHANGHAI = ZoneInfo("Asia/Shanghai")


class NewsFreshness(str, Enum):
    FRESH = "fresh"
    STALE = "stale"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class NewsWindowSnapshot:
    start: datetime
    end: datetime
    latest_at: datetime | None
    freshness: NewsFreshness
    items: tuple[NewsItem, ...]
    source: str
    warnings: tuple[str, ...] = ()

    @property
    def blocking(self) -> bool:
        return self.freshness is not NewsFreshness.FRESH


class NewsWindowService:
    def __init__(
        self,
        *,
        provider: NewsProvider,
        calendar: ChinaTradingCalendar | None = None,
        stale_after: timedelta = timedelta(hours=2),
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if stale_after <= timedelta(0):
            raise ValueError("news stale_after must be positive")
        self._provider = provider
        self._calendar = calendar or ChinaTradingCalendar()
        self._stale_after = stale_after
        self._now = now or (lambda: datetime.now(timezone.utc))

    def translate_missing(self, news_ids: Iterable[str]) -> tuple[str, ...]:
        unique_ids = tuple(dict.fromkeys(
            value.strip() for value in news_ids if value.strip()
        ))
        if not unique_ids:
            return ()
        translator = getattr(self._provider, "ensure_translated", None)
        if not callable(translator):
            return ("NOVAE NEWS 当前不支持按事件补译",)
        return tuple(translator(unique_ids))

    def load(self, *, as_of: datetime | None = None) -> NewsWindowSnapshot:
        current = as_of or self._now()
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("news window as_of must include timezone")
        current = current.astimezone(SHANGHAI)
        moment = self._calendar.inspect(current)
        start = datetime.combine(
            moment.previous_trade_date,
            time(15, 0),
            tzinfo=SHANGHAI,
        )
        try:
            result = self._provider.fetch_window(start, current)
        except ProviderError as error:
            return NewsWindowSnapshot(
                start=start,
                end=current,
                latest_at=None,
                freshness=NewsFreshness.UNAVAILABLE,
                items=(),
                source="novae-news",
                warnings=(f"NOVAE NEWS 暂时不可用: {error}",),
            )

        items = tuple(result.data)
        latest_at = max(
            (item.published_at for item in items),
            default=None,
        )
        freshness = (
            NewsFreshness.FRESH
            if latest_at is not None
            and current.astimezone(timezone.utc) - latest_at <= self._stale_after
            else NewsFreshness.STALE
        )
        warnings = list(result.warnings)
        if latest_at is None:
            warnings.append("日报时间窗口内没有新闻")
        elif freshness is NewsFreshness.STALE:
            warnings.append("新闻截止时间超过新鲜度阈值")
        return NewsWindowSnapshot(
            start=start,
            end=current,
            latest_at=latest_at,
            freshness=freshness,
            items=items,
            source=result.source,
            warnings=tuple(dict.fromkeys(warnings)),
        )
