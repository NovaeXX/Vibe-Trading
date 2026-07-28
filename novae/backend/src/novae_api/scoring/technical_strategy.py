from __future__ import annotations

from dataclasses import dataclass

from novae_api.models.common import RiskGate
from novae_api.models.market import KlineBar, Quote
from novae_api.models.radar import (
    EntryPlan,
    EntryState,
    RsiState,
    TechnicalSnapshot,
    TradeSetup,
    TrendState,
)
from novae_api.scoring.radar import clamp
from novae_api.scoring.risk_gate import RiskAssessment


TECHNICAL_WEIGHTS: dict[str, int] = {
    "trend": 40,
    "rsi": 20,
    "atr_position": 15,
    "volatility_quality": 10,
    "fibonacci": 15,
}


@dataclass(frozen=True, slots=True)
class TechnicalStrategyScore:
    score: float
    components: dict[str, float]
    contributions: dict[str, float]
    setup_eligible: bool
    blockers: list[str]


def _trend_component(state: TrendState | None) -> float:
    return {
        TrendState.BULL: 100.0,
        TrendState.RANGE: 55.0,
        TrendState.BEAR: 15.0,
        None: 0.0,
    }[state]


def _rsi_component(state: RsiState | None, trend: TrendState | None) -> float:
    if state is None:
        return 0.0
    if trend is TrendState.BEAR:
        return {
            RsiState.EXTREME_OVERSOLD: 30.0,
            RsiState.RECOVERING: 25.0,
            RsiState.PULLBACK: 20.0,
            RsiState.STRONG: 15.0,
            RsiState.OVERHEATED: 5.0,
        }[state]
    return {
        RsiState.EXTREME_OVERSOLD: 55.0,
        RsiState.RECOVERING: 75.0,
        RsiState.PULLBACK: 100.0,
        RsiState.STRONG: 82.0,
        RsiState.OVERHEATED: 25.0,
    }[state]


def _atr_position_component(technical: TechnicalSnapshot, close: float) -> float:
    if technical.atr14 <= 0:
        return 0.0
    distance = abs(close - technical.ma20) / technical.atr14
    if close > technical.ma20 + technical.atr14 * 1.5:
        return clamp(35 - (distance - 1.5) * 25)
    if close < technical.ma20 - technical.atr14 * 1.5:
        return clamp(45 - (distance - 1.5) * 20)
    return clamp(100 - distance * 30)


def _volatility_quality_component(atr_percent: float | None) -> float:
    if atr_percent is None:
        return 0.0
    if 1.5 <= atr_percent <= 5:
        return 100.0
    if atr_percent < 1.5:
        return clamp(100 - (1.5 - atr_percent) * 35)
    return clamp(100 - (atr_percent - 5) * 16)


def score_technical_strategy(
    technical: TechnicalSnapshot,
    *,
    close: float,
) -> TechnicalStrategyScore:
    components = {
        "trend": _trend_component(technical.trend_state),
        "rsi": _rsi_component(technical.rsi_state, technical.trend_state),
        "atr_position": _atr_position_component(technical, close),
        "volatility_quality": _volatility_quality_component(
            technical.atr_percent
        ),
        "fibonacci": (
            technical.fibonacci_score
            if technical.fibonacci_score is not None
            else 50.0
        ),
    }
    contributions = {
        name: round(value * TECHNICAL_WEIGHTS[name] / 100, 4)
        for name, value in components.items()
    }
    blockers: list[str] = []
    if technical.trend_state is TrendState.BEAR:
        blockers.append(
            "空头趋势中的超卖仅作反弹观察"
            if technical.rsi_state is RsiState.EXTREME_OVERSOLD
            else "空头趋势不生成入场信号"
        )
    if technical.rsi_state is RsiState.OVERHEATED:
        blockers.append("RSI 已进入过热区，等待回踩")
    if technical.rsi_state is None or technical.trend_state is None:
        blockers.append("技术指标不完整")
    return TechnicalStrategyScore(
        score=round(sum(contributions.values()), 2),
        components=components,
        contributions=contributions,
        setup_eligible=not blockers,
        blockers=blockers,
    )


def _empty_plan(
    state: EntryState,
    rationale: str,
    *,
    missing_conditions: list[str] | None = None,
) -> EntryPlan:
    return EntryPlan(
        state=state,
        trigger="等待下一次有效行情确认",
        rationale=rationale,
        missing_conditions=missing_conditions or [],
    )


def _price(value: float) -> float:
    return round(max(value, 0.01), 2)


def build_atr_trade_plan(
    technical: TechnicalSnapshot | None,
    bars: list[KlineBar],
    quote: Quote,
    risk: RiskAssessment,
) -> EntryPlan:
    if risk.gate is RiskGate.BLOCKED:
        return _empty_plan(
            EntryState.BLOCKED,
            "风险闸门已阻断，风险解除前不参与。",
        )
    if (
        technical is None
        or quote.price is None
        or len(bars) < 20
        or technical.trend_state is None
        or technical.rsi_state is None
    ):
        return _empty_plan(
            EntryState.NOT_PARTICIPATING,
            "日线指标或实时价格不完整，暂不生成交易计划。",
            missing_conditions=["完整日线指标", "实时价格"],
        )

    if technical.trend_state is TrendState.BEAR:
        rationale = (
            "空头趋势中的超卖仅作反弹观察，不构成入场条件。"
            if technical.rsi_state is RsiState.EXTREME_OVERSOLD
            else "趋势仍为空头，暂不参与。"
        )
        return _empty_plan(EntryState.NOT_PARTICIPATING, rationale)

    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    recent_low = min(bar.low for bar in ordered[-10:])
    structure_high = max(bar.high for bar in ordered[-20:])
    price = quote.price
    volume_ratio = quote.volume_ratio or 0
    missing_conditions: list[str] = []
    confirmation_price: float | None = None
    minimum_volume_ratio: float | None = None

    if technical.rsi_state is RsiState.OVERHEATED:
        return _empty_plan(
            EntryState.NOT_PARTICIPATING,
            "RSI 已进入过热区，等待回踩后重新评估。",
            missing_conditions=["RSI 过热"],
        )

    breakout_candidate = (
        (
            technical.trend_state is TrendState.BULL
            and price >= structure_high - technical.atr14 * 0.35
        )
        or (
            technical.trend_state is TrendState.RANGE
            and price >= structure_high
        )
    )
    pullback_candidate = (
        technical.trend_state is TrendState.BULL
        and technical.rsi_state
        in {RsiState.PULLBACK, RsiState.RECOVERING, RsiState.STRONG}
        and abs(price - technical.ma20) <= technical.atr14
    )
    fibonacci_low = technical.fibonacci_61_8
    fibonacci_high = technical.fibonacci_38_2
    in_golden_zone = (
        fibonacci_low is not None
        and fibonacci_high is not None
        and min(fibonacci_low, fibonacci_high)
        <= price
        <= max(fibonacci_low, fibonacci_high)
    )
    reclaimed_ma20 = (
        ordered[-1].close < technical.ma20
        and technical.ma20 <= price <= technical.ma20 + technical.atr14 * 0.5
    )
    range_candidate = (
        technical.trend_state is TrendState.RANGE
        and technical.rsi_state in {RsiState.PULLBACK, RsiState.RECOVERING}
        and (in_golden_zone or reclaimed_ma20)
    )

    if breakout_candidate:
        setup = TradeSetup.VOLUME_BREAKOUT
        entry_low_raw = (
            structure_high
            if price >= structure_high
            else structure_high - technical.atr14 * 0.35
        )
        entry_high_raw = structure_high + technical.atr14 * 0.7
        confirmation_price = structure_high
        minimum_volume_ratio = 1.2
        trigger = "价格突破 20 日结构高点，盘中量价结构同步确认"
        if price < structure_high:
            missing_conditions.append("突破确认")
        if volume_ratio < 1.2:
            missing_conditions.append("突破量能")
    elif pullback_candidate:
        setup = TradeSetup.TREND_PULLBACK
        entry_low_raw = max(
            recent_low,
            technical.ma20 - technical.atr14 * 0.5,
        )
        entry_high_raw = technical.ma20 + technical.atr14 * 0.5
        trigger = "多头趋势回踩 MA20 附近的 ATR 合理区间"
    elif range_candidate:
        setup = TradeSetup.RANGE_STABILIZATION
        if in_golden_zone:
            assert fibonacci_low is not None
            assert fibonacci_high is not None
            golden_low = min(fibonacci_low, fibonacci_high)
            golden_high = max(fibonacci_low, fibonacci_high)
            anchor = min(max(technical.ma20, golden_low), golden_high)
            entry_low_raw = max(
                recent_low,
                golden_low,
                anchor - technical.atr14 * 0.35,
            )
            entry_high_raw = min(
                golden_high,
                anchor + technical.atr14 * 0.35,
            )
            trigger = "黄金回撤区内企稳并重新确认趋势"
        else:
            entry_low_raw = max(
                recent_low,
                technical.ma20 - technical.atr14 * 0.2,
            )
            entry_high_raw = technical.ma20 + technical.atr14 * 0.5
            trigger = "震荡区间重新站上 MA20 后确认趋势"
        missing_conditions.append("趋势确认")
    else:
        missing = []
        if technical.trend_state is not TrendState.BULL:
            missing.append("多头趋势")
        if technical.rsi_state not in {
            RsiState.PULLBACK,
            RsiState.RECOVERING,
            RsiState.STRONG,
        }:
            missing.append("RSI 位置")
        if price < structure_high - technical.atr14 * 0.35:
            missing.append("接近结构突破位")
        return _empty_plan(
            EntryState.NOT_PARTICIPATING,
            "趋势、RSI 位置或价格结构尚未形成可评估形态。",
            missing_conditions=missing,
        )

    if entry_low_raw > entry_high_raw:
        return _empty_plan(
            EntryState.BLOCKED,
            "买入区间无效，暂不参与。",
        )

    entry_mid = (entry_low_raw + entry_high_raw) / 2
    structural_stop = recent_low - technical.atr14 * 0.2
    volatility_stop = entry_mid - technical.atr14 * 1.5
    stop_raw = min(structural_stop, volatility_stop)
    risk_per_share = entry_mid - stop_raw
    if risk_per_share <= 0:
        return _empty_plan(
            EntryState.BLOCKED,
            "买入区与止损位无法形成有效风险距离。",
        )
    if risk_per_share / entry_mid > 0.08:
        return _empty_plan(
            EntryState.BLOCKED,
            "初始风险距离超过 8%，不生成入场信号。",
        )

    reliable_resistance = (
        technical.resistance
        if technical.resistance >= entry_mid + risk_per_share * 1.5
        else None
    )
    target_low_raw = reliable_resistance or entry_mid + risk_per_share * 2
    target_high_raw = max(target_low_raw, entry_mid + risk_per_share * 2.5)
    risk_reward_ratio = (target_low_raw - entry_mid) / risk_per_share
    if risk_reward_ratio < 1.5:
        return _empty_plan(
            EntryState.BLOCKED,
            "预期收益风险比低于 1.5:1，不生成入场信号。",
        )

    if setup is TradeSetup.RANGE_STABILIZATION:
        state = EntryState.WAIT_CONFIRMATION
        rationale = "价格位于黄金回撤区，等待趋势重新转强后确认。"
    elif setup is TradeSetup.VOLUME_BREAKOUT and missing_conditions:
        state = (
            EntryState.NEAR_ENTRY
            if price >= entry_low_raw
            else EntryState.WAIT_CONFIRMATION
        )
        rationale = "价格已接近突破区，等待结构与量能同步确认。"
    elif price > entry_high_raw:
        state = EntryState.WAIT_PULLBACK
        rationale = "当前价格高于计划买入区，等待回踩后重新确认。"
    elif entry_low_raw <= price <= entry_high_raw and risk.gate is RiskGate.PASSED:
        state = EntryState.NEAR_ENTRY
        rationale = "价格已进入计划区，等待盘中时机与连续报价确认。"
    elif abs(price - entry_low_raw) <= technical.atr14 * 0.5:
        state = EntryState.NEAR_ENTRY
        rationale = "价格接近计划买入区，等待最后条件确认。"
    else:
        state = EntryState.NOT_PARTICIPATING
        rationale = "当前价格尚未进入计划买入区。"

    return EntryPlan(
        state=state,
        setup=setup,
        entry_low=_price(entry_low_raw),
        entry_high=_price(entry_high_raw),
        stop_loss=_price(stop_raw),
        target_low=_price(target_low_raw),
        target_high=_price(target_high_raw),
        trailing_stop=_price(max(stop_raw, quote.price - technical.atr14 * 2)),
        risk_reward_ratio=round(risk_reward_ratio, 2),
        break_even_win_rate=round(100 / (1 + round(risk_reward_ratio, 2)), 2),
        confirmation_price=(
            _price(confirmation_price)
            if confirmation_price is not None
            else None
        ),
        minimum_volume_ratio=minimum_volume_ratio,
        missing_conditions=missing_conditions,
        trigger=trigger,
        rationale=rationale,
    )
