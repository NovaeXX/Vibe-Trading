from dataclasses import replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from novae_api.models.instruments import MarketCode
from novae_api.models.news_report import AnalysisStatus
from novae_api.providers.news.base import NewsItem
from novae_api.services.daily_report import DailyReportService, DailyReportUnavailable
from novae_api.services.news_events import StockEntity
from novae_api.services.news_window import NewsFreshness, NewsWindowSnapshot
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


class ValidAnalysisModel:
    async def generate_json(self, *, system, payload, schema):
        del system, schema
        return {
            "events": [
                {
                    "event_id": event["event_id"],
                    "title": event["title"],
                    "category": event["category"],
                    "published_at": event["published_at"],
                    "source_names": event["source_names"],
                    "summary": "新闻事实显示相关对象可能受到正向影响。",
                    "targets": event["targets"],
                    "direction": "bullish",
                    "strength": "medium",
                    "horizon": "short",
                    "evidence_event_ids": [event["event_id"]],
                    "caveat": "仍需结合后续公告与价格确认。",
                }
                for event in payload["events"]
            ]
        }


def news_snapshot(
    freshness: NewsFreshness = NewsFreshness.FRESH,
    *,
    include_extra: bool = False,
) -> NewsWindowSnapshot:
    items = [
        NewsItem(
            id="n1",
            title="中际旭创上调高速光模块出货预期",
            content="中际旭创表示 AI 数据中心需求继续增长。",
            content_cn="中际旭创表示 AI 数据中心需求继续增长。",
            published_at=datetime(2026, 7, 13, 1, 55, tzinfo=timezone.utc),
            important=True,
        ),
        NewsItem(
            id="n2",
            title="Brent crude rises after OPEC supply update",
            content="Brent crude oil climbed after OPEC announced a supply cut.",
            published_at=datetime(2026, 7, 13, 1, 50, tzinfo=timezone.utc),
            important=False,
        ),
        NewsItem(
            id="ignored",
            title="城市博物馆延长开放时间",
            content="周末开放时间延长一小时。",
            published_at=datetime(2026, 7, 13, 1, 45, tzinfo=timezone.utc),
            important=False,
        ),
    ]
    if include_extra:
        items.insert(
            0,
            NewsItem(
                id="n3",
                title="沪深300指数午盘走强",
                content="沪深300指数午盘上涨。",
                published_at=datetime(2026, 7, 13, 2, 0, tzinfo=timezone.utc),
                important=False,
            ),
        )
    return NewsWindowSnapshot(
        start=datetime(2026, 7, 10, 15, 0, tzinfo=SHANGHAI),
        end=NOW,
        latest_at=items[0].published_at,
        freshness=freshness,
        items=tuple(items),
        source="novae-news",
        warnings=() if freshness is NewsFreshness.FRESH else ("新闻已过期",),
    )


def stocks() -> tuple[StockEntity, ...]:
    return (
        StockEntity(
            code="300308",
            name="中际旭创",
            market=MarketCode.A,
            sector="通信设备",
        ),
    )


def build_service(
    tmp_path,
    snapshot: NewsWindowSnapshot,
    *,
    model=None,
    news=None,
    max_events: int = 60,
) -> tuple[DailyReportService, ReportStore]:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = ReportStore(database)
    return (
        DailyReportService(
            news=news or StaticNewsWindow(snapshot),
            reports=store,
            stock_loader=stocks,
            now=lambda: NOW,
            max_events=max_events,
        ),
        store,
    )


def test_news_report_is_structured_and_saved_once_for_same_input(tmp_path) -> None:
    service, store = build_service(tmp_path, news_snapshot())

    first = service.generate("owner", model=ValidAnalysisModel())
    second = service.generate("owner", model=ValidAnalysisModel())

    assert first.id == second.id
    assert first.content is not None
    assert first.content.status is AnalysisStatus.COMPLETED
    assert first.content.source_news_count == 3
    assert first.content.retained_event_count == 2
    assert {event.targets[0].kind for event in first.content.events} == {
        "stock",
        "commodity",
    }
    assert "# NOVAE A股新闻日报" in first.content_markdown
    assert "## 公司与个股" in first.content_markdown
    assert "## 大宗商品" in first.content_markdown
    assert "市场概览" not in first.content_markdown
    assert first.metadata["analysis_status"] == "completed"
    assert first.metadata["news_fingerprint"]
    assert len(store.history("owner", report_type="daily")) == 1


def test_missing_model_generates_a_facts_only_report(tmp_path) -> None:
    service, _ = build_service(tmp_path, news_snapshot())

    report = service.generate("owner", model=None)

    assert report.content is not None
    assert report.content.status is AnalysisStatus.FACTS_ONLY
    assert "事实已收集，方向尚未完成分析" in report.content_markdown


def test_stale_news_blocks_new_version_and_keeps_history_empty(tmp_path) -> None:
    service, store = build_service(tmp_path, news_snapshot(NewsFreshness.STALE))

    with pytest.raises(DailyReportUnavailable, match="新闻数据不是最新状态"):
        service.generate("owner", model=None)

    assert store.latest("owner", report_type="daily") is None


def test_elapsed_clock_time_does_not_create_a_duplicate_report(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = ReportStore(database)
    clock = [NOW]
    service = DailyReportService(
        news=MovingEndNewsWindow(news_snapshot()),
        reports=store,
        stock_loader=stocks,
        now=lambda: clock[0],
    )

    first = service.generate("owner", model=None)
    clock[0] += timedelta(minutes=5)
    second = service.generate("owner", model=None)

    assert first.id == second.id
    assert len(store.history("owner", report_type="daily")) == 1


def test_needs_refresh_only_when_news_fingerprint_changes(tmp_path) -> None:
    loader = StaticNewsWindow(news_snapshot())
    service, _ = build_service(tmp_path, loader.snapshot, news=loader)

    assert service.needs_refresh("owner") is True
    service.generate("owner", model=None)
    assert service.needs_refresh("owner") is False

    loader.snapshot = news_snapshot(include_extra=True)

    assert service.needs_refresh("owner") is True


def test_daily_report_caps_ai_events_and_records_the_full_match_count(tmp_path) -> None:
    service, _ = build_service(
        tmp_path,
        news_snapshot(include_extra=True),
        max_events=2,
    )

    report = service.generate("owner", model=None)

    assert report.content is not None
    assert report.content.retained_event_count == 2
    assert report.metadata["matched_event_count"] == 3
    assert any("3" in warning and "2" in warning for warning in report.content.warnings)
