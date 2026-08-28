from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from novae_api.models.common import (
    ContractModel,
    DataMeta,
    DataProvenance,
    require_timezone,
)


class BoardKind(str, Enum):
    INDUSTRY = "industry"
    CONCEPT = "concept"


class DataMode(str, Enum):
    LIVE = "live"
    PREVIOUS_CLOSE = "previous_close"
    OFFICIAL_CLOSE = "official_close"


class KlineInterval(str, Enum):
    MINUTE_1 = "1m"
    MINUTE_5 = "5m"
    MINUTE_15 = "15m"
    MINUTE_30 = "30m"
    MINUTE_60 = "60m"
    DAY_1 = "1d"
    WEEK_1 = "1w"
    MONTH_1 = "1M"


class KlineSignalKind(str, Enum):
    TREND_STABILIZING = "trend_stabilizing"
    BULL_CONFIRMED = "bull_confirmed"
    PULLBACK_WARNING = "pullback_warning"
    TREND_WEAKENING = "trend_weakening"


class KlineSignalPosition(str, Enum):
    ABOVE = "above"
    BELOW = "below"


class SectionState(str, Enum):
    FRESH = "fresh"
    CACHED = "cached"
    STALE = "stale"
    UNAVAILABLE = "unavailable"


class Quote(ContractModel):
    code: str = Field(min_length=1, max_length=20)
    exchange: str | None = Field(default=None, max_length=8)
    name: str = Field(min_length=1, max_length=80)
    price: float | None = Field(default=None, ge=0)
    pct: float | None = None
    volume: float | None = Field(default=None, ge=0)
    amount: float | None = Field(default=None, ge=0)
    turnover: float | None = Field(default=None, ge=0)
    previous_close: float | None = Field(default=None, ge=0)
    open: float | None = Field(default=None, ge=0)
    high: float | None = Field(default=None, ge=0)
    low: float | None = Field(default=None, ge=0)
    pe_ttm: float | None = None
    pe_static: float | None = None
    pb: float | None = None
    market_cap: float | None = Field(default=None, ge=0)
    float_market_cap: float | None = Field(default=None, ge=0)
    limit_up: float | None = Field(default=None, ge=0)
    limit_down: float | None = Field(default=None, ge=0)
    volume_ratio: float | None = Field(default=None, ge=0)
    amplitude: float | None = Field(default=None, ge=0)
    timestamp: datetime | None = None
    is_suspended: bool | None = None
    trade_date: date | None = None
    provenance: DataProvenance | None = None

    _validate_timestamp = field_validator("timestamp")(
        lambda value: require_timezone(value) if value is not None else value
    )


class KlineBar(ContractModel):
    timestamp: datetime
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)
    amount: float | None = Field(default=None, ge=0)
    provenance: DataProvenance | None = None

    _validate_timestamp = field_validator("timestamp")(require_timezone)

    @model_validator(mode="after")
    def validate_price_range(self) -> "KlineBar":
        if self.high < max(self.open, self.low, self.close):
            raise ValueError("high must cover open, low and close")
        if self.low > min(self.open, self.high, self.close):
            raise ValueError("low must cover open, high and close")
        return self


class WencaiSnapshot(ContractModel):
    query_text: str = Field(min_length=1)
    signal_date: date
    rows: list[dict[str, Any]] = Field(default_factory=list)
    source: str = Field(min_length=1)
    source_timestamp: datetime
    freshness: Literal["fresh", "stale", "unknown"]
    trace_id: str | None = None

    _validate_source_timestamp = field_validator("source_timestamp")(
        require_timezone
    )



class KlineSignal(ContractModel):
    timestamp: datetime
    kind: KlineSignalKind
    price: float = Field(gt=0)
    position: KlineSignalPosition

    _validate_timestamp = field_validator("timestamp")(require_timezone)

class LiveQuoteBatch(ContractModel):
    meta: DataMeta
    requested_count: int = Field(ge=0)
    quotes: list[Quote]
    missing_symbols: list[str] = Field(default_factory=list)
    stale_symbols: list[str] = Field(default_factory=list)


class SparklinePoint(ContractModel):
    timestamp: datetime
    price: float = Field(gt=0)

    _validate_timestamp = field_validator("timestamp")(require_timezone)


class SparklineSeries(ContractModel):
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    points: list[SparklinePoint]


class SparklineBatch(ContractModel):
    meta: DataMeta
    requested_count: int = Field(ge=0)
    series: list[SparklineSeries]
    missing_symbols: list[str] = Field(default_factory=list)


class KlineSeries(ContractModel):
    meta: DataMeta
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    interval: KlineInterval
    bars: list[KlineBar]
    signals: list[KlineSignal] = Field(default_factory=list)


class BoardSnapshot(ContractModel):
    rank: int = Field(ge=1)
    kind: BoardKind
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    pct: float | None = None
    up_count: int | None = Field(default=None, ge=0)
    down_count: int | None = Field(default=None, ge=0)
    leader: str | None = None
    leader_pct: float | None = None
    main_net_inflow: float | None = None
    main_net_ratio: float | None = None


class MarketSentiment(ContractModel):
    trade_date: date
    limit_up_count: int | None = Field(default=None, ge=0)
    broken_limit_count: int | None = Field(default=None, ge=0)
    limit_down_count: int | None = Field(default=None, ge=0)
    break_rate: float | None = Field(default=None, ge=0, le=100)
    max_streak: int | None = Field(default=None, ge=1)
    streak_ladder: dict[int, int] = Field(default_factory=dict)


class MarketOverview(ContractModel):
    meta: DataMeta
    data_mode: DataMode
    indices: list[Quote]
    industries: list[BoardSnapshot]
    concepts: list[BoardSnapshot]
    sentiment: MarketSentiment | None
    sections: dict[str, SectionState]
