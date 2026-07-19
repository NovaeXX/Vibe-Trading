from datetime import datetime, timezone

import pytest

from novae_api.models.global_observation import (
    AiIndustryCategory,
    DataAvailability,
    DataStamp,
    IndustryIndexSummary,
    IndustryMarketSummary,
    ObservationValue,
)
from novae_api.models.instruments import InstrumentId, MarketCode
from novae_api.providers.global_market.base import instrument_key
from novae_api.services.industry_catalog import CatalogConstituent, IndustryDefinition
from novae_api.services.industry_index import IndustryIndexEngine


AS_OF = datetime(2026, 7, 15, 2, 30, tzinfo=timezone.utc)


def make_industry(
    markets: tuple[MarketCode, ...],
    *,
    per_market: int = 3,
    roles: tuple[str, ...] | None = None,
) -> IndustryDefinition:
    constituents = []
    for market in markets:
        for index in range(per_market):
            role = roles[index] if roles is not None else "core"
            constituents.append(
                CatalogConstituent(
                    instrument=InstrumentId(market=market, symbol=f"{market.value}{index + 1}"),
                    name=f"{market.value} 标的 {index + 1}",
                    role=role,
                ),
            )
    return IndustryDefinition(
        id="test-industry",
        name="测试产业",
        constituents=tuple(constituents),
        official_indices={},
    )


def quotes_for(
    industry: IndustryDefinition,
    changes: dict[MarketCode, float],
    *,
    unavailable_markets: set[MarketCode] | None = None,
) -> dict[str, ObservationValue]:
    unavailable_markets = unavailable_markets or set()
    quotes = {}
    for constituent in industry.constituents:
        instrument = constituent.instrument
        if instrument.market in unavailable_markets:
            continue
        quotes[instrument_key(instrument)] = ObservationValue(
            id=instrument_key(instrument),
            name=constituent.name,
            value=100.0,
            change_pct=changes[instrument.market],
            unit="USD",
            stamp=DataStamp(
                source=f"source-{instrument.market.value}",
                as_of=AS_OF,
                availability=DataAvailability.LIVE,
            ),
        )
    return quotes


def market_weight(result, market: MarketCode) -> float:
    return sum(
        item.weight or 0
        for item in result.constituents
        if item.instrument.market is market
    )


def industry_summary(
    industry_id: str,
    change_pct: float | None,
    *,
    category: str,
    available: bool = True,
) -> IndustryIndexSummary:
    stamp = DataStamp(
        source="novae_basket",
        as_of=AS_OF if available else None,
        availability=(
            DataAvailability.LIVE if available else DataAvailability.UNAVAILABLE
        ),
    )
    return IndustryIndexSummary(
        id=industry_id,
        name=industry_id,
        value=(1000 * (1 + change_pct / 100) if change_pct is not None else None),
        change_pct=change_pct,
        unit="点",
        stamp=stamp,
        category=category,
        method="novae_basket",
        markets=[MarketCode.US, MarketCode.A],
        coverage_pct=100 if available else 0,
        market_summaries=[
            IndustryMarketSummary(
                id=f"{industry_id}:A",
                name=industry_id,
                value=(1000 * (1 + change_pct / 100) if change_pct is not None else None),
                change_pct=change_pct,
                unit="点",
                stamp=stamp,
                market=MarketCode.A,
                method="novae_basket",
                coverage_pct=100 if available else 0,
            ),
        ],
    )


def test_ai_chain_aggregate_uses_equal_category_and_intra_category_weights() -> None:
    categories = [
        AiIndustryCategory(
            id="compute",
            name="算力芯片",
            industries=[
                industry_summary("gpu", 4, category="算力芯片"),
                industry_summary("cpu", 2, category="算力芯片"),
            ],
        ),
        AiIndustryCategory(
            id="storage",
            name="存储系统",
            industries=[industry_summary("hbm", -1, category="存储系统")],
        ),
    ]

    result = IndustryIndexEngine().aggregate_ai_chain(categories)

    assert result.change_pct == pytest.approx(1.0)
    assert result.value == pytest.approx(1010.0)
    assert result.coverage_pct == 100
    assert result.market_summaries[0].market is MarketCode.A
    assert result.market_summaries[0].change_pct == pytest.approx(1.0)


def test_ai_chain_aggregate_returns_no_value_below_minimum_coverage() -> None:
    categories = [
        AiIndustryCategory(
            id="compute",
            name="算力芯片",
            industries=[industry_summary("gpu", 4, category="算力芯片")],
        ),
        AiIndustryCategory(
            id="storage",
            name="存储系统",
            industries=[
                industry_summary(
                    "hbm",
                    None,
                    category="存储系统",
                    available=False,
                ),
            ],
        ),
    ]

    result = IndustryIndexEngine().aggregate_ai_chain(categories)

    assert result.value is None
    assert result.change_pct is None
    assert result.coverage_pct == 50
    assert result.stamp.availability is DataAvailability.UNAVAILABLE


def test_official_index_wins_over_novae_basket() -> None:
    industry = make_industry((MarketCode.US, MarketCode.A))
    official = ObservationValue(
        id="official-cpo",
        name="官方 CPO 指数",
        value=1234.5,
        change_pct=1.8,
        unit="点",
        stamp=DataStamp(
            source="official-index",
            as_of=AS_OF,
            availability=DataAvailability.LIVE,
        ),
    )

    result = IndustryIndexEngine().calculate(
        industry,
        category="高速互联",
        quotes={},
        official=official,
    )

    assert result.summary.method == "official"
    assert result.summary.value == 1234.5
    assert result.summary.change_pct == 1.8
    assert result.summary.coverage_pct == 100


def test_standard_basket_uses_market_weights_and_base_1000() -> None:
    industry = make_industry((MarketCode.US, MarketCode.A, MarketCode.KR, MarketCode.JP))
    quotes = quotes_for(
        industry,
        {
            MarketCode.US: 1.0,
            MarketCode.A: 2.0,
            MarketCode.KR: 3.0,
            MarketCode.JP: 4.0,
        },
    )

    result = IndustryIndexEngine().calculate(industry, category="机器人", quotes=quotes)

    assert result.summary.method == "novae_basket"
    assert result.summary.change_pct == pytest.approx(2.15)
    assert result.summary.value == pytest.approx(1021.5)
    assert result.summary.coverage_pct == pytest.approx(100)
    assert market_weight(result, MarketCode.US) == pytest.approx(0.35)
    assert market_weight(result, MarketCode.A) == pytest.approx(0.30)
    assert market_weight(result, MarketCode.KR) == pytest.approx(0.20)
    assert market_weight(result, MarketCode.JP) == pytest.approx(0.15)


def test_market_summaries_recalculate_from_only_that_market() -> None:
    industry = make_industry((MarketCode.US, MarketCode.A, MarketCode.KR), per_market=4)
    quotes = quotes_for(
        industry,
        {
            MarketCode.US: -2.0,
            MarketCode.A: 4.0,
            MarketCode.KR: 1.5,
        },
    )

    result = IndustryIndexEngine().calculate(industry, category="高速互联", quotes=quotes)
    by_market = {item.market: item for item in result.summary.market_summaries}

    assert by_market[MarketCode.US].change_pct == pytest.approx(-2.0)
    assert by_market[MarketCode.A].change_pct == pytest.approx(4.0)
    assert by_market[MarketCode.KR].change_pct == pytest.approx(1.5)
    assert by_market[MarketCode.A].value == pytest.approx(1040.0)
    assert by_market[MarketCode.A].change_pct != result.summary.change_pct


def test_market_summary_is_unavailable_when_that_market_has_no_usable_quotes() -> None:
    industry = make_industry((MarketCode.US, MarketCode.A), per_market=4)
    quotes = quotes_for(
        industry,
        {MarketCode.US: 2.0, MarketCode.A: 4.0},
        unavailable_markets={MarketCode.A},
    )

    result = IndustryIndexEngine().calculate(industry, category="高速互联", quotes=quotes)
    by_market = {item.market: item for item in result.summary.market_summaries}

    assert by_market[MarketCode.US].change_pct == pytest.approx(2.0)
    assert by_market[MarketCode.A].value is None
    assert by_market[MarketCode.A].stamp.availability is DataAvailability.UNAVAILABLE


def test_storage_basket_raises_korean_weight_without_hiding_other_markets() -> None:
    industry = make_industry((MarketCode.US, MarketCode.A, MarketCode.KR, MarketCode.JP))
    quotes = quotes_for(
        industry,
        {
            MarketCode.US: 1.0,
            MarketCode.A: 2.0,
            MarketCode.KR: 3.0,
            MarketCode.JP: 4.0,
        },
    )

    result = IndustryIndexEngine().calculate(industry, category="存储系统", quotes=quotes)

    assert result.summary.change_pct == pytest.approx(2.25)
    assert market_weight(result, MarketCode.US) == pytest.approx(0.35)
    assert market_weight(result, MarketCode.KR) == pytest.approx(0.30)
    assert market_weight(result, MarketCode.A) == pytest.approx(0.20)
    assert market_weight(result, MarketCode.JP) == pytest.approx(0.15)


def test_structurally_absent_markets_reweight_but_failed_market_does_not() -> None:
    industry = make_industry((MarketCode.US, MarketCode.A), per_market=4)
    quotes = quotes_for(
        industry,
        {MarketCode.US: 2.0, MarketCode.A: 4.0},
        unavailable_markets={MarketCode.A},
    )

    result = IndustryIndexEngine().calculate(industry, category="高速互联", quotes=quotes)

    assert market_weight(result, MarketCode.US) == pytest.approx(0.35 / 0.65)
    assert market_weight(result, MarketCode.A) == pytest.approx(0.30 / 0.65)
    assert result.summary.coverage_pct == pytest.approx(100 * 0.35 / 0.65)
    assert result.summary.missing_markets == [MarketCode.A]
    assert result.summary.stamp.availability is DataAvailability.UNAVAILABLE
    assert result.summary.value is None
    assert result.summary.change_pct is None


def test_single_constituent_weight_is_capped_at_fifteen_percent() -> None:
    industry = make_industry(
        (MarketCode.US,),
        per_market=10,
        roles=("core", "core", "secondary", "secondary", "secondary", "secondary", "secondary", "secondary", "secondary", "secondary"),
    )
    quotes = quotes_for(industry, {MarketCode.US: 1.0})

    result = IndustryIndexEngine().calculate(industry, category="算力芯片", quotes=quotes)
    weights = [item.weight or 0 for item in result.constituents]

    assert max(weights) == pytest.approx(0.15)
    assert sum(weights) == pytest.approx(1.0)
    assert result.summary.coverage_pct == pytest.approx(100)


def test_cap_shortfall_is_redistributed_across_markets_without_diluting_return() -> None:
    us = CatalogConstituent(
        instrument=InstrumentId(market=MarketCode.US, symbol="US1"),
        name="US 标的 1",
        role="core",
    )
    a_stocks = tuple(
        CatalogConstituent(
            instrument=InstrumentId(market=MarketCode.A, symbol=f"A{index}"),
            name=f"A 标的 {index}",
            role="core",
        )
        for index in range(1, 7)
    )
    industry = IndustryDefinition(
        id="cross-market-cap",
        name="跨市场上限测试",
        constituents=(us, *a_stocks),
        official_indices={},
    )
    quotes = quotes_for(
        industry,
        {MarketCode.US: 10.0, MarketCode.A: 10.0},
    )

    result = IndustryIndexEngine().calculate(industry, category="高速互联", quotes=quotes)
    weights = [item.weight or 0 for item in result.constituents]

    assert max(weights) == pytest.approx(0.15)
    assert sum(weights) == pytest.approx(1.0)
    assert market_weight(result, MarketCode.US) == pytest.approx(0.15)
    assert result.summary.coverage_pct == pytest.approx(100)
    assert result.summary.change_pct == pytest.approx(10.0)
    assert result.summary.value == pytest.approx(1100.0)


def test_small_basket_relaxes_weight_cap_and_remains_available() -> None:
    industry = make_industry((MarketCode.US,), per_market=4)
    quotes = quotes_for(industry, {MarketCode.US: 10.0})

    result = IndustryIndexEngine().calculate(industry, category="卫星", quotes=quotes)

    assert sum(item.weight or 0 for item in result.constituents) == pytest.approx(1.0)
    assert max(item.weight or 0 for item in result.constituents) == pytest.approx(0.25)
    assert result.summary.stamp.availability is DataAvailability.LIVE
    assert result.summary.change_pct == pytest.approx(10.0)
    assert result.summary.value == pytest.approx(1100.0)
