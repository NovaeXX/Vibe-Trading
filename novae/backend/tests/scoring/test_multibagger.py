from datetime import date

from novae_api.models.common import RiskGate
from novae_api.models.fundamentals import FundamentalProfile, GrowthStage
from novae_api.scoring.multibagger import (
    POTENTIAL_WEIGHTS,
    PotentialDimension,
    PotentialRiskInputs,
    PotentialSignals,
    assess_potential_risk,
    classify_growth_stage,
    potential_confidence,
    score_potential,
)
from novae_api.scoring.risk_gate import RiskInputs


def profile(**overrides) -> FundamentalProfile:
    values = {
        "report_period": date(2026, 3, 31),
        "financial_periods": 8,
        "revenue_yoy": 25,
        "net_profit_yoy": 35,
        "gross_margin": 45,
        "net_margin": 18,
        "debt_ratio": 35,
        "current_ratio": 1.8,
        "ocf_to_profit": 120,
        "roe": 16,
        "rd_ratio": 8,
        "pe_ttm": 28,
        "pb": 4,
        "market_cap": 30_000_000_000,
        "revenue": 10_000_000_000,
        "net_profit": 1_800_000_000,
        "operating_cash_flow": 2_160_000_000,
        "missing_fields": [],
    }
    values.update(overrides)
    return FundamentalProfile(**values)


def aligned_signals(value: float) -> PotentialSignals:
    return PotentialSignals(
        industry_space=value,
        growth_quality=value,
        financial_safety=value,
        valuation_space=value,
        competitive_advantage=value,
        catalyst=value,
        trend_confirmation=value,
    )


def test_potential_weights_cover_seven_dimensions_and_sum_to_100() -> None:
    assert set(POTENTIAL_WEIGHTS) == set(PotentialDimension)
    assert len(POTENTIAL_WEIGHTS) == 7
    assert sum(POTENTIAL_WEIGHTS.values()) == 100


def test_missing_growth_data_does_not_redistribute_weight() -> None:
    signals = PotentialSignals(
        industry_space=100,
        growth_quality=None,
        financial_safety=100,
        valuation_space=100,
        competitive_advantage=100,
        catalyst=100,
        trend_confirmation=100,
    )

    result = score_potential(signals)

    assert result.score == 80
    assert result.missing_dimensions == [PotentialDimension.GROWTH_QUALITY.value]


def test_potential_confidence_does_not_copy_composite_score() -> None:
    assert potential_confidence(aligned_signals(80), financial_periods=8) == 100
    assert potential_confidence(aligned_signals(20), financial_periods=8) == 100


def test_growth_stage_comes_from_financials_not_price_momentum() -> None:
    assert classify_growth_stage(profile()) is GrowthStage.ACCELERATING
    assert classify_growth_stage(
        profile(revenue_yoy=None, net_profit_yoy=None, financial_periods=1)
    ) is GrowthStage.INSUFFICIENT_DATA
    assert classify_growth_stage(
        profile(revenue_yoy=-8, net_profit_yoy=-20, net_profit=-100)
    ) is GrowthStage.REPAIR


def test_negative_cash_flow_and_high_debt_enter_risk_gate() -> None:
    risk = assess_potential_risk(
        PotentialRiskInputs(
            base=RiskInputs(risk_data_complete=True),
            debt_ratio=82,
            operating_cash_flow=-100,
            net_profit=80,
            revenue_yoy=5,
        )
    )

    assert risk.gate is RiskGate.CAUTION
    assert "经营现金流为负" in risk.flags
    assert "资产负债率偏高" in risk.flags


def test_base_blocking_risk_still_overrides_fundamental_score() -> None:
    risk = assess_potential_risk(
        PotentialRiskInputs(
            base=RiskInputs(major_reduction=True, risk_data_complete=True),
            debt_ratio=20,
            operating_cash_flow=100,
            net_profit=80,
            revenue_yoy=30,
        )
    )

    assert risk.gate is RiskGate.BLOCKED
    assert "重大减持" in risk.flags

