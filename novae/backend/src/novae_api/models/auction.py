from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from novae_api.models.common import ContractModel, RiskGate, require_timezone


class AuctionFormalState(str, Enum):
    TRIGGERED = "triggered"
    CONFIRM_OPEN = "confirm_open"
    WEAK = "weak"
    BLOCKED = "blocked"
    UNTRADEABLE = "untradeable"
    INCOMPLETE = "incomplete"


class AuctionExecutionState(str, Enum):
    PENDING_ORDER = "pending_order"
    ALLOW = "allow"
    WAIT = "wait"
    CANCEL = "cancel"
    UNTRADEABLE = "untradeable"


class AuctionTradeState(str, Enum):
    OPEN = "open"
    EXIT_PENDING = "exit_pending"
    CLOSED = "closed"


class AuctionTradeEventKind(str, Enum):
    ENTRY = "entry"
    HOLD = "hold"
    EXIT_PENDING = "exit_pending"
    EXIT = "exit"


class LimitPoolKind(str, Enum):
    LIMIT_UP = "limit_up"
    BROKEN = "broken"
    LIMIT_DOWN = "limit_down"
    PREVIOUS_LIMIT_UP = "previous_limit_up"


class TradePrint(ContractModel):
    symbol: str = Field(pattern=r"^\d{6}\.(SH|SZ)$")
    timestamp: datetime
    price: float = Field(gt=0)
    volume: float = Field(gt=0)
    direction: Literal["buy", "sell", "neutral", "unknown"]
    source: Literal["mootdx"] = "mootdx"

    _validate_timestamp = field_validator("timestamp")(require_timezone)


class LimitPoolItem(ContractModel):
    kind: LimitPoolKind
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    name: str = Field(min_length=1, max_length=80)
    price: float | None = Field(default=None, gt=0)
    limit_price: float | None = Field(default=None, gt=0)
    pct: float | None = None
    amount: float | None = Field(default=None, ge=0)
    float_cap: float | None = Field(default=None, ge=0)
    turnover: float | None = Field(default=None, ge=0)
    limit_days: int | None = Field(default=None, ge=0)
    first_seal: str | None = None
    last_seal: str | None = None
    seal_fund: float | None = Field(default=None, ge=0)
    break_times: int | None = Field(default=None, ge=0)
    amplitude: float | None = Field(default=None, ge=0)
    speed: float | None = None
    industry: str | None = None
    board_stat: str | None = None
    reason: str | None = None
    board_type: str | None = None
    seal_rate: float | None = Field(default=None, ge=0, le=1)

    @property
    def qualified_symbol(self) -> str:
        return f"{self.code}.{self.exchange}"


class LimitPoolSnapshot(ContractModel):
    trade_date: date
    limit_up: list[LimitPoolItem]
    broken: list[LimitPoolItem]
    limit_down: list[LimitPoolItem]
    previous_limit_up: list[LimitPoolItem]


class AuctionCandidate(ContractModel):
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    name: str = Field(min_length=1, max_length=80)
    priority: int = Field(ge=0)
    sources: list[str] = Field(min_length=1)
    industry: str | None = None
    reason: str | None = None
    hot_rank: int | None = Field(default=None, ge=1)
    popularity_rank: int | None = Field(default=None, ge=1)
    popularity_heat: float | None = Field(default=None, ge=0)
    popularity_rank_change: int | None = None
    popularity_tag: str | None = None
    popularity_concepts: list[str] = Field(default_factory=list)
    previous_limit_days: int | None = Field(default=None, ge=0)
    first_seal: str | None = None
    seal_fund: float | None = Field(default=None, ge=0)
    break_times: int | None = Field(default=None, ge=0)
    amount: float | None = Field(default=None, ge=0)
    float_cap: float | None = Field(default=None, ge=0)
    turnover: float | None = Field(default=None, ge=0)
    board_stat: str | None = None

    @property
    def qualified_symbol(self) -> str:
        return f"{self.code}.{self.exchange}"


class AuctionObservationTier(str, Enum):
    CORE = "core"
    RESERVE = "reserve"


class AuctionDragonTigerState(str, Enum):
    VERIFIED_NOT_LISTED = "verified_not_listed"
    VERIFIED_LISTED = "verified_listed"
    UNVERIFIED = "unverified"


class AuctionObservationBreakdown(ContractModel):
    board_acceptance: float | None = Field(default=None, ge=0, le=30)
    sector_theme: float | None = Field(default=None, ge=0, le=25)
    popularity_fund: float | None = Field(default=None, ge=0, le=20)
    market_sentiment: float | None = Field(default=None, ge=0, le=15)
    dragon_tiger_adjustment: float = Field(default=0, ge=-10, le=10)
    total: float = Field(ge=0, le=100)
    coverage_pct: float = Field(ge=0, le=100)
    missing_reasons: dict[str, str] = Field(default_factory=dict)


class AuctionObservation(ContractModel):
    id: str
    target_trade_date: date
    source_trade_date: date
    strategy_version: str
    candidate: AuctionCandidate
    score: float = Field(ge=0, le=100)
    tier: AuctionObservationTier
    breakdown: AuctionObservationBreakdown
    risk_gate: RiskGate
    risk_flags: list[str] = Field(default_factory=list)
    dragon_tiger_state: AuctionDragonTigerState
    evidence: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    _validate_timestamps = field_validator("created_at", "updated_at")(require_timezone)

    @model_validator(mode="after")
    def validate_score_and_tier(self) -> "AuctionObservation":
        if abs(self.score - self.breakdown.total) > 1e-6:
            raise ValueError("observation score must equal breakdown total")
        if self.tier is AuctionObservationTier.CORE and self.score < 72:
            raise ValueError("core observation tier requires score of at least 72")
        if self.tier is AuctionObservationTier.RESERVE and not 54 <= self.score < 72:
            raise ValueError("reserve observation tier requires score from 54 to 71.99")
        return self


class FinalAuctionSnapshot(ContractModel):
    trade_date: date
    source_timestamp: datetime
    price: float = Field(gt=0)
    previous_close: float = Field(gt=0)
    limit_up: float = Field(gt=0)
    volume: float | None = Field(default=None, gt=0)
    amount: float | None = Field(default=None, gt=0)
    source: str = Field(min_length=1)

    _validate_source_timestamp = field_validator("source_timestamp")(require_timezone)

    @field_validator("volume", "amount", mode="before")
    @classmethod
    def legacy_zero_flow_is_missing(cls, value: Any) -> Any:
        """Read historical zero-flow snapshots as unavailable evidence."""

        return None if value == 0 else value


class AuctionScoreBreakdown(ContractModel):
    market_sentiment: float | None = Field(default=None, ge=0, le=20)
    sector_strength: float | None = Field(default=None, ge=0, le=20)
    previous_board: float | None = Field(default=None, ge=0, le=25)
    final_auction: float | None = Field(default=None, ge=0, le=25)
    popularity_fund: float | None = Field(default=None, ge=0, le=10)
    total: float = Field(ge=0, le=100)
    inputs: dict[str, Any] = Field(default_factory=dict)
    missing_reasons: dict[str, str] = Field(default_factory=dict)
    coverage_pct: float = Field(default=100, ge=0, le=100)
    critical_missing_reasons: dict[str, str] = Field(default_factory=dict)
    auxiliary_missing_reasons: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_total(self) -> "AuctionScoreBreakdown":
        component_sum = (
            (self.market_sentiment or 0)
            + (self.sector_strength or 0)
            + (self.previous_board or 0)
            + (self.final_auction or 0)
            + (self.popularity_fund or 0)
        )
        if abs(component_sum - self.total) > 1e-6:
            raise ValueError("auction score total must equal component sum")
        return self

class AuctionSignal(ContractModel):
    id: str = Field(min_length=1)
    trade_date: date
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    name: str = Field(min_length=1, max_length=80)
    strategy_version: str = Field(min_length=1)
    score: float = Field(ge=0, le=100)
    formal_state: AuctionFormalState
    breakdown: AuctionScoreBreakdown
    final_auction: FinalAuctionSnapshot | None
    risk_gate: RiskGate
    risk_flags: list[str] = Field(default_factory=list)
    created_at: datetime

    _validate_created_at = field_validator("created_at")(require_timezone)

    @model_validator(mode="after")
    def validate_snapshot_consistency(self) -> "AuctionSignal":
        if self.final_auction is None:
            if self.formal_state is not AuctionFormalState.INCOMPLETE:
                raise ValueError("only incomplete signal may omit final auction snapshot")
        elif self.trade_date != self.final_auction.trade_date:
            raise ValueError("signal and final auction trade date must match")
        if abs(self.score - self.breakdown.total) > 1e-6:
            raise ValueError("signal score must equal breakdown total")
        return self


class AuctionExecutionEvent(ContractModel):
    id: str = Field(min_length=1)
    signal_id: str = Field(min_length=1)
    state: AuctionExecutionState
    source_timestamp: datetime
    reference_price: float | None = Field(default=None, gt=0)
    reason: str = Field(min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

    _validate_times = field_validator("source_timestamp", "created_at")(require_timezone)


class AuctionSimulatedTrade(ContractModel):
    id: str = Field(min_length=1)
    signal_id: str = Field(min_length=1)
    strategy_version: str = Field(min_length=1)
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    name: str = Field(min_length=1, max_length=80)
    state: AuctionTradeState
    entry_timestamp: datetime
    entry_price: float = Field(gt=0)
    highest_price: float = Field(gt=0)
    mark_price: float | None = Field(default=None, gt=0)
    mark_return_pct: float | None = None
    mark_timestamp: datetime | None = None
    weakness_confirmations: int = Field(default=0, ge=0, le=2)
    pending_exit_reason: str | None = None
    exit_timestamp: datetime | None = None
    exit_price: float | None = Field(default=None, gt=0)
    exit_reason: str | None = None
    return_pct: float | None = None
    holding_trade_days: int = Field(default=0, ge=0)
    last_evaluated_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    _validate_times = field_validator(
        "entry_timestamp",
        "mark_timestamp",
        "exit_timestamp",
        "last_evaluated_at",
        "created_at",
        "updated_at",
    )(lambda value: require_timezone(value) if value is not None else value)

    @model_validator(mode="after")
    def validate_trade_state(self) -> "AuctionSimulatedTrade":
        exit_values = (self.exit_timestamp, self.exit_price, self.exit_reason)
        if any(value is not None for value in exit_values) and not all(
            value is not None for value in exit_values
        ):
            raise ValueError("exit fields must be recorded together")
        if self.state is AuctionTradeState.CLOSED and not all(
            value is not None for value in exit_values
        ):
            raise ValueError("closed trade requires complete exit fields")
        if self.state is not AuctionTradeState.CLOSED and any(
            value is not None for value in exit_values
        ):
            raise ValueError("open trade cannot contain exit fields")
        if self.state is AuctionTradeState.EXIT_PENDING and not self.pending_exit_reason:
            raise ValueError("pending trade requires an exit reason")
        if self.highest_price < self.entry_price:
            raise ValueError("highest price cannot be below entry price")
        return self


class AuctionTradeEvent(ContractModel):
    id: str = Field(min_length=1)
    trade_id: str = Field(min_length=1)
    kind: AuctionTradeEventKind
    source_timestamp: datetime
    reference_price: float | None = Field(default=None, gt=0)
    reason: str = Field(min_length=1)
    evidence: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

    _validate_times = field_validator("source_timestamp", "created_at")(require_timezone)


class AuctionOutcome(ContractModel):
    signal_id: str = Field(min_length=1)
    executable: bool
    exclusion_reason: str | None = None
    entry_timestamp: datetime | None = None
    entry_price: float | None = Field(default=None, gt=0)
    exit_timestamp: datetime | None = None
    exit_price: float | None = Field(default=None, gt=0)
    exit_reason: str | None = None
    baseline_open_price: float | None = Field(default=None, gt=0)
    return_1d: float | None = None
    return_3d: float | None = None
    return_5d: float | None = None
    baseline_return_1d: float | None = None
    baseline_return_3d: float | None = None
    baseline_return_5d: float | None = None
    max_favorable_1d: float | None = None
    max_adverse_1d: float | None = None
    next_day_limit_up: bool | None = None
    completed_at: datetime

    _validate_times = field_validator(
        "entry_timestamp",
        "exit_timestamp",
        "completed_at",
    )(
        lambda value: require_timezone(value) if value is not None else value
    )

    @model_validator(mode="after")
    def validate_entry(self) -> "AuctionOutcome":
        if self.executable and (self.entry_timestamp is None or self.entry_price is None):
            raise ValueError("executable outcome requires entry timestamp and price")
        if not self.executable and not self.exclusion_reason:
            raise ValueError("non-executable outcome requires exclusion reason")
        exit_values = (self.exit_timestamp, self.exit_price, self.exit_reason)
        if any(value is not None for value in exit_values) and not all(
            value is not None for value in exit_values
        ):
            raise ValueError("exit timestamp, price and reason must be recorded together")
        return self


class AuctionPerformance(ContractModel):
    strategy_version: str = Field(min_length=1)
    formal_signal_count: int = Field(ge=0)
    triggered_signal_count: int = Field(ge=0)
    execution_sample_count: int = Field(ge=0)
    baseline_sample_count: int = Field(ge=0)
    covered_trade_days: int = Field(ge=0)
    ready: bool
    minimum_samples: int = Field(default=30, ge=1)
    minimum_trade_days: int = Field(default=10, ge=1)
    win_rate_1d: float | None = Field(default=None, ge=0, le=100)
    win_rate_3d: float | None = Field(default=None, ge=0, le=100)
    win_rate_5d: float | None = Field(default=None, ge=0, le=100)
    baseline_win_rate_1d: float | None = Field(default=None, ge=0, le=100)
    average_return_1d: float | None = None
    median_return_1d: float | None = None
    average_return_3d: float | None = None
    average_return_5d: float | None = None
    average_max_favorable_1d: float | None = None
    average_max_adverse_1d: float | None = None
    daily_equal_weight_win_rate: float | None = Field(default=None, ge=0, le=100)
    next_day_limit_up_rate: float | None = Field(default=None, ge=0, le=100)
    execution_coverage_pct: float | None = Field(default=None, ge=0, le=100)
    cancel_count: int = Field(ge=0)
    untradeable_count: int = Field(ge=0)
    missed_opportunity_rate: float | None = Field(default=None, ge=0, le=100)
    maximum_drawdown_pct: float | None = Field(default=None, ge=0, le=100)
    completed_trade_count: int = Field(default=0, ge=0)
    closed_trades: list[AuctionSimulatedTrade] = Field(default_factory=list)
    open_trade_count: int = Field(default=0, ge=0)
    open_trades: list[AuctionSimulatedTrade] = Field(default_factory=list)
    trade_win_rate: float | None = Field(default=None, ge=0, le=100)
    average_trade_return: float | None = None
    average_open_return: float | None = None
    trade_maximum_drawdown_pct: float | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def validate_trade_contract(self) -> "AuctionPerformance":
        if self.completed_trade_count != len(self.closed_trades):
            raise ValueError("completed trade count must match closed trade rows")
        if self.open_trade_count != len(self.open_trades):
            raise ValueError("open trade count must match open trade rows")
        return self
