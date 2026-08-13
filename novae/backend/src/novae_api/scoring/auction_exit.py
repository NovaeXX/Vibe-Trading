from dataclasses import dataclass
from datetime import datetime, time
from enum import Enum

from novae_api.models.auction import AuctionSimulatedTrade, AuctionTradeState
from novae_api.models.common import RiskGate


class AuctionExitAction(str, Enum):
    HOLD = "hold"
    PENDING = "pending"
    SELL = "sell"


@dataclass(frozen=True, slots=True)
class AuctionExitInput:
    trade: AuctionSimulatedTrade
    moment: datetime
    holding_trade_days: int
    price: float
    open_price: float | None
    day_high: float | None
    limit_up: float | None
    limit_down: float | None
    quote_fresh: bool
    tradable: bool
    risk_gate: RiskGate
    atr_percent: float | None
    provisional_rsi14: float | None
    previous_rsi14: float | None
    provisional_ma5: float | None
    intraday_vwap: float | None
    volume_ratio: float | None


@dataclass(frozen=True, slots=True)
class AuctionExitDecision:
    action: AuctionExitAction
    reason_code: str
    reason: str
    next_highest_price: float
    next_weakness_confirmations: int
    evidence: dict[str, object]


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _decision(
    inputs: AuctionExitInput,
    *,
    action: AuctionExitAction,
    reason_code: str,
    reason: str,
    confirmations: int,
    evidence: dict[str, object] | None = None,
) -> AuctionExitDecision:
    return AuctionExitDecision(
        action=action,
        reason_code=reason_code,
        reason=reason,
        next_highest_price=max(
            inputs.trade.highest_price,
            inputs.price,
            inputs.day_high or 0,
        ),
        next_weakness_confirmations=confirmations,
        evidence=evidence or {},
    )


def evaluate_auction_exit(inputs: AuctionExitInput) -> AuctionExitDecision:
    current_confirmations = inputs.trade.weakness_confirmations
    if not inputs.quote_fresh:
        return _decision(
            inputs,
            action=AuctionExitAction.HOLD,
            reason_code="quote_stale",
            reason="行情时间戳过旧，保留持仓并等待新行情",
            confirmations=current_confirmations,
        )
    if not inputs.tradable or inputs.price <= 0:
        return _decision(
            inputs,
            action=AuctionExitAction.HOLD,
            reason_code="untradeable",
            reason="当前不可交易，不生成模拟卖出",
            confirmations=current_confirmations,
        )
    if inputs.holding_trade_days <= 0:
        return _decision(
            inputs,
            action=AuctionExitAction.HOLD,
            reason_code="signal_day_t1_restricted",
            reason="信号日不可卖出",
            confirmations=0,
        )

    locked_limit_down = bool(
        inputs.limit_down is not None and inputs.price <= inputs.limit_down * 1.001
    )
    if locked_limit_down:
        return _decision(
            inputs,
            action=AuctionExitAction.PENDING,
            reason_code="limit_down_locked",
            reason="跌停封单暂不可成交，等待可卖",
            confirmations=current_confirmations,
        )

    local_time = inputs.moment.timetz().replace(tzinfo=None)
    if local_time >= time(14, 55) and inputs.holding_trade_days >= 3:
        return _decision(
            inputs,
            action=AuctionExitAction.SELL,
            reason_code="t3_forced_exit",
            reason="达到最长持有期，按收盘前价格退出",
            confirmations=current_confirmations,
        )

    sealed_limit_up = bool(
        inputs.limit_up is not None and inputs.price >= inputs.limit_up * 0.999
    )
    if sealed_limit_up:
        return _decision(
            inputs,
            action=AuctionExitAction.HOLD,
            reason_code="sealed_limit_up",
            reason="涨停封板，继续观察",
            confirmations=0,
        )

    if inputs.risk_gate is RiskGate.BLOCKED:
        return _decision(
            inputs,
            action=AuctionExitAction.SELL,
            reason_code="risk_gate_blocked",
            reason="风险闸门升级为阻断",
            confirmations=2,
        )

    atr_percent = inputs.atr_percent if inputs.atr_percent and inputs.atr_percent > 0 else None
    stop_percent = _clamp(0.8 * atr_percent, 3.0, 5.0) if atr_percent else 4.0
    hard_stop_price = inputs.trade.entry_price * (1 - stop_percent / 100)
    if inputs.price <= hard_stop_price:
        return _decision(
            inputs,
            action=AuctionExitAction.SELL,
            reason_code="hard_stop",
            reason="价格触发自适应风险线",
            confirmations=2,
            evidence={
                "stop_percent": round(stop_percent, 2),
                "hard_stop_price": round(hard_stop_price, 4),
            },
        )

    if time(9, 30) <= local_time < time(9, 45):
        return _decision(
            inputs,
            action=AuctionExitAction.HOLD,
            reason_code="opening_protection",
            reason="开盘波动保护期内，仅保留硬止损，不因短时弱势卖出",
            confirmations=0,
        )

    highest = max(inputs.trade.highest_price, inputs.day_high or 0, inputs.price)
    weakness_signals: list[str] = []
    if (
        inputs.provisional_ma5 is not None
        and inputs.intraday_vwap is not None
        and inputs.price < inputs.provisional_ma5
        and inputs.price < inputs.intraday_vwap
    ):
        weakness_signals.append("below_vwap_and_ma5")
    if (
        inputs.provisional_rsi14 is not None
        and inputs.previous_rsi14 is not None
        and inputs.provisional_rsi14 < 50
        and inputs.previous_rsi14 - inputs.provisional_rsi14 >= 8
    ):
        weakness_signals.append("rsi_breakdown")
    drawdown_percent = (highest - inputs.price) / highest * 100 if highest else 0
    trailing_percent = _clamp(0.7 * atr_percent, 3.0, 5.0) if atr_percent else 4.0
    if drawdown_percent >= trailing_percent:
        weakness_signals.append("atr_drawdown")
    if (
        inputs.volume_ratio is not None
        and inputs.volume_ratio >= 1.5
        and inputs.open_price is not None
        and inputs.price < inputs.open_price
    ):
        weakness_signals.append("heavy_volume_below_open")

    weakness_confirmed = len(weakness_signals) >= 2
    pending_seconds = (
        max(0.0, (inputs.moment - inputs.trade.updated_at).total_seconds())
        if inputs.trade.state is AuctionTradeState.EXIT_PENDING
        and current_confirmations >= 1
        else 0.0
    )
    next_confirmations = 1 if weakness_confirmed else 0
    if weakness_confirmed and pending_seconds >= 60:
        return _decision(
            inputs,
            action=AuctionExitAction.SELL,
            reason_code="trend_weakness",
            reason="趋势转弱连续确认",
            confirmations=next_confirmations,
            evidence={
                "weakness_signals": weakness_signals,
                "drawdown_percent": round(drawdown_percent, 2),
                "pending_seconds": round(pending_seconds, 1),
            },
        )

    if weakness_confirmed:
        return _decision(
            inputs,
            action=AuctionExitAction.PENDING,
            reason_code="weakness_pending",
            reason="弱势信号待持续确认，暂不卖出",
            confirmations=next_confirmations,
            evidence={
                "weakness_signals": weakness_signals,
                "drawdown_percent": round(drawdown_percent, 2),
                "pending_seconds": round(pending_seconds, 1),
                "required_seconds": 60,
            },
        )

    return _decision(
        inputs,
        action=AuctionExitAction.HOLD,
        reason_code="hold",
        reason="退出条件未满足",
        confirmations=next_confirmations,
        evidence={
            "weakness_signals": weakness_signals,
            "drawdown_percent": round(drawdown_percent, 2),
        },
    )
