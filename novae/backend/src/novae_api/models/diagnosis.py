from datetime import datetime
from enum import Enum

from pydantic import Field, field_validator

from novae_api.models.common import ContractModel, require_timezone
from novae_api.models.radar import EntryPlan, TechnicalSnapshot


class DiagnosisDimensionCode(str, Enum):
    TECHNICAL = "technical"
    NEWS = "news"
    FUND_FLOW = "fund_flow"
    FINANCIAL = "financial"
    VALUATION = "valuation"


class DiagnosisDimension(ContractModel):
    code: DiagnosisDimensionCode
    name: str = Field(min_length=1, max_length=20)
    score: float | None = Field(default=None, ge=0, le=100)
    conclusion: str = Field(min_length=1, max_length=160)
    evidence: list[str] = Field(default_factory=list, max_length=3)
    as_of: datetime | None = None
    completeness_pct: float = Field(ge=0, le=100)
    sources: list[str] = Field(default_factory=list)
    unavailable_reason: str | None = None

    _validate_as_of = field_validator("as_of")(
        lambda value: require_timezone(value) if value is not None else value
    )


class StockDiagnosis(ContractModel):
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    name: str = Field(min_length=1, max_length=80)
    current_price: float | None = Field(default=None, ge=0)
    generated_at: datetime
    data_as_of: datetime
    overall_score: float | None = Field(default=None, ge=0, le=100)
    conclusion: str = Field(min_length=1, max_length=240)
    dimensions: list[DiagnosisDimension]
    technical: TechnicalSnapshot | None = None
    entry_plan: EntryPlan
    warnings: list[str] = Field(default_factory=list)
    cached: bool = False
    ai_summary: str | None = None

    _validate_times = field_validator("generated_at", "data_as_of")(
        require_timezone
    )
