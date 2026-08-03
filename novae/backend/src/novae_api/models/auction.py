from datetime import date, datetime
from enum import Enum
from typing import Any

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
    ALLOW = "allow"
    WAIT = "wait"
    CANCEL = "cancel"
    UNTRADEABLE = "untradeable"


class FinalAuctionSnapshot(ContractModel):
    trade_date: date
    source_timestamp: datetime
    price: float = Field(gt=0)
    previous_close: float = Field(gt=0)
    limit_up: float = Field(gt=0)
    volume: float = Field(ge=0)
    amount: float = Field(ge=0)
    source: str = Field(min_length=1)

    _validate_source_timestamp = field_validator("source_timestamp")(require_timezone)


class AuctionScoreBreakdown(ContractModel):
    market_sentiment: float = Field(ge=0, le=20)
    sector_strength: float = Field(ge=0, le=20)
    previous_board: float = Field(ge=0, le=25)
    final_auction: float = Field(ge=0, le=25)
    popularity_fund: float = Field(ge=0, le=10)
    total: float = Field(ge=0, le=100)
    inputs: dict[str, Any] = Field(default_factory=dict)
    missing_reasons: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_total(self) -> "AuctionScoreBreakdown":
        component_sum = (
            self.market_sentiment
            + self.sector_strength
            + self.previous_board
            + self.final_auction
            + self.popularity_fund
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
    final_auction: FinalAuctionSnapshot
    risk_gate: RiskGate
    risk_flags: list[str] = Field(default_factory=list)
    created_at: datetime

    _validate_created_at = field_validator("created_at")(require_timezone)

    @model_validator(mode="after")
    def validate_snapshot_consistency(self) -> "AuctionSignal":
        if self.trade_date != self.final_auction.trade_date:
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


class AuctionOutcome(ContractModel):
    signal_id: str = Field(min_length=1)
    executable: bool
    exclusion_reason: str | None = None
    entry_timestamp: datetime | None = None
    entry_price: float | None = Field(default=None, gt=0)
    return_1d: float | None = None
    return_3d: float | None = None
    return_5d: float | None = None
    max_favorable_1d: float | None = None
    max_adverse_1d: float | None = None
    next_day_limit_up: bool | None = None
    completed_at: datetime

    _validate_times = field_validator("entry_timestamp", "completed_at")(
        lambda value: require_timezone(value) if value is not None else value
    )

    @model_validator(mode="after")
    def validate_entry(self) -> "AuctionOutcome":
        if self.executable and (self.entry_timestamp is None or self.entry_price is None):
            raise ValueError("executable outcome requires entry timestamp and price")
        if not self.executable and not self.exclusion_reason:
            raise ValueError("non-executable outcome requires exclusion reason")
        return self
