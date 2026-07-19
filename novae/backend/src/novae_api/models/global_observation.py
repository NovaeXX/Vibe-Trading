from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import Field, field_validator

from novae_api.models.common import ContractModel, require_timezone
from novae_api.models.instruments import InstrumentId, MarketCode


class DataAvailability(str, Enum):
    LIVE = "live"
    DELAYED = "delayed"
    STALE = "stale"
    UNAVAILABLE = "unavailable"


class DataStamp(ContractModel):
    source: str = Field(min_length=1)
    as_of: datetime | None
    availability: DataAvailability
    delay_minutes: int | None = Field(default=None, ge=0)
    message: str | None = None

    _validate_as_of = field_validator("as_of")(
        lambda value: require_timezone(value) if value is not None else value,
    )


class ObservationValue(ContractModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    value: float | None
    change_pct: float | None
    market: MarketCode | None = None
    unit: str | None = None
    stamp: DataStamp


class IndustryConstituent(ContractModel):
    instrument: InstrumentId
    name: str = Field(min_length=1)
    role: Literal["core", "secondary"]
    price: float | None
    change_pct: float | None
    weight: float | None = Field(default=None, ge=0, le=1)
    stamp: DataStamp


class IndustryMarketSummary(ObservationValue):
    market: MarketCode
    method: Literal["official", "novae_basket"] = "novae_basket"
    coverage_pct: float = Field(default=100, ge=0, le=100)


class IndustryIndexSummary(ObservationValue):
    category: str = Field(min_length=1)
    method: Literal["official", "novae_basket"]
    markets: list[MarketCode] = Field(min_length=1)
    coverage_pct: float = Field(default=100, ge=0, le=100)
    missing_markets: list[MarketCode] = Field(default_factory=list)
    market_summaries: list[IndustryMarketSummary] = Field(default_factory=list)

    @field_validator("markets")
    @classmethod
    def reject_duplicate_markets(cls, value: list[MarketCode]) -> list[MarketCode]:
        if len(value) != len(set(value)):
            raise ValueError("duplicate market")
        return value


class IndustryIndexDetail(ContractModel):
    summary: IndustryIndexSummary
    constituents: list[IndustryConstituent]


class AiIndustryCategory(ContractModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    industries: list[IndustryIndexSummary] = Field(min_length=1)


class DataWarning(ContractModel):
    scope: str = Field(min_length=1)
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class GlobalObservationSnapshot(ContractModel):
    generated_at: datetime
    macro_factors: list[ObservationValue]
    global_industries: list[IndustryIndexSummary]
    ai_chain_index: IndustryIndexSummary | None = None
    ai_categories: list[AiIndustryCategory]
    warnings: list[DataWarning] = Field(default_factory=list)

    _validate_generated_at = field_validator("generated_at")(require_timezone)
