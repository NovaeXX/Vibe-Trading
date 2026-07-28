from dataclasses import dataclass

from novae_api.models.common import RiskGate
from novae_api.models.market import Quote
from novae_api.models.radar import EntryPlan, EntryState, TechnicalSnapshot
from novae_api.scoring.radar import clamp


@dataclass(frozen=True, slots=True)
class TimingEvaluation:
    timing_score: float | None
    candidate_state: EntryState
    rationale: str


@dataclass(frozen=True, slots=True)
class OpportunityScore:
    base_score: float
    intraday_score: float | None
    adjustment: float
    current_score: float


@dataclass(frozen=True, slots=True)
class IntradayOpportunityScore:
    score: float | None
    components: dict[str, float | None]
    contributions: dict[str, float]
    coverage_pct: float
    weights: dict[str, int]


INTRADAY_WEIGHTS: dict[str, int] = {
    "price_location": 35,
    "relative_strength": 25,
    "volume_quality": 20,
    "fund_flow": 20,
}
READY_TIMING_SCORE = 65
READY_TREND_SCORE = 55


def combine_opportunity_scores(
    base_score: float,
    intraday_score: float | None,
) -> OpportunityScore:
    base = round(clamp(base_score), 2)
    if intraday_score is None:
        return OpportunityScore(base, None, 0.0, base)
    intraday = round(clamp(intraday_score), 2)
    candidate = base * 0.75 + intraday * 0.25
    current = round(clamp(candidate, base - 8, base + 8), 2)
    return OpportunityScore(
        base_score=base,
        intraday_score=intraday,
        adjustment=round(current - base, 2),
        current_score=current,
    )


def score_intraday_opportunity(
    plan: EntryPlan,
    technical: TechnicalSnapshot | None,
    quote: Quote | None,
    *,
    relative_strength_score: float | None,
    fund_flow_score: float | None,
) -> IntradayOpportunityScore:
    price_location = None
    if (
        technical is not None
        and quote is not None
        and quote.price is not None
        and plan.entry_low is not None
        and plan.entry_high is not None
    ):
        price_location = _price_location_score(
            quote.price,
            plan,
            technical.atr14,
        )
    volume_quality = (
        _volume_confirmation_score(quote.volume_ratio)
        if quote is not None and quote.volume_ratio is not None
        else None
    )
    components = {
        "price_location": price_location,
        "relative_strength": (
            clamp(relative_strength_score)
            if relative_strength_score is not None
            else None
        ),
        "volume_quality": volume_quality,
        "fund_flow": clamp(fund_flow_score) if fund_flow_score is not None else None,
    }
    contributions = {
        name: round((value or 0) * INTRADAY_WEIGHTS[name] / 100, 4)
        for name, value in components.items()
    }
    available_weight = sum(
        INTRADAY_WEIGHTS[name]
        for name, value in components.items()
        if value is not None
    )
    score = (
        round(sum(contributions.values()) / available_weight * 100, 2)
        if available_weight >= 60
        else None
    )
    return IntradayOpportunityScore(
        score=score,
        components=components,
        contributions=contributions,
        coverage_pct=float(available_weight),
        weights=dict(INTRADAY_WEIGHTS),
    )


def _has_required_data(
    plan: EntryPlan,
    technical: TechnicalSnapshot | None,
    quote: Quote | None,
) -> bool:
    if technical is None or quote is None or quote.price is None:
        return False
    if (
        plan.entry_low is None
        or plan.entry_high is None
        or plan.risk_reward_ratio is None
    ):
        return False
    return plan.entry_low <= plan.entry_high and technical.atr14 > 0


def _price_location_score(price: float, plan: EntryPlan, atr: float) -> float:
    assert plan.entry_low is not None
    assert plan.entry_high is not None
    if plan.entry_low <= price <= plan.entry_high:
        return 100.0
    if price < plan.entry_low:
        return clamp(100 - (plan.entry_low - price) / atr * 20)
    return clamp(100 - (price - plan.entry_high) / atr * 75)


def _volume_confirmation_score(volume_ratio: float) -> float:
    if volume_ratio <= 1:
        return clamp(volume_ratio * 60)
    return clamp(60 + (volume_ratio - 1) / 1.5 * 40)


def _intraday_structure_score(quote: Quote) -> float:
    assert quote.price is not None
    assert quote.open is not None
    assert quote.high is not None
    assert quote.low is not None
    position = (quote.price - quote.low) / (quote.high - quote.low)
    position_score = clamp(100 - abs(position - 0.45) * 100)
    move_from_open = (quote.price / quote.open - 1) * 100
    open_score = clamp(100 - abs(move_from_open - 0.5) * 12)
    return clamp(position_score * 0.7 + open_score * 0.3)


def _live_liquidity_score(amount: float, turnover: float) -> float:
    amount_score = clamp(amount / 1_000_000_000 * 100)
    high_turnover_penalty = max(turnover - 8, 0) * 4
    return clamp(amount_score - high_turnover_penalty)


def _is_limit_up(quote: Quote) -> bool:
    return (quote.pct is not None and quote.pct >= 8.5) or (
        quote.price is not None
        and quote.limit_up is not None
        and quote.price >= quote.limit_up * 0.995
    )


def evaluate_intraday_timing(
    plan: EntryPlan,
    technical: TechnicalSnapshot | None,
    quote: Quote | None,
    risk_gate: RiskGate,
) -> TimingEvaluation:
    if risk_gate is RiskGate.BLOCKED:
        immediate_state = EntryState.BLOCKED
    elif quote is not None and _is_limit_up(quote):
        immediate_state = EntryState.DO_NOT_CHASE
    else:
        immediate_state = None

    if not _has_required_data(plan, technical, quote):
        if immediate_state is EntryState.BLOCKED:
            return TimingEvaluation(None, immediate_state, "存在阻断级风险，暂不评估入场。")
        if immediate_state is EntryState.DO_NOT_CHASE:
            return TimingEvaluation(None, immediate_state, "价格接近涨停或当日涨幅过高，暂不追价。")
        return TimingEvaluation(None, EntryState.INSUFFICIENT_DATA, "盘中报价或交易计划数据不足。")

    assert quote is not None
    assert quote.price is not None
    assert plan.entry_low is not None
    assert plan.entry_high is not None
    assert plan.risk_reward_ratio is not None
    assert technical is not None

    components: list[tuple[float, int]] = [
        (_price_location_score(quote.price, plan, technical.atr14), 40),
    ]
    if quote.volume_ratio is not None:
        components.append((_volume_confirmation_score(quote.volume_ratio), 25))
    if (
        quote.open is not None
        and quote.high is not None
        and quote.low is not None
        and quote.high > quote.low
        and quote.low <= quote.price <= quote.high
        and quote.low <= quote.open <= quote.high
    ):
        components.append((_intraday_structure_score(quote), 20))
    if quote.amount is not None and quote.turnover is not None:
        components.append((_live_liquidity_score(quote.amount, quote.turnover), 15))

    available_weight = sum(weight for _, weight in components)
    score = round(
        clamp(sum(value * weight for value, weight in components) / available_weight),
        2,
    )

    if immediate_state is EntryState.BLOCKED:
        return TimingEvaluation(score, immediate_state, "存在阻断级风险，暂不评估入场。")
    if immediate_state is EntryState.DO_NOT_CHASE:
        return TimingEvaluation(score, immediate_state, "价格接近涨停或当日涨幅过高，暂不追价。")

    if quote.price > plan.entry_high:
        return TimingEvaluation(score, EntryState.WAIT_PULLBACK, "价格高于观察区，等待回到计划区间。")
    if (
        plan.confirmation_price is not None
        and quote.price < plan.confirmation_price
    ):
        return TimingEvaluation(score, EntryState.WAIT_CONFIRMATION, "等待价格完成结构突破。")
    if (
        plan.minimum_volume_ratio is not None
        and (
            quote.volume_ratio is None
            or quote.volume_ratio < plan.minimum_volume_ratio
        )
    ):
        return TimingEvaluation(score, EntryState.WAIT_CONFIRMATION, "等待突破量能确认。")
    if (
        plan.entry_low <= quote.price <= plan.entry_high
        and available_weight >= 65
        and score >= READY_TIMING_SCORE
        and technical.trend_score >= READY_TREND_SCORE
        and (quote.volume_ratio is None or quote.volume_ratio >= 0.2)
        and risk_gate is RiskGate.PASSED
        and plan.risk_reward_ratio >= 1.5
    ):
        return TimingEvaluation(score, EntryState.READY, "价格、趋势、量能与风险条件同时满足。")
    return TimingEvaluation(score, EntryState.WAIT_CONFIRMATION, "等待价格、趋势、量能或风险条件确认。")
