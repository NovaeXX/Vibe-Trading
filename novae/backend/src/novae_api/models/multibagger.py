from pydantic import Field

from novae_api.models.common import ContractModel, DataMeta, JobState, RiskGate
from novae_api.models.fundamentals import FundamentalProfile, GrowthStage
from novae_api.models.market import Quote
from novae_api.models.radar import TechnicalSnapshot


class PotentialRow(ContractModel):
    rank: int = Field(ge=1)
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    name: str = Field(min_length=1, max_length=80)
    score: float = Field(ge=0, le=100)
    confidence: float = Field(ge=0, le=100)
    growth_stage: GrowthStage
    risk_gate: RiskGate
    risk_flags: list[str] = Field(default_factory=list)
    dimension_scores: dict[str, float | None]
    contributions: dict[str, float]
    missing_dimensions: list[str] = Field(default_factory=list)
    quote: Quote
    fundamentals: FundamentalProfile
    technical: TechnicalSnapshot | None = None
    sector: str | None = None
    catalyst_labels: list[str] = Field(default_factory=list)
    research_summary: str = Field(min_length=1)
    rank_change: int | None = None


class PotentialRanking(ContractModel):
    meta: DataMeta
    score_version: str = Field(min_length=1)
    method_note: str = Field(min_length=1)
    universe_count: int = Field(ge=0)
    eligible_count: int = Field(ge=0)
    candidate_count: int = Field(ge=0)
    deep_candidate_count: int = Field(ge=0)
    blocked_count: int = Field(ge=0)
    rows: list[PotentialRow]


class PotentialReadResponse(ContractModel):
    data: PotentialRanking | None = None
    refresh_job: JobState | None = None
    message: str | None = None

