from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from novae_api.models.global_observation import (
    AiIndustryCategory,
    DataAvailability,
    DataStamp,
    DataWarning,
    GlobalObservationSnapshot,
    IndustryMarketSummary,
    IndustryIndexSummary,
    ObservationValue,
)
from novae_api.models.instruments import MarketCode


def live_stamp() -> DataStamp:
    return DataStamp(
        source="official-index",
        as_of=datetime(2026, 7, 15, 2, 30, tzinfo=timezone.utc),
        availability=DataAvailability.LIVE,
    )


def test_data_stamp_requires_timezone_when_timestamp_is_present() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        DataStamp(
            source="official-index",
            as_of=datetime(2026, 7, 15, 2, 30),
            availability=DataAvailability.LIVE,
        )


def test_snapshot_keeps_missing_values_and_rejects_duplicate_markets() -> None:
    stamp = live_stamp()
    missing = ObservationValue(
        id="vix",
        name="恐慌指数",
        value=None,
        change_pct=None,
        stamp=DataStamp(
            source="cboe",
            as_of=None,
            availability=DataAvailability.UNAVAILABLE,
            message="数据源暂不可用",
        ),
    )
    market_index = ObservationValue(
        id="shanghai",
        name="上证指数",
        value=3510.2,
        change_pct=0.8,
        market=MarketCode.A,
        stamp=stamp,
    )
    cpo = IndustryIndexSummary(
        id="cpo",
        name="CPO",
        value=1088.2,
        change_pct=3.1,
        stamp=stamp,
        category="高速互联",
        method="novae_basket",
        markets=[MarketCode.US, MarketCode.A],
        market_summaries=[
            IndustryMarketSummary(
                id="cpo:A",
                name="CPO",
                value=1094.0,
                change_pct=3.4,
                stamp=stamp,
                market=MarketCode.A,
                coverage_pct=100,
            ),
        ],
    )
    snapshot = GlobalObservationSnapshot(
        generated_at=datetime(2026, 7, 15, 2, 31, tzinfo=timezone.utc),
        macro_factors=[missing, market_index],
        global_industries=[],
        ai_chain_index=cpo,
        ai_categories=[
            AiIndustryCategory(id="high-speed-interconnect", name="高速互联", industries=[cpo]),
        ],
        warnings=[DataWarning(scope="macro", code="source_unavailable", message="VIX 暂不可用")],
    )

    assert snapshot.macro_factors[0].value is None
    assert snapshot.model_dump(mode="json")["macro_factors"][1]["market"] == "A"
    assert snapshot.ai_categories[0].industries[0].markets == [MarketCode.US, MarketCode.A]
    assert snapshot.ai_chain_index is not None
    assert snapshot.ai_chain_index.id == "cpo"
    assert snapshot.model_dump(mode="json")["ai_categories"][0]["industries"][0]["market_summaries"][0]["market"] == "A"

    with pytest.raises(ValidationError, match="duplicate market"):
        IndustryIndexSummary(
            id="cpo",
            name="CPO",
            value=1088.2,
            change_pct=3.1,
            stamp=stamp,
            category="高速互联",
            method="novae_basket",
            markets=[MarketCode.US, MarketCode.US],
        )
