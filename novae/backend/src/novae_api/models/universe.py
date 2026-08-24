from datetime import date, datetime
from enum import Enum

from typing import Any

from pydantic import Field, field_validator

from novae_api.models.common import ContractModel, require_timezone
from novae_api.models.market import Quote


class StockMaster(ContractModel):
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ|BJ)$")
    name: str = Field(min_length=1, max_length=80)
    board: str = Field(min_length=1, max_length=24)
    kind: str = Field(min_length=1, max_length=24)
    list_date: date | None = None
    org_id: str | None = Field(default=None, max_length=40)
    host_market_code: str | None = Field(default=None, min_length=1, max_length=32)

    @property
    def qualified(self) -> str:
        return f"{self.code}.{self.exchange}"


class LiquidityBasis(str, Enum):
    CURRENT_SESSION = "current_session"
    AVERAGE_20D = "average_20d"
    UNKNOWN = "unknown"


class LiquidityMetric(ContractModel):
    amount: float | None = Field(default=None, ge=0)
    basis: LiquidityBasis


class UniverseMember(ContractModel):
    security: StockMaster
    quote: Quote | None = None
    liquidity: LiquidityMetric
    eligible: bool
    exclusion_reasons: list[str] = Field(default_factory=list)


class UniverseSnapshot(ContractModel):
    source: str = Field(min_length=1)
    as_of: datetime
    total_count: int = Field(ge=0)
    eligible_count: int = Field(ge=0)
    members: list[UniverseMember]
    exclusion_counts: dict[str, int] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)

    _validate_as_of = field_validator("as_of")(require_timezone)


class SecurityMasterSnapshot(ContractModel):
    snapshot_id: str = Field(pattern=r"^[a-f0-9-]{16,64}$")
    captured_at: datetime
    source: str = Field(min_length=1, max_length=64)
    plugin_version: str = Field(min_length=1, max_length=32)
    complete: bool
    partition_report: dict[str, Any]
    record_count: int = Field(ge=0)
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    records: list[StockMaster]
    published_at: datetime | None = None

    _validate_times = field_validator("captured_at", "published_at")(
        lambda value: require_timezone(value) if value is not None else value
    )
