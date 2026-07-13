from datetime import datetime, timezone

from novae_api.providers.news.base import NewsItem
from novae_api.services.news_analysis import StockReference, analyze_news


NOW = datetime(2026, 7, 13, 8, 30, tzinfo=timezone.utc)


def item(news_id: str, text: str, *, important: bool = False) -> NewsItem:
    return NewsItem(
        id=news_id,
        title="",
        content=text,
        published_at=NOW,
        important=important,
    )


def test_news_analysis_counts_every_item_and_separates_explicit_stock_mentions() -> None:
    stocks = [
        StockReference(
            code="688981",
            name="中芯国际",
            sector="半导体",
            score=86.0,
            confidence=78.0,
            risk_gate="passed",
        ),
        StockReference(
            code="600519",
            name="贵州茅台",
            sector="食品饮料",
            score=72.0,
            confidence=68.0,
            risk_gate="passed",
        ),
    ]
    result = analyze_news(
        [
            item("n1", "中芯国际披露先进制程进展，AI芯片需求上升。", important=True),
            item("n2", "Global semiconductor demand continued to recover."),
            item("n3", "海外央行讨论利率路径。"),
        ],
        stocks=stocks,
    )

    assert result.total_count == 3
    assert result.important_count == 1
    assert result.untranslated_count == 1
    assert result.sector_counts["半导体"] == 2
    assert result.explicit_stocks[0].code == "688981"
    assert result.explicit_stocks[0].evidence_count == 1
    assert all(stock.code != "600519" for stock in result.explicit_stocks)
    assert result.clusters[0].label == "半导体与人工智能"
    assert sum(cluster.news_count for cluster in result.clusters) == 3


def test_sector_candidates_are_labelled_as_inferred_not_direct_mentions() -> None:
    result = analyze_news(
        [item("n1", "AI chip demand and semiconductor equipment orders increased.")],
        stocks=[
            StockReference(
                code="688012",
                name="中微公司",
                sector="半导体",
                score=88.0,
                confidence=76.0,
                risk_gate="caution",
            )
        ],
    )

    assert result.explicit_stocks == ()
    assert result.sector_candidates[0].code == "688012"
    assert result.sector_candidates[0].relation == "板块关联"
