from dataclasses import replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from novae_api.providers.news.base import NewsItem
from novae_api.services.daily_report import DailyReportService, DailyReportUnavailable
from novae_api.services.news_window import (
    NewsFreshness,
    NewsWindowSnapshot,
)
from novae_api.storage.database import Database
from novae_api.storage.reports import ReportStore


SHANGHAI = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI)


class StaticNewsWindow:
    def __init__(self, snapshot: NewsWindowSnapshot) -> None:
        self.snapshot = snapshot
        self.calls = 0

    def load(self, *, as_of=None) -> NewsWindowSnapshot:
        self.calls += 1
        return self.snapshot


class MovingEndNewsWindow(StaticNewsWindow):
    def load(self, *, as_of=None) -> NewsWindowSnapshot:
        self.calls += 1
        return replace(self.snapshot, end=as_of or self.snapshot.end)


def news_snapshot(freshness: NewsFreshness = NewsFreshness.FRESH) -> NewsWindowSnapshot:
    items = (
        NewsItem(
            id="n1",
            title="半导体行业消息",
            content="AI芯片需求上升。",
            content_cn="AI芯片需求上升。",
            published_at=datetime(2026, 7, 13, 1, 55, tzinfo=timezone.utc),
            important=True,
        ),
        NewsItem(
            id="n2",
            title="",
            content="Global market update.",
            published_at=datetime(2026, 7, 13, 1, 50, tzinfo=timezone.utc),
            important=False,
        ),
    )
    return NewsWindowSnapshot(
        start=datetime(2026, 7, 10, 15, 0, tzinfo=SHANGHAI),
        end=NOW,
        latest_at=items[0].published_at,
        freshness=freshness,
        items=items,
        source="novae-news",
        warnings=() if freshness is NewsFreshness.FRESH else ("新闻已过期",),
    )


def build_service(tmp_path, snapshot: NewsWindowSnapshot) -> tuple[DailyReportService, ReportStore]:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = ReportStore(database)
    return (
        DailyReportService(
            news=StaticNewsWindow(snapshot),
            reports=store,
            market_loader=lambda: None,
            radar_loader=lambda: None,
            now=lambda: NOW,
        ),
        store,
    )


def test_fact_report_is_saved_once_for_the_same_input_hash(tmp_path) -> None:
    service, store = build_service(tmp_path, news_snapshot())

    first = service.generate("owner")
    second = service.generate("owner")

    assert first.id == second.id
    assert first.status.value == "succeeded"
    assert "# NOVAE A股每日日报" in first.content_markdown
    assert "新闻总量：2 条" in first.content_markdown
    assert "## 新闻主题与A股映射" in first.content_markdown
    assert "原文未翻译" in first.content_markdown
    assert first.metadata["news_count"] == 2
    assert first.metadata["ai_status"] == "not_requested"
    assert len(store.history("owner", report_type="daily")) == 1


def test_stale_news_blocks_new_version_and_keeps_history_empty(tmp_path) -> None:
    stale = news_snapshot(NewsFreshness.STALE)
    service, store = build_service(tmp_path, stale)

    with pytest.raises(DailyReportUnavailable, match="新闻数据不是最新状态"):
        service.generate("owner")

    assert store.latest("owner", report_type="daily") is None


def test_elapsed_clock_time_does_not_create_a_duplicate_report(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = ReportStore(database)
    clock = [NOW]
    service = DailyReportService(
        news=MovingEndNewsWindow(news_snapshot()),
        reports=store,
        market_loader=lambda: None,
        radar_loader=lambda: None,
        now=lambda: clock[0],
    )

    first = service.generate("owner")
    clock[0] += timedelta(minutes=5)
    second = service.generate("owner")

    assert first.id == second.id
    assert len(store.history("owner", report_type="daily")) == 1
