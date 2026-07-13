from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from novae_api.providers.base import ProviderResult, SourceUnavailable
from novae_api.providers.news.base import NewsItem
from novae_api.services.news_window import NewsFreshness, NewsWindowService


SHANGHAI = ZoneInfo("Asia/Shanghai")
UTC = ZoneInfo("UTC")


class RecordingNewsProvider:
    def __init__(self, items: list[NewsItem]) -> None:
        self.items = items
        self.calls: list[tuple[datetime, datetime]] = []

    def fetch_window(
        self,
        start: datetime,
        end: datetime,
    ) -> ProviderResult[list[NewsItem]]:
        self.calls.append((start, end))
        return ProviderResult(
            source="novae-news",
            as_of=max((item.published_at for item in self.items), default=end),
            data=self.items,
        )


class FailingNewsProvider:
    def fetch_window(self, start: datetime, end: datetime):
        raise SourceUnavailable("news service offline")


def make_item(published_at: datetime) -> NewsItem:
    return NewsItem(
        id="news-1",
        title="市场消息",
        content="A股相关市场消息。",
        published_at=published_at,
        important=False,
    )


def test_news_window_starts_at_previous_session_close_on_monday() -> None:
    now = datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI)
    provider = RecordingNewsProvider([make_item(now.astimezone(UTC) - timedelta(minutes=5))])

    snapshot = NewsWindowService(provider=provider).load(as_of=now)

    assert provider.calls == [
        (datetime(2026, 7, 10, 15, 0, tzinfo=SHANGHAI), now)
    ]
    assert snapshot.freshness is NewsFreshness.FRESH
    assert snapshot.start == datetime(2026, 7, 10, 15, 0, tzinfo=SHANGHAI)
    assert snapshot.end == now


def test_news_window_marks_old_or_unavailable_news_without_faking_freshness() -> None:
    now = datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI)
    old_provider = RecordingNewsProvider(
        [make_item(now.astimezone(UTC) - timedelta(hours=3))]
    )

    stale = NewsWindowService(
        provider=old_provider,
        stale_after=timedelta(hours=2),
    ).load(as_of=now)
    unavailable = NewsWindowService(provider=FailingNewsProvider()).load(as_of=now)

    assert stale.freshness is NewsFreshness.STALE
    assert stale.latest_at == now.astimezone(UTC) - timedelta(hours=3)
    assert unavailable.freshness is NewsFreshness.UNAVAILABLE
    assert unavailable.items == ()
    assert unavailable.warnings == ("NOVAE NEWS 暂时不可用: news service offline",)
