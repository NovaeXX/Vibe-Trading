from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from novae_api.models.common import ContractModel, require_timezone


STRATEGY_VERSION = "a-stock-enhanced-v1.0.0"


class StrategyAccountKind(str, Enum):
    RSI = "rsi"
    MARKET_STABILIZATION = "market_stabilization"
    COMPOSITE_69 = "composite_69"


class QuantCandidate(ContractModel):
    id: str = Field(min_length=1, max_length=96)
    strategy_version: str = Field(default=STRATEGY_VERSION, min_length=1, max_length=64)
    account: StrategyAccountKind
    signal_date: date
    full_code: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    name: str = Field(min_length=1, max_length=80)
    industry: str | None = Field(default=None, max_length=80)
    score: float = Field(ge=0, le=100)
    amount: float = Field(ge=0)
    signal_atr: float = Field(gt=0)
    reasons: list[str] = Field(min_length=1)
    wencai_enhanced: bool = False
    input_snapshot_id: str = Field(min_length=1, max_length=96)
    created_at: datetime

    _validate_created_at = field_validator("created_at")(require_timezone)


class QuantCandidateRun(ContractModel):
    id: str = Field(min_length=1, max_length=96)
    strategy_version: str = Field(default=STRATEGY_VERSION, min_length=1, max_length=64)
    signal_date: date
    security_master_snapshot_id: str = Field(min_length=16, max_length=96)
    bar_content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    wencai_snapshot_id: str | None = Field(default=None, max_length=96)
    wencai_state: Literal["available", "unavailable", "disabled"]
    inputs: dict[str, Any]
    created_at: datetime

    _validate_created_at = field_validator("created_at")(require_timezone)

    @model_validator(mode="after")
    def validate_wencai_identity(self) -> "QuantCandidateRun":
        if (self.wencai_state == "available") != (
            self.wencai_snapshot_id is not None
        ):
            raise ValueError("available Wencai state requires exactly one snapshot ID")
        return self
