from datetime import datetime, timedelta, timezone

from novae_api.models.collector import CollectorBatch, SourceProvenance
from novae_api.providers.base import ProviderResult
from novae_api.providers.news.base import NewsItem
from novae_api.providers.news.plugin_first import PluginFirstNewsProvider


NOW = datetime(2026, 8, 28, 2, 0, tzinfo=timezone.utc)


class Batches:
    def __init__(self, batch) -> None:
        self.batch = batch

    def recent(self, dataset, *, limit):
        return [self.batch]


class Fallback:
    def fetch_window(self, start, end):
        item = NewsItem(
            id="fallback-1", title="灾备新闻", content="灾备内容",
            published_at=NOW - timedelta(minutes=2), important=False,
        )
        return ProviderResult(source="cloud-news", as_of=NOW, data=[item])

    def ensure_translated(self, news_ids):
        return ()


def test_plugin_news_is_primary_and_cloud_news_remains_as_disaster_fill() -> None:
    batch = CollectorBatch(
        batchId="32345678-1234-4234-8234-123456789001",
        collectorId="novae-windows-1",
        dataset="news",
        capturedAt=NOW,
        pluginVersion="0.2.5",
        provenance=SourceProvenance(
            source="tonghuasun_plugin", sourceTimestamp=NOW,
            receivedAt=NOW, freshness="fresh", traceId="trace-news",
        ),
        items=[{
            "id": "ths-1",
            "title": "同花顺新闻",
            "values": {"content": "同花顺内容", "important": True},
            "timestampUtc": NOW.isoformat(),
        }],
    )

    result = PluginFirstNewsProvider(
        Batches(batch), fallback=Fallback()
    ).fetch_window(NOW - timedelta(hours=1), NOW + timedelta(minutes=1))

    assert result.source == "tonghuasun_plugin+cloud-news"
    assert [item.title for item in result.data] == ["同花顺新闻", "灾备新闻"]
    assert result.data[0].important is True
