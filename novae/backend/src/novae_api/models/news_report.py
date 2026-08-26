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


class AnalysisStatus(str, Enum):
    COMPLETED = "completed"
    FACTS_ONLY = "facts_only"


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
    summary: str = Field(min_length=1)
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
    content: str | None = None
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


class NewsImpactAnalysisResult(ContractModel):
    status: AnalysisStatus
    events: tuple[NewsEventAnalysis, ...] = ()
    warnings: tuple[str, ...] = ()


class DailyNewsReportContent(ContractModel):
    schema_version: Literal["news-report-v1"] = "news-report-v1"
    generated_at: datetime
    window_start: datetime
    window_end: datetime
    source_news_count: int = Field(ge=0)
    retained_event_count: int = Field(ge=0)
    status: AnalysisStatus
    important_event_summaries: list[str] = Field(default_factory=list)
    events: list[NewsEventAnalysis] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    _validate_times = field_validator(
        "generated_at",
        "window_start",
        "window_end",
    )(require_timezone)

    @model_validator(mode="after")
    def validate_counts_and_window(self) -> "DailyNewsReportContent":
        if self.window_start > self.window_end:
            raise ValueError("report window start cannot be after end")
        if self.retained_event_count != len(self.events):
            raise ValueError("retained event count must match events")
        if self.retained_event_count > self.source_news_count:
            raise ValueError("retained events cannot exceed source news count")
        return self
