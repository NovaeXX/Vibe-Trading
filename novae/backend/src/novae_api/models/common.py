from datetime import date, datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class MarketPhase(str, Enum):
    PRE_MARKET = "pre_market"
    INTRADAY = "intraday"
    LUNCH_BREAK = "lunch_break"
    AFTER_CLOSE = "after_close"
    HOLIDAY = "holiday"


class CacheState(str, Enum):
    FRESH = "fresh"
    CACHED = "cached"
    STALE = "stale"
    UNAVAILABLE = "unavailable"


class RiskGate(str, Enum):
    PASSED = "passed"
    CAUTION = "caution"
    BLOCKED = "blocked"


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


def require_timezone(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone-aware datetime is required")
    return value


class DataProvenance(ContractModel):
    source: str = Field(min_length=1)
    source_timestamp: datetime
    received_at: datetime
    freshness: Literal["fresh", "stale", "unknown"]
    fallback_used: bool = False
    trace_id: str | None = Field(default=None, max_length=128)
    plugin_version: str | None = Field(default=None, max_length=32)
    fallback_source: str | None = Field(default=None, max_length=64)
    fallback_source_timestamp: datetime | None = None

    _validate_timestamps = field_validator(
        "source_timestamp", "received_at", "fallback_source_timestamp"
    )(lambda value: require_timezone(value) if value is not None else value)


class DataMeta(ContractModel):
    source: str = Field(min_length=1)
    as_of: datetime
    trade_date: date
    market_phase: MarketPhase
    cache_state: CacheState
    warnings: list[str] = Field(default_factory=list)

    _validate_as_of = field_validator("as_of")(require_timezone)


class JobState(ContractModel):
    id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    status: JobStatus
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime

    _validate_times = field_validator(
        "started_at",
        "finished_at",
        "created_at",
        "updated_at",
    )(lambda value: require_timezone(value) if value is not None else value)
