import json

import pytest

from novae_api.models.instruments import MarketCode
from novae_api.services.industry_catalog import (
    EXPECTED_AI_CATEGORY_NAMES,
    CatalogValidationError,
    load_industry_catalog,
)


def test_catalog_exposes_eight_ai_categories_and_key_subindustries() -> None:
    catalog = load_industry_catalog()

    assert [category.name for category in catalog.ai_categories] == list(EXPECTED_AI_CATEGORY_NAMES)
    assert len(catalog.ai_categories) == 8
    industries = {industry.id: industry for category in catalog.ai_categories for industry in category.industries}
    assert industries["cpo"].name == "CPO / 光模块"
    assert industries["hbm"].name == "HBM"
    assert {
        "ai-compute",
        "optical-module",
        "network-switch",
        "cooling",
    }.isdisjoint(industries)


def test_catalog_derives_markets_only_from_real_constituents() -> None:
    catalog = load_industry_catalog()
    industries = {industry.id: industry for category in catalog.ai_categories for industry in category.industries}

    cpo = industries["cpo"]
    assert cpo.markets == (MarketCode.US, MarketCode.A)
    assert MarketCode.KR not in cpo.markets
    assert MarketCode.JP not in cpo.markets

    hbm = industries["hbm"]
    assert MarketCode.US in hbm.markets
    assert MarketCode.A in hbm.markets
    assert MarketCode.KR in hbm.markets


def test_catalog_keeps_cross_listings_and_adds_current_industry_leaders() -> None:
    catalog = load_industry_catalog()
    industries = {
        industry.id: industry
        for industry in (
            *catalog.global_industries,
            *(item for category in catalog.ai_categories for item in category.industries),
        )
    }

    for industry_id in ("commercial-space", "satellite"):
        constituents = {
            (item.instrument.market, item.instrument.symbol)
            for item in industries[industry_id].constituents
        }
        assert (MarketCode.US, "SPCX") in constituents

    for industry_id in ("dram", "nand", "hbm", "storage", "semiconductor"):
        constituents = {
            (item.instrument.market, item.instrument.symbol)
            for item in industries[industry_id].constituents
        }
        assert (MarketCode.US, "SKHY") in constituents
        assert (MarketCode.KR, "000660") in constituents


def test_catalog_rejects_duplicate_constituents_within_an_industry(tmp_path) -> None:
    catalog_path = tmp_path / "invalid-catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "version": "1.0.0",
                "industries": [
                    {
                        "id": "gpu",
                        "name": "GPU",
                        "constituents": [
                            {"market": "US", "symbol": "NVDA", "name": "英伟达", "role": "core"},
                            {"market": "US", "symbol": "NVDA", "name": "英伟达", "role": "secondary"},
                        ],
                    },
                ],
                "global_industry_ids": [],
                "ai_categories": [
                    {
                        "id": "compute-chips",
                        "name": "算力芯片",
                        "industry_ids": ["gpu"],
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    with pytest.raises(CatalogValidationError, match="duplicate constituent"):
        load_industry_catalog(catalog_path)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("market", "EU", "invalid market"),
        ("name", "", "missing Chinese name"),
    ],
)
def test_catalog_rejects_invalid_market_and_missing_chinese_name(
    tmp_path,
    field: str,
    value: str,
    message: str,
) -> None:
    constituent = {"market": "US", "symbol": "NVDA", "name": "英伟达", "role": "core"}
    constituent[field] = value
    catalog_path = tmp_path / "invalid-catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "version": "1.0.0",
                "industries": [
                    {"id": "gpu", "name": "GPU", "constituents": [constituent]},
                ],
                "global_industry_ids": [],
                "ai_categories": [
                    {
                        "id": "compute-chips",
                        "name": "算力芯片",
                        "industry_ids": ["gpu"],
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    with pytest.raises(CatalogValidationError, match=message):
        load_industry_catalog(catalog_path)
