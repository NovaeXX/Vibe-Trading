from pydantic import Field

from novae_api.models.common import ContractModel, RiskGate
from novae_api.models.market import Quote


class RankingRow(ContractModel):
    rank: int = Field(ge=1)
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=80)
    score: float = Field(ge=0, le=100)
    confidence: float = Field(ge=0, le=100)
    risk_gate: RiskGate
    factors: dict[str, float | None] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    quote: Quote | None = None
    sector: str | None = None
    rank_change: int | None = None
