from dataclasses import dataclass, fields
from enum import Enum

from novae_api.models.common import RiskGate
from novae_api.models.market import KlineBar, Quote
from novae_api.models.radar import EntryPlan, EntryState, TechnicalSnapshot
from novae_api.scoring.risk_gate import RiskAssessment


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
    if risk.gate is RiskGate.BLOCKED:
        return EntryPlan(
            state=EntryState.BLOCKED,
            trigger="风险闸门解除后重新评估",
            rationale="存在阻断级风险，不进入交易池。",
        )
    if technical is None or quote.price is None or len(bars) < 20:
        return EntryPlan(
            state=EntryState.INSUFFICIENT_DATA,
            trigger="补齐至少20根日K后再评估",
            rationale="均线、ATR或当前价格数据不足。",
        )

    price = quote.price
    at_limit_up = (
        quote.limit_up is not None and price >= quote.limit_up * 0.995
    ) or (quote.limit_up is None and quote.pct is not None and quote.pct >= 8.5)
    entry_low = max(
        technical.support,
        min(technical.ma5, technical.ma10) - technical.atr14 * 0.5,
    )
    entry_high = min(
        technical.resistance,
        max(technical.ma5, technical.ma10) + technical.atr14 * 0.25,
    )
    entry_high = max(entry_low, entry_high)
    stop_loss = max(0.01, technical.support - technical.atr14 * 0.5)
    entry_low = round(entry_low, 2)
    entry_high = round(entry_high, 2)
    stop_loss = round(stop_loss, 2)
    entry_mid = (entry_low + entry_high) / 2
    risk_per_share = entry_mid - stop_loss
    target_low = None
    target_high = None
    risk_reward_ratio = None
    if risk_per_share > 0:
        target_low = round(
            max(
                entry_high + 0.01,
                min(technical.resistance, entry_mid + 1.5 * risk_per_share),
            ),
            2,
        )
        target_high = round(
            max(
                target_low,
                min(
                    technical.resistance + 0.5 * technical.atr14,
                    entry_mid + 2.5 * risk_per_share,
                ),
            ),
            2,
        )
        risk_reward_ratio = round((target_low - entry_mid) / risk_per_share, 2)

    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    prior_volumes = [bar.volume for bar in ordered[-6:-1]]
    average_volume = sum(prior_volumes) / len(prior_volumes) if prior_volumes else 0
    volume_confirmed = bool(average_volume and ordered[-1].volume >= average_volume * 1.2)

    if at_limit_up:
        state = EntryState.DO_NOT_CHASE
        rationale = "价格接近涨停或当日急涨，等待回落到均线区间。"
    elif price > entry_high + technical.atr14 * 0.5:
        state = EntryState.WAIT_PULLBACK
        rationale = "价格偏离均线和ATR区间，等待回踩。"
    elif (
        entry_low <= price <= entry_high
        and volume_confirmed
        and technical.trend_score >= 60
        and risk.gate is RiskGate.PASSED
    ):
        state = EntryState.READY
        rationale = "价格位于均线支撑区，趋势和成交量同时确认。"
    else:
        state = EntryState.WAIT_CONFIRMATION
        rationale = "价格接近观察区，但量能、趋势或风险核验尚未同时满足。"

    if risk_per_share <= 0 and state is EntryState.READY:
        state = EntryState.WAIT_CONFIRMATION
        rationale = "入场区间与止损位无法形成有效风险距离，需要重新确认。"

    return EntryPlan(
        state=state,
        entry_low=entry_low,
        entry_high=entry_high,
        stop_loss=stop_loss,
        target_low=target_low,
        target_high=target_high,
        risk_reward_ratio=risk_reward_ratio,
        trigger="进入观察区且成交量达到近5日均量的1.2倍",
        rationale=rationale,
    )
