import asyncio
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
from typing import Protocol

from novae_api.models.news_report import (
    AnalysisStatus,
    DailyNewsReportContent,
    ImpactDirection,
    NewsEvent,
    NewsImpactAnalysisResult,
)
from novae_api.models.instruments import MarketCode
from novae_api.models.report import ReportVersion
from novae_api.providers.ai.base import AnalysisModel
from novae_api.services.news_ai_analysis import NewsImpactAnalyzer
from novae_api.services.news_events import StockEntity, build_news_events
from novae_api.services.news_report_renderer import render_news_report
from novae_api.services.news_window import NewsFreshness, NewsWindowSnapshot
from novae_api.storage.reports import ReportStore


class DailyReportUnavailable(RuntimeError):
    pass


class NewsWindowLoader(Protocol):
    def load(self, *, as_of: datetime | None = None) -> NewsWindowSnapshot: ...


StockLoader = Callable[[], Iterable[StockEntity]]


class DailyReportService:
    report_type = "daily"

    def __init__(
        self,
        *,
        news: NewsWindowLoader,
        reports: ReportStore,
        stock_loader: StockLoader | None = None,
        now: Callable[[], datetime] | None = None,
        analysis_retry_after: timedelta = timedelta(minutes=10),
        max_events: int = 30,
    ) -> None:
        if analysis_retry_after <= timedelta(0):
            raise ValueError("analysis retry interval must be positive")
        if max_events < 1:
            raise ValueError("daily report max events must be positive")
        self._news = news
        self._reports = reports
        self._stock_loader = stock_loader or (lambda: ())
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._analysis_retry_after = analysis_retry_after
        self._max_events = max_events

    def latest(self, owner_id: str) -> ReportVersion | None:
        return self._reports.latest(owner_id, report_type=self.report_type)

    def get(self, owner_id: str, report_id: str) -> ReportVersion | None:
        return self._reports.get(owner_id, report_id)

    def history(
        self,
        owner_id: str,
        *,
        limit: int = 50,
        query: str | None = None,
    ) -> list[ReportVersion]:
        return self._reports.history(
            owner_id,
            report_type=self.report_type,
            limit=limit,
            query=query,
        )

    def needs_refresh(
        self,
        owner_id: str,
        *,
        analysis_expected: bool = False,
    ) -> bool:
        now = self._aware_now()
        window = self._news.load(as_of=now)
        if window.freshness is not NewsFreshness.FRESH:
            return False
        latest = self.latest(owner_id)
        if latest is None:
            return True
        if latest.metadata.get("news_fingerprint") != self._window_fingerprint(window):
            return True
        return bool(
            analysis_expected
            and latest.metadata.get("analysis_status") != AnalysisStatus.COMPLETED.value
            and now.astimezone(timezone.utc) - latest.created_at
            >= self._analysis_retry_after
        )

    def generate(
        self,
        owner_id: str,
        *,
        model: AnalysisModel | None,
    ) -> ReportVersion:
        generated_at = self._aware_now()
        window = self._news.load(as_of=generated_at)
        if window.freshness is not NewsFreshness.FRESH:
            raise DailyReportUnavailable(
                "新闻数据不是最新状态，已保留上一份报告，请先恢复新闻采集"
            )
        if model is None:
            raise DailyReportUnavailable("AI 分析服务未配置，已保留上一份报告")

        warnings = list(window.warnings)
        untranslated_ids = tuple(dict.fromkeys(
            item.id
            for item in sorted(
                window.items,
                key=lambda item: (item.important, item.published_at),
                reverse=True,
            )
            if not item.has_localized_content
        ))[: self._max_events]
        translate_missing = getattr(self._news, "translate_missing", None)
        if untranslated_ids and callable(translate_missing):
            warnings.extend(translate_missing(untranslated_ids))
            refreshed_window = self._news.load(as_of=generated_at)
            if refreshed_window.freshness is NewsFreshness.FRESH:
                window = refreshed_window
                warnings.extend(window.warnings)
            else:
                warnings.append("补译后新闻窗口不可用，继续使用首次加载的新闻")
        stocks = self._load_stocks(warnings)
        source_events = build_news_events(window.items, stocks=stocks)
        report_events = self._select_material_events(source_events)
        if len(report_events) < len(source_events):
            warnings.append(
                f"已从 {len(source_events)} 条相关事件中按重要性、时效和类别覆盖"
                f"保留 {len(report_events)} 条进入日报分析"
            )
        if report_events:
            analysis = asyncio.run(NewsImpactAnalyzer(model).analyze(report_events))
        else:
            analysis = NewsImpactAnalysisResult(
                status=AnalysisStatus.FACTS_ONLY,
                events=(),
                warnings=("当前窗口没有能映射到投资对象的新闻事件",),
            )
        if report_events and analysis.status is not AnalysisStatus.COMPLETED:
            raise DailyReportUnavailable(
                "AI 分析服务不可用或结果未通过校验，已保留上一份报告"
            )
        warnings.extend(analysis.warnings)
        analyzed_event_count = len(analysis.events)
        visible_events = tuple(
            event
            for event in analysis.events
            if event.direction in {
                ImpactDirection.BULLISH,
                ImpactDirection.BEARISH,
            }
            and any(
                target.kind == "stock" and target.market is MarketCode.A
                for target in event.targets
            )
        )
        important_event_summaries = self._important_event_summaries(
            report_events,
            analysis,
        )
        unique_warnings = list(dict.fromkeys(warnings))
        content = DailyNewsReportContent(
            generated_at=generated_at,
            window_start=window.start,
            window_end=window.end,
            source_news_count=len(window.items),
            retained_event_count=len(visible_events),
            status=analysis.status,
            important_event_summaries=important_event_summaries,
            events=list(visible_events),
            warnings=unique_warnings,
        )
        news_fingerprint = self._window_fingerprint(window)
        content_hash = hashlib.sha256(
            f"news-report-v4:{news_fingerprint}:{analysis.status.value}".encode("utf-8")
        ).hexdigest()
        category_counts = Counter(event.category.value for event in visible_events)
        direction_counts = Counter(event.direction.value for event in visible_events)
        metadata = {
            "window_start": window.start.isoformat(),
            "window_end": window.end.isoformat(),
            "news_latest_at": window.latest_at.isoformat() if window.latest_at else None,
            "news_freshness": window.freshness.value,
            "source_news_count": len(window.items),
            "matched_event_count": len(source_events),
            "analyzed_event_count": analyzed_event_count,
            "retained_event_count": len(visible_events),
            "important_summary_count": len(important_event_summaries),
            "analysis_status": analysis.status.value,
            "news_fingerprint": news_fingerprint,
            "category_counts": dict(category_counts),
            "direction_counts": dict(direction_counts),
            "sources": [window.source],
            "warnings": unique_warnings,
        }
        return self._reports.save_succeeded(
            owner_id,
            report_type=self.report_type,
            content_hash=content_hash,
            content_markdown=render_news_report(content),
            content=content,
            data_as_of=window.latest_at or generated_at,
            metadata=metadata,
            created_at=generated_at,
        )

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("daily report clock must include timezone")
        return value

    def _load_stocks(self, warnings: list[str]) -> tuple[StockEntity, ...]:
        try:
            return tuple(self._stock_loader())
        except Exception as error:
            message = str(error).strip() or error.__class__.__name__
            warnings.append(f"A股证券名称表暂时不可用: {message[:160]}")
            return ()

    def _select_material_events(
        self,
        events: tuple[NewsEvent, ...],
    ) -> tuple[NewsEvent, ...]:
        if len(events) <= self._max_events:
            return events

        selected: list[NewsEvent] = []
        selected_ids: set[str] = set()
        covered_categories = set()
        for event in events:
            if event.category in covered_categories:
                continue
            selected.append(event)
            selected_ids.add(event.event_id)
            covered_categories.add(event.category)
            if len(selected) >= self._max_events:
                return tuple(selected)

        for event in events:
            if event.event_id in selected_ids:
                continue
            selected.append(event)
            if len(selected) >= self._max_events:
                break

        rank = {event.event_id: index for index, event in enumerate(events)}
        selected.sort(key=lambda event: rank[event.event_id])
        return tuple(selected)

    @staticmethod
    def _important_event_summaries(
        source_events: tuple[NewsEvent, ...],
        analysis: NewsImpactAnalysisResult,
        *,
        limit: int = 5,
    ) -> list[str]:
        analyzed_by_id = {event.event_id: event for event in analysis.events}
        ordered = sorted(
            source_events,
            key=lambda event: (event.important, event.published_at),
            reverse=True,
        )
        summaries: list[str] = []
        seen: set[str] = set()
        for source in ordered:
            analyzed = analyzed_by_id.get(source.event_id)
            summary = (analyzed.summary if analyzed is not None else source.summary).strip()
            if not summary or summary in seen:
                continue
            seen.add(summary)
            summaries.append(summary)
            if len(summaries) >= limit:
                break
        return summaries

    @staticmethod
    def _window_fingerprint(window: NewsWindowSnapshot) -> str:
        payload = {
            "start": window.start.isoformat(),
            "news": [
                {
                    "id": item.id,
                    "published_at": item.published_at.isoformat(),
                    "fingerprint": item.fingerprint,
                    "important": item.important,
                    "classifications": item.classifications,
                }
                for item in sorted(window.items, key=lambda row: row.id)
            ],
        }
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
