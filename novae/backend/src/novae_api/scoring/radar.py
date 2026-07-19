from dataclasses import dataclass, fields
from enum import Enum

from novae_api.models.common import RiskGate
from novae_api.models.market import KlineBar, Quote
from novae_api.models.radar import EntryPlan, EntryState, TechnicalSnapshot
from novae_api.scoring.risk_gate import RiskAssessment
from novae_api.services.technical_indicators import TechnicalIndicatorService


_TECHNICAL_INDICATORS = TechnicalIndicatorService()


class RadarDimension(str, Enum):
    MOMENTUM = "momentum"
    SECTOR_STRENGTH = "sector_strength"
    FUND_FLOW = "fund_flow"
    TREND_STRUCTURE = "trend_structure"
    HISTORICAL_PERFORMANCE = "historical_performance"
    CATALYST = "catalyst"
    LIQUIDITY = "liquidity"


RADAR_WEIGHTS: dict[RadarDimension, int] = {
    RadarDimension.MOMENTUM: 20,
    RadarDimension.SECTOR_STRENGTH: 15,
    RadarDimension.FUND_FLOW: 15,
    RadarDimension.TREND_STRUCTURE: 15,
    RadarDimension.HISTORICAL_PERFORMANCE: 15,
    RadarDimension.CATALYST: 10,
    RadarDimension.LIQUIDITY: 10,
}


@dataclass(frozen=True, slots=True)
class RadarSignals:
    momentum: float | None = None
    sector_strength: float | None = None
    fund_flow: float | None = None
    trend_structure: float | None = None
    historical_performance: float | None = None
    catalyst: float | None = None
    liquidity: float | None = None

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if value is not None and not 0 <= value <= 100:
                raise ValueError(f"{field.name} must be between 0 and 100")

    def as_dict(self) -> dict[str, float | None]:
        return {field.name: getattr(self, field.name) for field in fields(self)}


@dataclass(frozen=True, slots=True)
class RadarScore:
    score: float
    contributions: dict[str, float]
    missing_dimensions: list[str]


def clamp(value: float, low: float = 0, high: float = 100) -> float:
    return max(low, min(high, value))


def score_radar(signals: RadarSignals) -> RadarScore:
    values = signals.as_dict()
    contributions: dict[str, float] = {}
    missing: list[str] = []
    for dimension, weight in RADAR_WEIGHTS.items():
        value = values[dimension.value]
        if value is None:
            contributions[dimension.value] = 0
            missing.append(dimension.value)
        else:
            contributions[dimension.value] = round(value * weight / 100, 2)
    available_weight = sum(
        weight
        for dimension, weight in RADAR_WEIGHTS.items()
        if values[dimension.value] is not None
    )
    weighted_sum = sum(contributions.values())
    normalized = weighted_sum / available_weight * 100 if available_weight else 0
    coverage = available_weight / 100
    final_score = clamp(normalized * (0.70 + 0.30 * coverage))
    return RadarScore(
        score=round(final_score, 2),
        contributions=contributions,
        missing_dimensions=missing,
    )


def score_momentum(quote: Quote) -> float | None:
    if quote.price is None or quote.pct is None:
        return None
    pct = quote.pct
    if pct < -7:
        score = 5
    elif pct < 0:
        score = 50 + pct * 5
    elif pct <= 5:
        score = 50 + pct * 8
    elif pct <= 8:
        score = 90 - (pct - 5) * 5
    else:
        score = 65 - min(20, (pct - 8) * 4)

    if quote.volume_ratio is not None:
        if 1.2 <= quote.volume_ratio <= 3:
            score += 8
        elif quote.volume_ratio > 5:
            score -= 8
    if quote.turnover is not None:
        if 1 <= quote.turnover <= 8:
            score += 5
        elif quote.turnover > 15:
            score -= 8
    return round(clamp(score), 2)


def score_liquidity(amount: float | None, turnover: float | None) -> float | None:
    if amount is None:
        return None
    if amount < 50_000_000:
        score = 0
    elif amount < 100_000_000:
        score = 40
    elif amount < 300_000_000:
        score = 60
    elif amount < 1_000_000_000:
        score = 80
    else:
        score = 90
    if turnover is not None:
        if 1 <= turnover <= 8:
            score += 5
        elif turnover > 15:
            score -= 10
    return round(clamp(score), 2)


def calculate_technical(bars: list[KlineBar]) -> TechnicalSnapshot:
    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    if len(ordered) >= 60:
        return _TECHNICAL_INDICATORS.calculate(
            "legacy",
            ordered,
            completed_through=ordered[-1].timestamp.date(),
        )
    if len(ordered) < 20:
        raise ValueError("at least 20 bars are required")
    closes = [bar.close for bar in ordered]
    ma5 = sum(closes[-5:]) / 5
    ma10 = sum(closes[-10:]) / 10
    ma20 = sum(closes[-20:]) / 20

    true_ranges: list[float] = []
    for index, bar in enumerate(ordered):
        previous_close = ordered[index - 1].close if index else bar.close
        true_ranges.append(
            max(
                bar.high - bar.low,
                abs(bar.high - previous_close),
                abs(bar.low - previous_close),
            )
        )
    atr14 = sum(true_ranges[-14:]) / min(14, len(true_ranges))
    support = min(bar.low for bar in ordered[-20:])
    resistance = max(bar.high for bar in ordered[-20:])

    trend_score = 50.0
    trend_score += 12 if ma5 >= ma10 else -12
    trend_score += 12 if ma10 >= ma20 else -12
    trend_score += 10 if closes[-1] >= ma5 else -10
    if len(ordered) >= 25:
        prior_ma20 = sum(closes[-25:-5]) / 20
        trend_score += 10 if ma20 >= prior_ma20 else -10
    return_20d = (closes[-1] / closes[-20] - 1) * 100
    trend_score += clamp(return_20d, -10, 10)

    return TechnicalSnapshot(
        ma5=round(ma5, 4),
        ma10=round(ma10, 4),
        ma20=round(ma20, 4),
        atr14=round(atr14, 4),
        support=round(support, 4),
        resistance=round(resistance, 4),
        trend_score=round(clamp(trend_score), 2),
    )


def build_entry_plan(
    technical: TechnicalSnapshot | None,
    bars: list[KlineBar],
    quote: Quote,
    risk: RiskAssessment,
) -> EntryPlan:
    from novae_api.scoring.technical_strategy import build_atr_trade_plan

    return build_atr_trade_plan(technical, bars, quote, risk)
