from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import Field, field_validator, model_validator

from novae_api.models.common import ContractModel, require_timezone
from novae_api.models.instruments import MarketCode


class NewsCategory(str, Enum):
    POLICY_MACRO = "policy_macro"
    INDUSTRY_TECH = "industry_tech"
    COMPANY = "company"
    CAPITAL_REGULATORY = "capital_regulatory"
    COMMODITY = "commodity"
    INDEX = "index"


class ImpactDirection(str, Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"
    UNKNOWN = "unknown"


ImpactTargetKind = Literal["stock", "industry", "commodity", "index"]
ImpactRelation = Literal["explicit", "inferred"]
ImpactStrength = Literal["low", "medium", "high"]
ImpactHorizon = Literal["intraday", "short", "medium", "long"]


class ImpactTarget(ContractModel):
    kind: ImpactTargetKind
    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    market: MarketCode | None = None
    relation: ImpactRelation


class NewsEvent(ContractModel):
    event_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=500)
    summary: str = Field(min_length=1, max_length=2_000)
    category: NewsCategory
    published_at: datetime
    important: bool = False
    source_names: tuple[str, ...] = ()
    evidence_news_ids: tuple[str, ...] = ()
    classifications: tuple[str, ...] = ()
    targets: tuple[ImpactTarget, ...] = ()
    translated: bool = False

    _validate_published_at = field_validator("published_at")(require_timezone)


class NewsEventAnalysis(ContractModel):
    event_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=500)
    category: NewsCategory
    published_at: datetime
    source_names: list[str] = Field(min_length=1)
    summary: str = Field(min_length=1, max_length=2_000)
    targets: list[ImpactTarget] = Field(min_length=1)
    direction: ImpactDirection
    strength: ImpactStrength | None = None
    horizon: ImpactHorizon | None = None
    evidence_event_ids: list[str] = Field(min_length=1)
    caveat: str | None = Field(default=None, max_length=500)

    _validate_published_at = field_validator("published_at")(require_timezone)

    @model_validator(mode="after")
    def validate_unknown_direction(self) -> "NewsEventAnalysis":
        if self.direction is ImpactDirection.UNKNOWN and (
            self.strength is not None or self.horizon is not None
        ):
            raise ValueError("unknown impact cannot claim strength or horizon")
        return self
