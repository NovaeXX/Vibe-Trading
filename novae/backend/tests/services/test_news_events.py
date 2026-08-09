from datetime import datetime, timedelta, timezone

from novae_api.models.instruments import MarketCode
from novae_api.models.news_report import NewsCategory
from novae_api.providers.news.base import NewsItem
from novae_api.services.news_events import (
    StockEntity,
    StockEntityMatcher,
    build_news_events,
)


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


def test_stock_matcher_finds_names_and_codes_without_duplicate_targets() -> None:
    matcher = StockEntityMatcher(
        [
            StockEntity(code="601857", name="中国石油"),
            StockEntity(code="300308", name="中际旭创"),
        ]
    )

    matches = matcher.match("中国石油（601857）与中际旭创同时披露进展，中国石油受到关注。")

    assert [(stock.code, stock.name) for stock in matches] == [
        ("601857", "中国石油"),
        ("300308", "中际旭创"),
    ]


def test_short_generic_stock_name_requires_company_or_market_context() -> None:
    matcher = StockEntityMatcher([StockEntity(code="300024", name="机器人")])

    assert matcher.match("工业机器人产量同比增长28%。") == ()
    assert [stock.code for stock in matcher.match("机器人股价盘中触及涨停。")] == [
        "300024"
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


def test_palm_oil_cpo_news_is_not_mapped_to_co_packaged_optics() -> None:
    events = build_news_events(
        [
            item(
                "palm-oil",
                "Indonesia palm oil association said crude palm oil CPO stocks rose in May.",
            )
        ]
    )

    assert len(events) == 1
    assert events[0].category is NewsCategory.COMMODITY
    assert events[0].targets[0].id == "PALM_OIL"


def test_goldman_sachs_name_does_not_trigger_gold_commodity() -> None:
    events = build_news_events(
        [item("goldman", "Goldman Sachs shares rose after quarterly earnings.")]
    )

    assert events == ()


def test_explicit_cpo_optics_context_still_maps_to_optical_industry() -> None:
    events = build_news_events(
        [item("optics", "CPO optical module demand rose for co-packaged optics systems.")]
    )

    assert len(events) == 1
    assert events[0].category is NewsCategory.INDUSTRY_TECH
    assert events[0].targets[0].id == "cpo-optics"


def test_irrelevant_news_without_investable_target_is_dropped() -> None:
    events = build_news_events(
        [item("n1", "A local museum extended its weekend opening hours.")]
    )

    assert events == ()


def test_news_event_keeps_the_complete_source_body() -> None:
    full_body = "中际旭创公告。" + "完整正文" * 900
    events = build_news_events(
        [item("long", full_body)],
        stocks=[StockEntity(code="300308", name="中际旭创")],
    )

    assert len(events) == 1
    assert events[0].summary == full_body
    assert not events[0].summary.endswith("...")


def test_chinese_title_does_not_mask_an_untranslated_english_body() -> None:
    news = NewsItem(
        id="partial",
        title="HBM demand update",
        title_cn="HBM需求更新",
        content="HBM demand accelerated as AI server shipments expanded.",
        published_at=NOW,
        important=True,
    )

    events = build_news_events([news])

    assert len(events) == 1
    assert events[0].translated is False


def test_broker_attribution_maps_copper_news_to_a_share_industry_leaders() -> None:
    events = build_news_events(
        [
            item(
                "copper",
                "中信证券表示，刚果铜精矿出口禁令或推动铜价上涨，铜行业盈利有望重估。",
                important=True,
            )
        ],
        stocks=[StockEntity(code="600030", name="中信证券")],
    )

    assert len(events) == 1
    assert events[0].category is NewsCategory.COMMODITY
    stock_targets = {
        target.id for target in events[0].targets if target.kind == "stock"
    }
    assert stock_targets == {"601899", "603993", "600362"}
    assert "600030" not in stock_targets


def test_listed_company_statement_remains_the_direct_impact_target() -> None:
    events = build_news_events(
        [item("company", "中际旭创表示，AI 数据中心需求增长并上调光模块出货预期。")],
        stocks=[StockEntity(code="300308", name="中际旭创", sector="通信设备")],
    )

    assert len(events) == 1
    assert events[0].category is NewsCategory.COMPANY
    assert [(target.kind, target.id) for target in events[0].targets] == [
        ("stock", "300308")
    ]
