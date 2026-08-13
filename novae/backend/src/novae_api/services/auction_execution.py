from dataclasses import dataclass
from datetime import datetime

from novae_api.models.auction import (
    AuctionExecutionState,
    AuctionFormalState,
    AuctionSignal,
    TradePrint,
)
from novae_api.models.common import RiskGate
from novae_api.models.market import Quote


@dataclass(frozen=True, slots=True)
class AuctionExecutionDecision:
    state: AuctionExecutionState
    source_timestamp: datetime
    reference_price: float | None
    reason: str
    payload: dict[str, float | bool | str | None]


@dataclass(frozen=True, slots=True)
class IntradayPromotionPolicy:
    """Named thresholds for the versioned early-session promotion path."""

    passed_minimum_readiness: float = 58.0
    caution_minimum_readiness: float = 68.0
    minimum_price_vs_auction_pct: float = 0.5
    minimum_volume_ratio: float = 1.1
    minimum_turnover_pct: float = 1.5
    maximum_pullback_from_high_pct: float = 2.5
    require_late_board_setup: bool = False
    limit_up_proximity: float = 0.999


INTRADAY_PROMOTION_POLICY_V1_5 = IntradayPromotionPolicy()
LATE_INTRADAY_PROMOTION_POLICY_V1_5 = IntradayPromotionPolicy(
    passed_minimum_readiness=68.0,
    caution_minimum_readiness=78.0,
    minimum_price_vs_auction_pct=1.0,
    minimum_volume_ratio=1.2,
    minimum_turnover_pct=2.0,
    maximum_pullback_from_high_pct=1.8,
    require_late_board_setup=True,
)

TERMINAL_EXECUTION_STATES = frozenset(
    {
        AuctionExecutionState.ALLOW,
        AuctionExecutionState.CANCEL,
        AuctionExecutionState.UNTRADEABLE,
    }
)


def _weighted_score(value: float | None, maximum: float, weight: float) -> float:
    if value is None or maximum <= 0:
        return 0.0
    return max(0.0, min(value / maximum, 1.0)) * weight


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


def evaluate_auction_order(
    signal: AuctionSignal,
    *,
    now: datetime,
) -> AuctionExecutionDecision:
    """Create a simulated pending order from the frozen 09:25 signal."""

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("execution clock must include timezone")
    if signal.formal_state is AuctionFormalState.UNTRADEABLE:
        return _decision(
            AuctionExecutionState.UNTRADEABLE,
            quote=None,
            now=now,
            reason="正式信号已标记为不可交易",
        )
    if signal.formal_state is not AuctionFormalState.TRIGGERED:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=None,
            now=now,
            reason="未达到 09:25 模拟挂单条件",
        )
    snapshot = signal.final_auction
    if snapshot is None:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=None,
            now=now,
            reason="缺少最终竞价快照，未生成模拟挂单",
        )
    return AuctionExecutionDecision(
        state=AuctionExecutionState.PENDING_ORDER,
        source_timestamp=snapshot.source_timestamp,
        reference_price=snapshot.price,
        reason="09:25 正式信号成立，已生成模拟挂单，等待开盘成交确认",
        payload={
            "trigger_path": "final_auction_order",
            "final_auction_price": snapshot.price,
        },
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
    if quote.limit_up in (None, 0):
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="缺少涨停价，无法确认当前仍可成交",
            payload={"data_delayed": False},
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


def evaluate_intraday_promotion(
    signal: AuctionSignal,
    quote: Quote | None,
    *,
    now: datetime,
    freshness_seconds: float,
    policy: IntradayPromotionPolicy = INTRADAY_PROMOTION_POLICY_V1_5,
) -> AuctionExecutionDecision:
    """Promote a pre-open candidate after fresh, tradeable live confirmation.

    Args:
        signal: Frozen 09:25 signal used as the auditable pre-open baseline.
        quote: Current Level-1 quote for tradeability and momentum checks.
        now: Timezone-aware evaluation time.
        freshness_seconds: Expected quote cadence for stale-data rejection.
        policy: Versioned thresholds for this promotion path.

    Returns:
        A wait, allow, or untradeable decision with auditable evidence.

    Raises:
        ValueError: If ``now`` is naive or the freshness threshold is invalid.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("execution clock must include timezone")
    if freshness_seconds <= 0:
        raise ValueError("freshness_seconds must be positive")
    if signal.formal_state in {
        AuctionFormalState.BLOCKED,
        AuctionFormalState.UNTRADEABLE,
    } or signal.risk_gate is RiskGate.BLOCKED:
        return _decision(
            AuctionExecutionState.UNTRADEABLE,
            quote=quote,
            now=now,
            reason="风险闸门阻断，不能盘中晋级",
        )
    if signal.formal_state is AuctionFormalState.INCOMPLETE:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="竞价基准不完整，暂不允许盘中晋级",
        )
    if (
        quote is None
        or quote.price in (None, 0)
        or quote.timestamp is None
        or quote.high in (None, 0)
        or quote.limit_up in (None, 0)
    ):
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="盘中行情字段不完整",
            payload={"data_delayed": True, "trigger_path": "intraday_promotion"},
        )

    age_seconds = max(0.0, (now - quote.timestamp).total_seconds())
    pct = quote.pct
    if pct is None and quote.previous_close not in (None, 0):
        pct = (quote.price / quote.previous_close - 1) * 100
    payload: dict[str, float | bool | str | None] = {
        "trigger_path": "intraday_promotion",
        "quote_age_seconds": round(age_seconds, 3),
        "live_pct": round(pct, 4) if pct is not None else None,
        "volume_ratio": quote.volume_ratio,
        "turnover": quote.turnover,
        "data_delayed": age_seconds > freshness_seconds * 2,
    }
    if payload["data_delayed"]:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="盘中行情延迟，暂停晋级判断",
            payload=payload,
        )
    if quote.price >= quote.limit_up * policy.limit_up_proximity:
        return _decision(
            AuctionExecutionState.UNTRADEABLE,
            quote=quote,
            now=now,
            reason="已封涨停，Level-1 无法确认可成交排位，不补记买入",
            payload=payload,
        )
    if signal.final_auction is None or pct is None:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="缺少竞价基准或实时涨幅",
            payload=payload,
        )

    price_vs_auction = (quote.price / signal.final_auction.price - 1) * 100
    pullback_from_high = (quote.high - quote.price) / quote.high * 100
    if signal.breakdown.market_sentiment is None or signal.breakdown.previous_board is None:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="盘中晋级所需的市场、板块或板型证据不完整",
            payload=payload,
        )
    flow_confirmed = (
        quote.volume_ratio is not None
        and quote.volume_ratio >= policy.minimum_volume_ratio
    ) or (
        quote.turnover is not None
        and quote.turnover >= policy.minimum_turnover_pct
    )
    near_high = pullback_from_high <= policy.maximum_pullback_from_high_pct
    candidate = signal.breakdown.inputs.get("candidate")
    previous_limit_days = (
        candidate.get("previous_limit_days")
        if isinstance(candidate, dict)
        else None
    )
    first_board_setup = (
        previous_limit_days in {None, 0}
        and quote.price >= quote.limit_up * 0.98
    )
    reseal_setup = (
        quote.high >= quote.limit_up * policy.limit_up_proximity
        and quote.price < quote.limit_up * policy.limit_up_proximity
    )
    late_board_setup = first_board_setup or reseal_setup
    readiness = sum(
        (
            _weighted_score(signal.breakdown.market_sentiment, 20, 15),
            _weighted_score(signal.breakdown.sector_strength, 20, 15),
            _weighted_score(signal.breakdown.previous_board, 25, 20),
            _weighted_score(signal.breakdown.popularity_fund, 10, 10),
            _weighted_score(pct, 10, 15),
            _weighted_score(price_vs_auction, 5, 10),
            10.0 if flow_confirmed else 0.0,
            5.0 if near_high else 0.0,
        )
    )
    payload.update(
        {
            "price_vs_auction_pct": round(price_vs_auction, 4),
            "pullback_from_high_pct": round(pullback_from_high, 4),
            "execution_readiness": round(readiness, 4),
            "late_board_setup": late_board_setup,
            "late_setup_kind": (
                "first_board"
                if first_board_setup
                else "reseal" if reseal_setup else None
            ),
        }
    )

    minimum_readiness = (
        policy.caution_minimum_readiness
        if signal.risk_gate is RiskGate.CAUTION
        else policy.passed_minimum_readiness
    )
    payload.update(
        {
            "minimum_readiness": minimum_readiness,
            "minimum_price_vs_auction_pct": policy.minimum_price_vs_auction_pct,
            "minimum_volume_ratio": policy.minimum_volume_ratio,
            "minimum_turnover_pct": policy.minimum_turnover_pct,
            "maximum_pullback_from_high_pct": policy.maximum_pullback_from_high_pct,
        }
    )
    if policy.require_late_board_setup and not late_board_setup:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="午后仅等待首板或回封结构确认",
            payload=payload,
        )
    if readiness < minimum_readiness:
        return _decision(
            AuctionExecutionState.WAIT,
            quote=quote,
            now=now,
            reason="盘中量价、板型或市场条件尚未共同确认",
            payload=payload,
        )
    return _decision(
        AuctionExecutionState.ALLOW,
        quote=quote,
        now=now,
        reason="盘中强势二次确认，可按轻仓策略模拟买入",
        payload=payload,
    )


def evaluate_current_execution(
    signal: AuctionSignal,
    quote: Quote | None,
    prints: list[TradePrint],
    *,
    now: datetime,
    freshness_seconds: float,
    opening_window: bool,
    late_session: bool = False,
) -> AuctionExecutionDecision:
    """Select the execution path without mutating the frozen signal.

    Args:
        signal: Frozen 09:25 signal and its pre-open evidence.
        quote: Current Level-1 quote.
        prints: Available opening transaction evidence for formal triggers.
        now: Timezone-aware evaluation time.
        freshness_seconds: Expected quote cadence for stale-data rejection.
        opening_window: Whether opening transaction evidence remains authoritative.
        late_session: Whether to require the stricter regular-session confirmation.

    Returns:
        The formal-trigger execution decision or intraday promotion decision.
    """

    if opening_window and signal.formal_state is AuctionFormalState.TRIGGERED:
        return evaluate_execution(
            signal,
            quote,
            prints,
            now=now,
            freshness_seconds=freshness_seconds,
        )
    return evaluate_intraday_promotion(
        signal,
        quote,
        now=now,
        freshness_seconds=freshness_seconds,
        policy=(
            LATE_INTRADAY_PROMOTION_POLICY_V1_5
            if late_session
            else INTRADAY_PROMOTION_POLICY_V1_5
        ),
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
        if current is not None and current.state in TERMINAL_EXECUTION_STATES:
            return current
        self._latest[signal_id] = decision
        return decision

    def current(self, signal_id: str) -> AuctionExecutionDecision | None:
        return self._latest.get(signal_id)
