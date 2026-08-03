from dataclasses import dataclass, replace
from datetime import datetime

from novae_api.models.auction import (
    AuctionExecutionState,
    AuctionFormalState,
    AuctionSignal,
    TradePrint,
)
from novae_api.models.market import Quote


@dataclass(frozen=True, slots=True)
class AuctionExecutionDecision:
    state: AuctionExecutionState
    source_timestamp: datetime
    reference_price: float | None
    reason: str
    payload: dict[str, float | bool | str | None]


def _sell_pressure(prints: list[TradePrint]) -> float | None:
    directional = [item for item in prints if item.direction in {"buy", "sell"}]
    total = sum(item.volume for item in directional)
    if total <= 0:
        return None
    sold = sum(item.volume for item in directional if item.direction == "sell")
    return round(sold / total, 4)


def _decision(
    state: AuctionExecutionState,
    *,
    quote: Quote | None,
    now: datetime,
    reason: str,
    payload: dict[str, float | bool | str | None] | None = None,
) -> AuctionExecutionDecision:
    return AuctionExecutionDecision(
        state=state,
        source_timestamp=(quote.timestamp if quote and quote.timestamp else now),
        reference_price=quote.price if quote else None,
        reason=reason,
        payload=payload or {},
    )


def evaluate_execution(
    signal: AuctionSignal,
    quote: Quote | None,
    prints: list[TradePrint],
    *,
    now: datetime,
    freshness_seconds: float,
) -> AuctionExecutionDecision:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("execution clock must include timezone")
    if freshness_seconds <= 0:
        raise ValueError("freshness_seconds must be positive")
    if signal.formal_state is AuctionFormalState.UNTRADEABLE:
        return _decision(
            AuctionExecutionState.UNTRADEABLE,
            quote=quote,
            now=now,
            reason="正式信号已标记为不可交易",
        )
    if signal.formal_state is not AuctionFormalState.TRIGGERED:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="未达到 09:25 正式信号触发条件",
        )
    if quote is None or quote.price in (None, 0) or quote.timestamp is None:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="开盘行情字段不完整",
            payload={"data_delayed": True},
        )

    age_seconds = max(0.0, (now - quote.timestamp).total_seconds())
    pressure = _sell_pressure(prints)
    payload: dict[str, float | bool | str | None] = {
        "sell_pressure": pressure,
        "quote_age_seconds": round(age_seconds, 3),
        "data_delayed": age_seconds > freshness_seconds * 2,
    }
    if payload["data_delayed"]:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="行情延迟，暂停执行判断",
            payload=payload,
        )
    if signal.final_auction is None:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="缺少最终竞价基准价",
            payload=payload,
        )

    final_price = signal.final_auction.price
    price_ratio = quote.price / final_price
    payload["price_vs_auction_pct"] = round((price_ratio - 1) * 100, 4)

    if quote.limit_up and quote.price >= quote.limit_up * 0.999:
        return _decision(
            AuctionExecutionState.UNTRADEABLE,
            quote=quote,
            now=now,
            reason="已封涨停，Level-1 无法确认可成交排位",
            payload=payload,
        )
    if price_ratio <= 0.96:
        return _decision(
            AuctionExecutionState.CANCEL,
            quote=quote,
            now=now,
            reason="开盘价格相对竞价基准快速走弱",
            payload=payload,
        )
    if pressure is not None and pressure >= 0.72 and price_ratio <= 0.985:
        return _decision(
            AuctionExecutionState.CANCEL,
            quote=quote,
            now=now,
            reason="卖出压力持续恶化且价格跌破竞价参考区",
            payload=payload,
        )
    if price_ratio >= 1.045:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="价格偏离竞价基准过高，等待回落确认",
            payload=payload,
        )
    if price_ratio < 0.985 or (pressure is not None and pressure >= 0.58):
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="价格或成交方向尚未确认",
            payload=payload,
        )
    return _decision(
        AuctionExecutionState.ALLOW,
        quote=quote,
        now=now,
        reason="开盘价格与成交压力确认，可按轻仓计划执行",
        payload=payload,
    )


class AuctionExecutionTracker:
    def __init__(self) -> None:
        self._latest: dict[str, AuctionExecutionDecision] = {}

    def apply(
        self,
        signal_id: str,
        decision: AuctionExecutionDecision,
    ) -> AuctionExecutionDecision:
        current = self._latest.get(signal_id)
        if current is not None and current.state is AuctionExecutionState.CANCEL:
            return replace(
                current,
                reason=f"{current.reason}；取消状态当日不可恢复",
            )
        self._latest[signal_id] = decision
        return decision

    def current(self, signal_id: str) -> AuctionExecutionDecision | None:
        return self._latest.get(signal_id)
