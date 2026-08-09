from datetime import datetime

from pydantic import Field, field_validator

from novae_api.models.common import ContractModel, RiskGate, require_timezone
from novae_api.models.market import Quote
from novae_api.models.radar import (
    EntryPlan,
    HistoricalPerformance,
    TechnicalSnapshot,
)


class DecisionSnapshot(ContractModel):
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    name: str = Field(min_length=1, max_length=80)
    sector: str | None = Field(default=None, max_length=80)
    quote: Quote
    score: float | None = Field(default=None, ge=0, le=100)
    dimension_scores: dict[str, float | None] = Field(default_factory=dict)
    dimension_statuses: dict[str, str] = Field(default_factory=dict)
    historical: HistoricalPerformance = Field(
        default_factory=lambda: HistoricalPerformance(
            sample_count=0,
            note="样本不足",
        )
    )
    confidence: float = Field(ge=0, le=100)
    risk_gate: RiskGate
    risk_flags: list[str] = Field(default_factory=list)
    technical: TechnicalSnapshot | None = None
    entry_plan: EntryPlan
    generated_at: datetime
    data_as_of: datetime
    warnings: list[str] = Field(default_factory=list)

    _validate_times = field_validator("generated_at", "data_as_of")(require_timezone)


class DecisionSnapshotBatch(ContractModel):
    snapshots: list[DecisionSnapshot]
    errors: dict[str, str] = Field(default_factory=dict)
