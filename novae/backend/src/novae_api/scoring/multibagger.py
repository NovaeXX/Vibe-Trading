from collections import Counter
from dataclasses import dataclass, fields
from enum import Enum

from novae_api.models.common import RiskGate
from novae_api.models.fundamentals import FundamentalProfile, GrowthStage
from novae_api.scoring.radar import clamp
from novae_api.scoring.risk_gate import RiskAssessment, RiskInputs, assess_risk


class PotentialDimension(str, Enum):
    INDUSTRY_SPACE = "industry_space"
    GROWTH_QUALITY = "growth_quality"
    FINANCIAL_SAFETY = "financial_safety"
    VALUATION_SPACE = "valuation_space"
    COMPETITIVE_ADVANTAGE = "competitive_advantage"
    CATALYST = "catalyst"
    TREND_CONFIRMATION = "trend_confirmation"


POTENTIAL_WEIGHTS: dict[PotentialDimension, int] = {
    PotentialDimension.INDUSTRY_SPACE: 20,
    PotentialDimension.GROWTH_QUALITY: 20,
    PotentialDimension.FINANCIAL_SAFETY: 15,
    PotentialDimension.VALUATION_SPACE: 15,
    PotentialDimension.COMPETITIVE_ADVANTAGE: 10,
    PotentialDimension.CATALYST: 10,
    PotentialDimension.TREND_CONFIRMATION: 10,
}


@dataclass(frozen=True, slots=True)
class PotentialSignals:
    industry_space: float | None = None
    growth_quality: float | None = None
    financial_safety: float | None = None
    valuation_space: float | None = None
    competitive_advantage: float | None = None
    catalyst: float | None = None
    trend_confirmation: float | None = None

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if value is not None and not 0 <= value <= 100:
                raise ValueError(f"{field.name} must be between 0 and 100")

    def as_dict(self) -> dict[str, float | None]:
        return {field.name: getattr(self, field.name) for field in fields(self)}


@dataclass(frozen=True, slots=True)
class PotentialScore:
    score: float
    contributions: dict[str, float]
    missing_dimensions: list[str]


@dataclass(frozen=True, slots=True)
class PotentialRiskInputs:
    base: RiskInputs
    debt_ratio: float | None
    operating_cash_flow: float | None
    net_profit: float | None
    revenue_yoy: float | None


def score_potential(signals: PotentialSignals) -> PotentialScore:
    values = signals.as_dict()
    contributions: dict[str, float] = {}
    missing: list[str] = []
    for dimension, weight in POTENTIAL_WEIGHTS.items():
        value = values[dimension.value]
        if value is None:
            contributions[dimension.value] = 0
            missing.append(dimension.value)
        else:
            contributions[dimension.value] = round(value * weight / 100, 2)
    return PotentialScore(
        score=round(sum(contributions.values()), 2),
        contributions=contributions,
        missing_dimensions=missing,
    )


def potential_confidence(signals: PotentialSignals, *, financial_periods: int) -> float:
    values = signals.as_dict()
    completeness = sum(
        weight
        for dimension, weight in POTENTIAL_WEIGHTS.items()
        if values[dimension.value] is not None
    )
    period_score = min(100, max(0, financial_periods) / 8 * 100)
    available = [value for value in values.values() if value is not None]
    if not available:
        consistency = 0
    elif len(available) == 1:
        consistency = 50
    else:
        buckets = Counter(
            "positive" if value >= 55 else "negative" if value <= 45 else "neutral"
            for value in available
        )
        consistency = max(buckets.values()) / len(available) * 100
    return round(completeness * 0.7 + period_score * 0.15 + consistency * 0.15, 1)


def classify_growth_stage(profile: FundamentalProfile) -> GrowthStage:
    if (
        profile.financial_periods < 2
        or (profile.revenue_yoy is None and profile.net_profit_yoy is None)
    ):
        return GrowthStage.INSUFFICIENT_DATA
    revenue_growth = profile.revenue_yoy
    profit_growth = profile.net_profit_yoy
    if (
        (profile.net_profit is not None and profile.net_profit < 0)
        or (revenue_growth is not None and revenue_growth < 0 and profit_growth is not None and profit_growth < 0)
    ):
        return GrowthStage.REPAIR
    if (
        revenue_growth is not None
        and profit_growth is not None
        and revenue_growth >= 20
        and profit_growth >= 25
        and (profile.operating_cash_flow is None or profile.operating_cash_flow >= 0)
    ):
        return GrowthStage.ACCELERATING
    if (
        revenue_growth is not None
        and profit_growth is not None
        and revenue_growth >= 10
        and profit_growth >= 10
    ):
        return GrowthStage.EXPANDING
    return GrowthStage.MATURE


def assess_potential_risk(inputs: PotentialRiskInputs) -> RiskAssessment:
    base = assess_risk(inputs.base)
    flags = list(base.flags)
    gate = base.gate
    if inputs.operating_cash_flow is not None and inputs.operating_cash_flow < 0:
        flags.append("经营现金流为负")
        if gate is RiskGate.PASSED:
            gate = RiskGate.CAUTION
    if inputs.debt_ratio is not None and inputs.debt_ratio >= 75:
        flags.append("资产负债率偏高")
        if gate is RiskGate.PASSED:
            gate = RiskGate.CAUTION
    if (
        inputs.net_profit is not None
        and inputs.net_profit < 0
        and inputs.revenue_yoy is not None
        and inputs.revenue_yoy < 0
    ):
        flags.append("亏损且收入下滑")
        gate = RiskGate.BLOCKED
    return RiskAssessment(
        gate=gate,
        flags=list(dict.fromkeys(flags)),
        data_complete=base.data_complete,
    )


def score_growth_quality(profile: FundamentalProfile) -> float | None:
    if profile.revenue_yoy is None and profile.net_profit_yoy is None:
        return None
    score = 0.0
    if profile.revenue_yoy is not None:
        score += clamp(50 + profile.revenue_yoy * 1.2) * 0.4
    if profile.net_profit_yoy is not None:
        score += clamp(50 + profile.net_profit_yoy) * 0.4
    if profile.net_margin is not None:
        score += clamp(profile.net_margin * 4) * 0.2
    return round(clamp(score), 2)


def score_financial_safety(profile: FundamentalProfile) -> float | None:
    if (
        profile.debt_ratio is None
        and profile.ocf_to_profit is None
        and profile.current_ratio is None
    ):
        return None
    score = 0.0
    if profile.debt_ratio is not None:
        debt_score = (
            100
            if profile.debt_ratio <= 35
            else 75
            if profile.debt_ratio <= 55
            else 45
            if profile.debt_ratio <= 75
            else 15
        )
        score += debt_score * 0.4
    if profile.ocf_to_profit is not None:
        cash_score = clamp(profile.ocf_to_profit)
        score += cash_score * 0.4
    if profile.current_ratio is not None:
        ratio_score = clamp(profile.current_ratio / 2 * 100)
        score += ratio_score * 0.2
    return round(clamp(score), 2)


def score_valuation_space(profile: FundamentalProfile) -> float | None:
    if profile.pe_ttm is None and profile.pb is None and profile.market_cap is None:
        return None
    score = 0.0
    if profile.pe_ttm is not None:
        pe = profile.pe_ttm
        pe_score = 10 if pe <= 0 else 90 if pe <= 25 else 70 if pe <= 45 else 40 if pe <= 80 else 15
        if profile.net_profit_yoy is not None and profile.net_profit_yoy > 20 and 0 < pe <= 60:
            pe_score = min(100, pe_score + 10)
        score += pe_score * 0.4
    if profile.pb is not None:
        pb_score = 90 if profile.pb <= 3 else 70 if profile.pb <= 6 else 40 if profile.pb <= 10 else 15
        score += pb_score * 0.25
    if profile.market_cap is not None:
        billion = profile.market_cap / 100_000_000
        cap_score = 45 if billion < 20 else 80 if billion < 80 else 90 if billion < 300 else 70 if billion < 800 else 40
        score += cap_score * 0.35
    return round(clamp(score), 2)


def score_competitive_advantage(profile: FundamentalProfile) -> float | None:
    if all(
        value is None
        for value in (profile.gross_margin, profile.roe, profile.rd_ratio, profile.net_margin)
    ):
        return None
    score = 0.0
    if profile.gross_margin is not None:
        score += clamp(profile.gross_margin * 2) * 0.35
    if profile.roe is not None:
        score += clamp(profile.roe * 5) * 0.3
    if profile.rd_ratio is not None:
        score += clamp(profile.rd_ratio * 8) * 0.2
    if profile.net_margin is not None:
        score += clamp(profile.net_margin * 4) * 0.15
    return round(clamp(score), 2)

