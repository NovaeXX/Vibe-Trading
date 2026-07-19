from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from novae_api.models.common import CacheState, DataMeta, MarketPhase, RiskGate
from novae_api.models.market import KlineBar, Quote
from novae_api.models.ranking import RankingRow
from novae_api.models.radar import (
    MarketHeatSnapshot,
    MarketHeatState,
    OpportunityScoreSnapshot,
)


def test_data_meta_requires_timezone_and_preserves_source_state() -> None:
    meta = DataMeta(
        source="tencent",
        as_of=datetime(2026, 7, 12, 2, 30, tzinfo=timezone.utc),
        trade_date=date(2026, 7, 10),
        market_phase=MarketPhase.HOLIDAY,
        cache_state=CacheState.FRESH,
        warnings=[],
    )

    assert meta.source == "tencent"
    assert meta.as_of.tzinfo is timezone.utc

    with pytest.raises(ValidationError, match="timezone"):
        DataMeta(
            source="tencent",
            as_of=datetime(2026, 7, 12, 2, 30),
            trade_date=date(2026, 7, 10),
            market_phase=MarketPhase.HOLIDAY,
            cache_state=CacheState.FRESH,
        )


def test_quote_keeps_missing_market_values_as_none() -> None:
    quote = Quote(code="600000", name="浦发银行", price=12.34, pct=None)

    assert quote.pct is None
    assert quote.volume is None
    assert quote.amount is None
    assert quote.turnover is None


def test_kline_and_ranking_contracts_validate_boundaries() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        KlineBar(
            timestamp=datetime(2026, 7, 10, 9, 31),
            open=10.0,
            high=10.2,
            low=9.9,
            close=10.1,
            volume=1000,
        )

    row = RankingRow(
        rank=1,
        code="600000",
        name="浦发银行",
        score=82.5,
        confidence=73.0,
        risk_gate=RiskGate.PASSED,
        factors={"动量": 16.0, "历史表现": None},
        missing_fields=["history_sample"],
    )

    assert row.factors["历史表现"] is None

    with pytest.raises(ValidationError):
        RankingRow(
            rank=1,
            code="600000",
            name="浦发银行",
            score=101,
            confidence=73,
            risk_gate=RiskGate.PASSED,
            factors={},
        )


def test_shadow_opportunity_and_market_heat_contracts_keep_safety_bounds() -> None:
    opportunity = OpportunityScoreSnapshot(
        base_value_score=70,
        intraday_opportunity_score=90,
        intraday_adjustment=5,
        current_opportunity_score=75,
        intraday_coverage_pct=80,
    )
    heat = MarketHeatSnapshot(
        score=62,
        state=MarketHeatState.ACTIVE,
        components={"breadth": 68, "median_return": 57},
        coverage_pct=80,
    )

    assert opportunity.current_opportunity_score == 75
    assert heat.state is MarketHeatState.ACTIVE

    with pytest.raises(ValidationError):
        OpportunityScoreSnapshot(
            base_value_score=70,
            intraday_opportunity_score=100,
            intraday_adjustment=8.01,
            current_opportunity_score=78.01,
        )
