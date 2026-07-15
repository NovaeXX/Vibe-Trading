from datetime import datetime, timedelta, timezone

from novae_api.models.instruments import MarketCode
from novae_api.models.news_report import NewsCategory
from novae_api.providers.news.base import NewsItem
from novae_api.services.news_events import StockEntity, build_news_events


NOW = datetime(2026, 7, 15, 3, 30, tzinfo=timezone.utc)


def item(
    news_id: str,
    content: str,
    *,
    minutes: int = 0,
    important: bool = False,
    source: str = "novae-news",
) -> NewsItem:
    return NewsItem(
        id=news_id,
        title="",
        content=content,
        published_at=NOW + timedelta(minutes=minutes),
        important=important,
        source=source,
    )


def test_duplicate_reports_merge_into_one_event_with_all_sources() -> None:
    events = build_news_events(
        [
            item(
                "n1",
                "South Korea's KOSPI rose 8% intraday, led by SK Hynix and Samsung Electronics.",
                source="novae-news",
                important=True,
            ),
            item(
                "n2",
                "South Korea KOSPI index rose 8 percent intraday, led by SK Hynix and Samsung Electronics.",
                minutes=4,
                source="market-wire",
            ),
        ]
    )

    assert len(events) == 1
    assert events[0].evidence_news_ids == ("n1", "n2")
    assert events[0].source_names == ("market-wire", "novae-news")
    assert events[0].important is True
    assert events[0].category is NewsCategory.INDEX
    assert events[0].targets[0].id == "KOSPI"


def test_stock_match_takes_priority_over_industry_and_commodity() -> None:
    events = build_news_events(
        [item("n1", "中国石油宣布上调天然气资本开支。")],
        stocks=[
            StockEntity(
                code="601857",
                name="中国石油",
                market=MarketCode.A,
                sector="石油石化",
            )
        ],
    )

    assert len(events) == 1
    assert events[0].category is NewsCategory.COMPANY
    assert [(target.kind, target.id) for target in events[0].targets] == [
        ("stock", "601857")
    ]


def test_industry_match_takes_priority_when_no_stock_is_named() -> None:
    events = build_news_events(
        [item("n1", "HBM demand accelerated as AI server shipments expanded.")]
    )

    assert len(events) == 1
    assert events[0].category is NewsCategory.INDUSTRY_TECH
    assert events[0].targets[0].kind == "industry"
    assert events[0].targets[0].name == "存储与HBM"


def test_commodity_and_index_news_are_kept_when_no_security_matches() -> None:
    events = build_news_events(
        [
            item("oil", "Brent crude oil climbed after OPEC announced a supply cut."),
            item("index", "The Nasdaq 100 fell as technology shares retreated."),
        ]
    )

    assert {event.category for event in events} == {
        NewsCategory.COMMODITY,
        NewsCategory.INDEX,
    }
    assert {event.targets[0].kind for event in events} == {"commodity", "index"}


def test_irrelevant_news_without_investable_target_is_dropped() -> None:
    events = build_news_events(
        [item("n1", "A local museum extended its weekend opening hours.")]
    )

    assert events == ()
