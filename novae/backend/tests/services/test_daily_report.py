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


class TranslatingNewsWindow(StaticNewsWindow):
    def __init__(
        self,
        before: NewsWindowSnapshot,
        after: NewsWindowSnapshot,
    ) -> None:
        super().__init__(before)
        self.after = after
        self.translated_ids: tuple[str, ...] = ()

    def translate_missing(self, news_ids):
        self.translated_ids = tuple(news_ids)
        self.snapshot = self.after
        return ()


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


class MixedDirectionAnalysisModel:
    async def generate_json(self, *, system, payload, schema):
        del system, schema
        directions = ("bullish", "neutral", "unknown", "bearish")
        return {
            "events": [
                {
                    "event_id": event["event_id"],
                    "title": event["title"],
                    "category": event["category"],
                    "published_at": event["published_at"],
                    "source_names": event["source_names"],
                    "summary": f"影响解读 {index}",
                    "targets": event["targets"],
                    "direction": directions[index],
                    "strength": "medium" if directions[index] != "unknown" else None,
                    "horizon": "short" if directions[index] != "unknown" else None,
                    "evidence_event_ids": [event["event_id"]],
                    "caveat": None,
                }
                for index, event in enumerate(payload["events"])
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
    assert first.content.important_event_summaries
    assert first.content.source_news_count == 3
    assert first.content.retained_event_count == 2
    assert {event.category.value for event in first.content.events} == {
        "industry_tech",
        "commodity",
    }
    assert all(
        any(target.kind == "stock" and target.market is MarketCode.A for target in event.targets)
        for event in first.content.events
    )
    assert "# NOVAE A股新闻日报" in first.content_markdown
    assert "## 产业与科技" in first.content_markdown
    assert "## 大宗商品" in first.content_markdown
    assert "市场概览" not in first.content_markdown
    assert first.metadata["analysis_status"] == "completed"
    assert first.metadata["news_fingerprint"]
    assert len(store.history("owner", report_type="daily")) == 1


def test_daily_report_translates_selected_events_then_reloads_full_chinese_content(
    tmp_path,
) -> None:
    before = news_snapshot()
    translated_items = tuple(
        replace(
            item,
            title_cn="布伦特原油供应更新" if item.id == "n2" else item.title_cn,
            content_cn=(
                "欧佩克宣布减产后，布伦特原油上涨，供应收缩预期升温。"
                if item.id == "n2"
                else item.content_cn
            ),
        )
        for item in before.items
    )
    after = replace(before, items=translated_items)
    window = TranslatingNewsWindow(before, after)
    service, _ = build_service(tmp_path, before, news=window)

    report = service.generate("owner", model=ValidAnalysisModel())

    assert window.translated_ids == ("n2",)
    assert window.calls == 2
    assert report.content is not None
    oil = next(event for event in report.content.events if event.category.value == "commodity")
    assert oil.content == "欧佩克宣布减产后，布伦特原油上涨，供应收缩预期升温。"
    assert oil.summary == "新闻事实显示相关对象可能受到正向影响。"


def test_daily_report_translates_before_matching_previously_unrecognized_stock(
    tmp_path,
) -> None:
    untranslated = NewsItem(
        id="n-stock-en",
        title="Optical component maker raises annual shipment guidance",
        content="The company raised annual shipment guidance after stronger demand.",
        published_at=datetime(2026, 7, 13, 1, 58, tzinfo=timezone.utc),
        important=True,
    )
    translated = replace(
        untranslated,
        title_cn="中际旭创上调年度出货指引",
        content_cn="中际旭创表示需求增强，并上调年度出货指引。",
    )
    before = replace(news_snapshot(), items=(untranslated,))
    after = replace(before, items=(translated,))
    window = TranslatingNewsWindow(before, after)
    service, _ = build_service(tmp_path, before, news=window)

    report = service.generate("owner", model=ValidAnalysisModel())

    assert window.translated_ids == ("n-stock-en",)
    assert report.content is not None
    assert report.content.retained_event_count == 1
    assert report.content.events[0].targets[0].id == "300308"
    assert report.content.events[0].content == "中际旭创表示需求增强，并上调年度出货指引。"


def test_completed_daily_report_only_keeps_directional_events(tmp_path) -> None:
    snapshot = news_snapshot(include_extra=True)
    extra = NewsItem(
        id="n4",
        title="美元指数回落",
        content="美元指数回落，全球风险资产波动。",
        content_cn="美元指数回落，全球风险资产波动。",
        published_at=datetime(2026, 7, 13, 1, 40, tzinfo=timezone.utc),
        important=False,
    )
    snapshot = replace(snapshot, items=(*snapshot.items, extra))
    service, _ = build_service(tmp_path, snapshot)

    report = service.generate("owner", model=MixedDirectionAnalysisModel())

    assert report.content is not None
    assert [event.direction.value for event in report.content.events] == ["bullish"]
    assert report.content.retained_event_count == 1
    assert report.metadata["analyzed_event_count"] == 4
    assert report.metadata["retained_event_count"] == 1


def test_missing_model_preserves_previous_report_instead_of_saving_facts_only(tmp_path) -> None:
    service, store = build_service(tmp_path, news_snapshot())

    with pytest.raises(DailyReportUnavailable, match="AI 分析服务"):
        service.generate("owner", model=None)

    assert store.latest("owner", report_type="daily") is None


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

    first = service.generate("owner", model=ValidAnalysisModel())
    clock[0] += timedelta(minutes=5)
    second = service.generate("owner", model=ValidAnalysisModel())

    assert first.id == second.id
    assert len(store.history("owner", report_type="daily")) == 1


def test_needs_refresh_only_when_news_fingerprint_changes(tmp_path) -> None:
    loader = StaticNewsWindow(news_snapshot())
    service, _ = build_service(tmp_path, loader.snapshot, news=loader)

    assert service.needs_refresh("owner") is True
    service.generate("owner", model=ValidAnalysisModel())
    assert service.needs_refresh("owner") is False

    loader.snapshot = news_snapshot(include_extra=True)

    assert service.needs_refresh("owner") is True


def test_daily_report_caps_ai_events_and_records_the_full_match_count(tmp_path) -> None:
    service, _ = build_service(
        tmp_path,
        news_snapshot(include_extra=True),
        max_events=2,
    )

    report = service.generate("owner", model=ValidAnalysisModel())

    assert report.content is not None
    assert report.metadata["analyzed_event_count"] == 2
    assert report.content.retained_event_count <= 2
    assert report.metadata["matched_event_count"] == 3
    assert any("3" in warning and "2" in warning for warning in report.content.warnings)
