from dataclasses import dataclass, replace
from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from novae_api.models.common import ContractModel
from novae_api.models.quant_strategy import QuantCandidate, StrategyAccountKind
from novae_api.models.simulation import (
    CorporateActionEvidence,
    ExitReason,
    IntentState,
    SimulationLot,
    SimulationAdjustment,
    StrategyAccount,
)
from novae_api.services.quant_data import ExecutionEvidence


CENT = Decimal("0.01")
MICRO = Decimal("0.000001")
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _price(value: float | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


class FeeSchedule(ContractModel):
    """Versionable A-share fee inputs used by deterministic sizing."""
    effective_from: date = date(2000, 1, 1)
    commission_rate: Decimal = Field(
        default=Decimal("0.0003"), ge=0, le=1, decimal_places=8
    )
    minimum_commission: Decimal = Field(
        default=Decimal("5.00"), ge=0, decimal_places=2
    )
    transfer_fee_rate: Decimal = Field(
        default=Decimal("0.00001"), ge=0, le=1, decimal_places=8
    )
    stamp_duty_rate: Decimal = Field(
        default=Decimal("0.0005"), ge=0, le=1, decimal_places=8
    )

    def estimate_buy(self, gross: Decimal) -> Decimal:
        """Estimate buy-side fees.

        Args:
            gross: Gross order amount before fees.

        Returns:
            Rounded commission and transfer fee.
        """
        commission = max(self.minimum_commission, gross * self.commission_rate)
        return _money(commission + gross * self.transfer_fee_rate)

    def estimate_sell(self, gross: Decimal) -> Decimal:
        """Estimate sell-side fees.

        Args:
            gross: Gross sale proceeds before fees.

        Returns:
            Rounded commission, transfer fee, and stamp duty.
        """
        commission = max(self.minimum_commission, gross * self.commission_rate)
        return _money(
            commission
            + gross * self.transfer_fee_rate
            + gross * self.stamp_duty_rate
        )


def select_fee_schedule(
    schedules: list[FeeSchedule] | tuple[FeeSchedule, ...], trade_date: date
) -> FeeSchedule:
    """Select the latest fee schedule effective on a trade date.

    Args:
        schedules: Versioned fee records.
        trade_date: Simulated execution date.

    Returns:
        Most recent applicable schedule.

    Raises:
        LookupError: If no schedule is effective yet.
    """
    eligible = [item for item in schedules if item.effective_from <= trade_date]
    if not eligible:
        raise LookupError(f"no fee schedule for {trade_date.isoformat()}")
    return max(eligible, key=lambda item: item.effective_from)


@dataclass(frozen=True, slots=True)
class BuyDecision:
    """One full-fill-or-skip decision for the candidate execution session."""
    state: IntentState
    reason_code: str
    trade_date: date
    quantity: int = 0
    price: Decimal | None = None
    estimated_fee: Decimal | None = None
    stop_price: Decimal | None = None
    target_price: Decimal | None = None
    source_timestamp: datetime | None = None


@dataclass(frozen=True, slots=True)
class ExitDecision:
    """Exit trigger and its current executable or deferred state."""
    state: IntentState
    reason_code: str
    trade_date: date
    quantity: int = 0
    price: Decimal | None = None
    exit_reason: ExitReason | None = None
    original_trigger_at: datetime | None = None
    deferred_sessions: int = 0
    source_timestamp: datetime | None = None


class CorporateActionUnverified(RuntimeError):
    """Raised when adjustment evidence cannot produce an exact new lot."""
    pass


def calculate_lot_quantity(
    target_cash: Decimal,
    price: Decimal,
    fee_schedule: FeeSchedule,
) -> int:
    """Calculate an affordable quantity rounded down to a 100-share lot.

    Args:
        target_cash: Maximum cash allocated to the order, including fees.
        price: Evidence-backed execution price.
        fee_schedule: Effective versioned A-share fees.

    Returns:
        Affordable share quantity, or zero when one board lot cannot fit.
    """
    if target_cash <= 0 or price <= 0:
        return 0
    estimated_fee = fee_schedule.estimate_buy(target_cash)
    quantity = max(0, int((target_cash - estimated_fee) / price / 100) * 100)
    while quantity >= 100:
        gross = price * quantity
        if gross + fee_schedule.estimate_buy(gross) <= target_cash:
            return quantity
        quantity -= 100
    return 0


def risk_prices(
    candidate: QuantCandidate, entry_price: Decimal
) -> tuple[Decimal, Decimal]:
    """Freeze ATR stop and target prices.

    Args:
        candidate: Frozen signal carrying account and signal ATR.
        entry_price: Evidence-backed entry price.

    Returns:
        Stop and target prices rounded to the A-share price tick.
    """
    atr = Decimal(str(candidate.signal_atr))
    stop = entry_price - Decimal("1.5") * atr
    multiplier = (
        Decimal("3")
        if candidate.account is StrategyAccountKind.RSI
        else Decimal("2.5")
    )
    return _money(stop), _money(entry_price + multiplier * atr)


def _account_gate(
    account: StrategyAccount, candidate: QuantCandidate
) -> str | None:
    if candidate.full_code in account.open_symbols:
        return "DUPLICATE_SYMBOL"
    if account.position_count >= account.max_positions:
        return "POSITION_LIMIT"
    if account.daily_entry_count >= account.max_daily_entries:
        return "DAILY_ENTRY_LIMIT"
    if (
        candidate.industry is not None
        and account.industry_position_counts.get(candidate.industry, 0)
        >= account.max_industry_positions
    ):
        return "INDUSTRY_LIMIT"
    return None


def _quote_block(
    evidence: ExecutionEvidence, *, side: Literal["buy", "sell"], trade_date: date
) -> str | None:
    quote = evidence.quote
    if quote is None or quote.price is None:
        return "NO_TRADE_EVIDENCE"
    provenance = quote.provenance
    if provenance is None or provenance.freshness != "fresh":
        return "STALE_DATA"
    if quote.trade_date != trade_date:
        return "STALE_DATA"
    if quote.is_suspended is True:
        return "SUSPENDED"
    if quote.is_suspended is not False:
        return "NO_TRADE_EVIDENCE"
    if evidence.trade_state_conflict:
        return "TRADE_STATE_CONFLICT"
    if not evidence.can_prove_fill:
        return "NO_TRADE_EVIDENCE"
    price = Decimal(str(quote.price))
    at_upper_limit = (
        quote.limit_up is not None
        and price >= Decimal(str(quote.limit_up))
    )
    at_lower_limit = (
        quote.limit_down is not None
        and price <= Decimal(str(quote.limit_down))
    )
    if side == "buy" and at_upper_limit:
        if evidence.limit_up_locked is True:
            return "LIMIT_UP_LOCKED"
        if evidence.limit_up_locked is not False:
            return "NO_LIMIT_LOCK_EVIDENCE"
    if side == "sell" and at_lower_limit:
        if evidence.limit_down_locked is True:
            return "LIMIT_DOWN_LOCKED"
        if evidence.limit_down_locked is not False:
            return "NO_LIMIT_LOCK_EVIDENCE"
    return None


def evaluate_buy(
    candidate: QuantCandidate,
    account: StrategyAccount,
    evidence: ExecutionEvidence,
    *,
    trade_date: date,
    fee_schedule: FeeSchedule | None = None,
) -> BuyDecision:
    """Evaluate a next-session buy without inventing a quote.

    Args:
        candidate: Frozen signal-day candidate.
        account: Account snapshot including current limit counters.
        evidence: Plugin-first execution evidence.
        trade_date: Single session allowed to execute the candidate.
        fee_schedule: Effective fee version, or the default schedule.

    Returns:
        Full-fill decision or a blocked decision with an exact reason.
    """
    if trade_date <= candidate.signal_date:
        return BuyDecision(IntentState.BLOCKED, "NOT_NEXT_SESSION", trade_date)
    if candidate.account is not account.account:
        return BuyDecision(IntentState.BLOCKED, "ACCOUNT_MISMATCH", trade_date)
    gate = _account_gate(account, candidate)
    if gate is not None:
        return BuyDecision(IntentState.BLOCKED, gate, trade_date)
    market_block = _quote_block(evidence, side="buy", trade_date=trade_date)
    if market_block is not None:
        return BuyDecision(IntentState.BLOCKED, market_block, trade_date)
    assert evidence.quote is not None
    assert evidence.quote.price is not None
    price = _price(evidence.quote.price)
    fees = fee_schedule or FeeSchedule()
    equity = account.equity if account.equity is not None else account.cash
    target_cash = min(account.cash, equity * account.target_weight)
    quantity = calculate_lot_quantity(target_cash, price, fees)
    if quantity < 100:
        return BuyDecision(IntentState.BLOCKED, "INSUFFICIENT_TARGET_CASH", trade_date)
    stop, target = risk_prices(candidate, price)
    if stop <= 0:
        return BuyDecision(IntentState.BLOCKED, "INVALID_RISK_PRICE", trade_date)
    gross = price * quantity
    return BuyDecision(
        state=IntentState.FILLED,
        reason_code="READY",
        trade_date=trade_date,
        quantity=quantity,
        price=price,
        estimated_fee=fees.estimate_buy(gross),
        stop_price=stop,
        target_price=target,
        source_timestamp=evidence.quote.provenance.source_timestamp,
    )


def expire_buy_intent(
    decision: BuyDecision, *, at_trade_date: date
) -> BuyDecision:
    """Expire a blocked buy after its execution session.

    Args:
        decision: Original buy decision.
        at_trade_date: Later session being evaluated.

    Returns:
        Expired copy when the execution date has passed; otherwise input.
    """
    if (
        decision.state is IntentState.BLOCKED
        and at_trade_date > decision.trade_date
    ):
        return replace(
            decision,
            state=IntentState.EXPIRED,
            reason_code="EXECUTION_SESSION_EXPIRED",
        )
    return decision


def _exit_trigger(
    lot: SimulationLot, evidence: ExecutionEvidence
) -> tuple[ExitReason | None, Decimal | None]:
    quote = evidence.quote
    if quote is None or quote.price is None:
        return (
            (ExitReason.MAX_HOLD, None)
            if lot.holding_sessions >= 30
            else (None, None)
        )
    current = _price(quote.price)
    open_price = _price(quote.open) if quote.open is not None else current
    stop = _price(lot.stop_price)
    target = _price(lot.target_price)
    touched_stop = (
        quote.low is not None and Decimal(str(quote.low)) <= stop
    ) or current <= stop
    touched_target = (
        quote.high is not None and Decimal(str(quote.high)) >= target
    ) or current >= target
    if touched_stop:
        return ExitReason.STOP_LOSS, min(open_price, stop)
    if touched_target:
        return ExitReason.TAKE_PROFIT, max(open_price, target)
    if lot.holding_sessions >= 30:
        return ExitReason.MAX_HOLD, current
    return None, None


def evaluate_exit(
    lot: SimulationLot,
    evidence: ExecutionEvidence,
    *,
    trade_date: date,
    prior: ExitDecision | None = None,
) -> ExitDecision:
    """Evaluate or continue a conservative exit instruction.

    Args:
        lot: Immutable lot snapshot with original risk controls.
        evidence: Current plugin-first execution evidence.
        trade_date: Session in which execution is being attempted.
        prior: Prior deferred decision, when the trigger already exists.

    Returns:
        Pending, deferred, or filled decision without writing the ledger.
    """
    if prior is not None and prior.state is IntentState.FILLED:
        return prior
    quote = evidence.quote
    source_timestamp = (
        quote.provenance.source_timestamp
        if quote is not None and quote.provenance is not None
        else None
    )
    if prior is not None and prior.exit_reason is not None:
        exit_reason = prior.exit_reason
        proposed_price = _price(quote.price) if quote and quote.price is not None else None
        original_trigger = prior.original_trigger_at
        deferred_sessions = prior.deferred_sessions
    else:
        exit_reason, proposed_price = _exit_trigger(lot, evidence)
        original_trigger = source_timestamp or datetime.combine(
            trade_date, time(15), SHANGHAI_TZ
        )
        deferred_sessions = 0
    deferred_increment = (
        0 if prior is not None and prior.trade_date == trade_date else 1
    )
    if exit_reason is None:
        return ExitDecision(
            IntentState.PENDING,
            "NO_EXIT_TRIGGER",
            trade_date,
            source_timestamp=source_timestamp,
        )
    if trade_date <= lot.entry_trade_date or lot.sellable_quantity <= 0:
        return ExitDecision(
            IntentState.DEFERRED_EXIT,
            "T1_UNSETTLED",
            trade_date,
            exit_reason=exit_reason,
            original_trigger_at=original_trigger,
            deferred_sessions=deferred_sessions + deferred_increment,
            source_timestamp=source_timestamp,
        )
    if not evidence.corporate_action_verified:
        return ExitDecision(
            IntentState.DEFERRED_EXIT,
            "CORPORATE_ACTION_UNVERIFIED",
            trade_date,
            exit_reason=exit_reason,
            original_trigger_at=original_trigger,
            deferred_sessions=deferred_sessions + deferred_increment,
            source_timestamp=source_timestamp,
        )
    market_block = _quote_block(evidence, side="sell", trade_date=trade_date)
    if market_block is not None:
        return ExitDecision(
            IntentState.DEFERRED_EXIT,
            market_block,
            trade_date,
            exit_reason=exit_reason,
            original_trigger_at=original_trigger,
            deferred_sessions=deferred_sessions + deferred_increment,
            source_timestamp=source_timestamp,
        )
    assert proposed_price is not None
    return ExitDecision(
        IntentState.FILLED,
        exit_reason.value.upper(),
        trade_date,
        quantity=lot.sellable_quantity,
        price=proposed_price,
        exit_reason=exit_reason,
        original_trigger_at=original_trigger,
        deferred_sessions=deferred_sessions,
        source_timestamp=source_timestamp,
    )


def apply_corporate_action(
    lot: SimulationLot, action: CorporateActionEvidence
) -> SimulationAdjustment:
    """Create a deterministic immutable adjustment from verified evidence.

    Args:
        lot: Immutable pre-action lot snapshot.
        action: Verified action terms and provenance.

    Returns:
        Immutable audit record containing the adjusted lot snapshot.

    Raises:
        CorporateActionUnverified: If evidence is unverified or creates an
            unresolved fractional-share treatment.
    """
    if not action.verified:
        raise CorporateActionUnverified(action.id)
    raw_quantity = Decimal(lot.quantity) * action.quantity_multiplier
    raw_sellable = Decimal(lot.sellable_quantity) * action.quantity_multiplier
    if (
        raw_quantity != raw_quantity.to_integral_value()
        or raw_sellable != raw_sellable.to_integral_value()
    ):
        raise CorporateActionUnverified("fractional share treatment unresolved")
    price_multiplier = (
        action.reference_price_multiplier
        if action.reference_price_multiplier is not None
        else Decimal("1") / action.quantity_multiplier
    )

    def adjusted_price(value: Decimal) -> Decimal:
        return (value * price_multiplier).quantize(MICRO, rounding=ROUND_HALF_UP)

    adjusted_lot = lot.model_copy(update={
        "quantity": int(raw_quantity),
        "sellable_quantity": int(raw_sellable),
        "entry_price": adjusted_price(lot.entry_price),
        "signal_atr": adjusted_price(lot.signal_atr),
        "stop_price": adjusted_price(lot.stop_price),
        "target_price": adjusted_price(lot.target_price),
    })
    document = {
        "action": action.model_dump(mode="json"),
        "oldLot": lot.model_dump(mode="json"),
        "adjustedLot": adjusted_lot.model_dump(mode="json"),
    }
    content_hash = hashlib.sha256(json.dumps(
        document,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")).hexdigest()
    cash_delta = _money(action.cash_per_share * lot.quantity)
    return SimulationAdjustment(
        id=f"adjustment-{lot.id}-{action.id}",
        lot_id=lot.id,
        source_event=action.event,
        old_quantity=lot.quantity,
        new_quantity=adjusted_lot.quantity,
        old_reference_price=lot.entry_price,
        new_reference_price=adjusted_lot.entry_price,
        cash_delta=cash_delta,
        adjusted_lot=adjusted_lot,
        source_timestamp=action.source_timestamp,
        provenance=action.provenance,
        content_sha256=content_hash,
    )
