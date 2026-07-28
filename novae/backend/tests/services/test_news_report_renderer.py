from datetime import datetime, timezone

from novae_api.models.instruments import MarketCode
from novae_api.models.news_report import (
    AnalysisStatus,
    DailyNewsReportContent,
    ImpactDirection,
    ImpactTarget,
    NewsCategory,
    NewsEventAnalysis,
)
from novae_api.services.news_report_renderer import render_news_report


NOW = datetime(2026, 7, 15, 3, 30, tzinfo=timezone.utc)


def analysis(
    event_id: str,
    *,
    category: NewsCategory,
    target: ImpactTarget,
    direction: ImpactDirection,
) -> NewsEventAnalysis:
    return NewsEventAnalysis(
        event_id=event_id,
        title=f"事件 {event_id}",
        category=category,
        published_at=NOW,
        source_names=["novae-news"],
        content="这是完整的新闻事实正文，保留了原始事件细节。",
        summary="这是可追溯的新闻事实与影响摘要。",
        targets=[target],
        direction=direction,
        strength="medium" if direction is not ImpactDirection.UNKNOWN else None,
        horizon="short" if direction is not ImpactDirection.UNKNOWN else None,
        evidence_event_ids=[event_id],
        caveat="需继续核验后续进展。",
    )


def test_renderer_is_news_first_and_never_adds_market_quotes() -> None:
    report = DailyNewsReportContent(
        generated_at=NOW,
        window_start=datetime(2026, 7, 14, 7, 0, tzinfo=timezone.utc),
        window_end=NOW,
        source_news_count=18,
        retained_event_count=2,
        status=AnalysisStatus.COMPLETED,
        events=[
            analysis(
                "evt-stock",
                category=NewsCategory.COMPANY,
                target=ImpactTarget(
                    kind="stock",
                    id="688981",
                    name="中芯国际",
                    market=MarketCode.A,
                    relation="explicit",
                ),
                direction=ImpactDirection.BULLISH,
            ),
            analysis(
                "evt-oil",
                category=NewsCategory.COMMODITY,
                target=ImpactTarget(
                    kind="commodity",
                    id="BRENT",
                    name="布伦特原油",
                    relation="inferred",
                ),
                direction=ImpactDirection.BEARISH,
            ),
        ],
    )

    markdown = render_news_report(report)

    assert "## 公司与个股" in markdown
    assert "## 大宗商品" in markdown
    assert "中芯国际" in markdown
    assert "看涨" in markdown
    assert "看跌" in markdown
    assert "新闻正文：**这是完整的新闻事实正文" in markdown
    assert "影响解读：**这是可追溯的新闻事实与影响摘要" in markdown
    assert "市场概览" not in markdown
    assert "主要指数" not in markdown
    assert "涨停" not in markdown


def test_facts_only_renderer_states_that_direction_is_not_complete() -> None:
    report = DailyNewsReportContent(
        generated_at=NOW,
        window_start=NOW,
        window_end=NOW,
        source_news_count=1,
        retained_event_count=1,
        status=AnalysisStatus.FACTS_ONLY,
        events=[
            analysis(
                "evt-1",
                category=NewsCategory.INDEX,
                target=ImpactTarget(
                    kind="index",
                    id="KOSPI",
                    name="韩国综合指数",
                    market=MarketCode.KR,
                    relation="inferred",
                ),
                direction=ImpactDirection.UNKNOWN,
            )
        ],
    )

    markdown = render_news_report(report)

    assert "事实已收集，方向尚未完成分析" in markdown
    assert "无法判断" not in markdown
    assert "影响解读" not in markdown
    assert "这是完整的新闻事实正文" in markdown
