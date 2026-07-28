from enum import Enum
from datetime import datetime

from pydantic import Field, field_validator, model_validator

from novae_api.models.common import (
    ContractModel,
    DataMeta,
    JobState,
    RiskGate,
    require_timezone,
)
from novae_api.models.market import Quote
from novae_api.models.signals import (
    AnnouncementRiskSummary,
    DragonTigerSummary,
    UnlockSummary,
)


class EntryState(str, Enum):
    READY = "ready"
    NEAR_ENTRY = "near_entry"
    WAIT_PULLBACK = "wait_pullback"
    NOT_PARTICIPATING = "not_participating"
    WAIT_CONFIRMATION = "wait_confirmation"
    DO_NOT_CHASE = "do_not_chase"
    BLOCKED = "blocked"
    INSUFFICIENT_DATA = "insufficient_data"


class TrendState(str, Enum):
    BULL = "bull"
    BEAR = "bear"
    RANGE = "range"


class RsiState(str, Enum):
    EXTREME_OVERSOLD = "extreme_oversold"
    RECOVERING = "recovering"
    PULLBACK = "pullback"
    STRONG = "strong"
    OVERHEATED = "overheated"


class FibonacciState(str, Enum):
    BREAKOUT = "breakout"
    SHALLOW_PULLBACK = "shallow_pullback"
    GOLDEN_PULLBACK = "golden_pullback"
    DEEP_PULLBACK = "deep_pullback"
    BEAR_REBOUND = "bear_rebound"
    INVALIDATED = "invalidated"


class TradeSetup(str, Enum):
    TREND_PULLBACK = "trend_pullback"
    VOLUME_BREAKOUT = "volume_breakout"
    RANGE_STABILIZATION = "range_stabilization"


class MarketHeatState(str, Enum):
    PANIC = "panic"
    WEAK = "weak"
    NEUTRAL = "neutral"
    ACTIVE = "active"
    HOT = "hot"
    UNAVAILABLE = "unavailable"


class OpportunityScoreSnapshot(ContractModel):
    base_value_score: float = Field(ge=0, le=100)
    intraday_opportunity_score: float | None = Field(default=None, ge=0, le=100)
    intraday_adjustment: float = Field(ge=-8, le=8)
    current_opportunity_score: float = Field(ge=0, le=100)
    intraday_coverage_pct: float = Field(default=0, ge=0, le=100)


class MarketHeatSnapshot(ContractModel):
    score: float | None = Field(default=None, ge=0, le=100)
    state: MarketHeatState
    components: dict[str, float | None] = Field(default_factory=dict)
    coverage_pct: float = Field(ge=0, le=100)
    degraded: bool = False
    reason: str | None = None


class TechnicalSnapshot(ContractModel):
    ma5: float = Field(gt=0)
    ma10: float = Field(gt=0)
    ma20: float = Field(gt=0)
    ma60: float | None = Field(default=None, gt=0)
    ma200: float | None = Field(default=None, gt=0)
    atr14: float = Field(gt=0)
    atr_percent: float | None = Field(default=None, ge=0)
    atr_lower: float | None = Field(default=None, gt=0)
    atr_upper: float | None = Field(default=None, gt=0)
    rsi14: float | None = Field(default=None, ge=0, le=100)
    rsi_state: RsiState | None = None
    bull_confirmation_sessions_ago: int | None = Field(default=None, ge=0, le=3)
    trend_state: TrendState | None = None
    support: float = Field(gt=0)
    resistance: float = Field(gt=0)
    trend_score: float = Field(ge=0, le=100)
    fibonacci_score: float | None = Field(default=None, ge=0, le=100)
    fibonacci_state: FibonacciState | None = None
    fibonacci_swing_low: float | None = Field(default=None, gt=0)
    fibonacci_swing_high: float | None = Field(default=None, gt=0)
    fibonacci_23_6: float | None = Field(default=None, gt=0)
    fibonacci_38_2: float | None = Field(default=None, gt=0)
    fibonacci_50: float | None = Field(default=None, gt=0)
    fibonacci_61_8: float | None = Field(default=None, gt=0)
    fibonacci_78_6: float | None = Field(default=None, gt=0)
    as_of: datetime | None = None

    _validate_as_of = field_validator("as_of")(
        lambda value: require_timezone(value) if value is not None else value
    )


class EntryPlan(ContractModel):
    state: EntryState
    setup: TradeSetup | None = None
    entry_low: float | None = Field(default=None, gt=0)
    entry_high: float | None = Field(default=None, gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    target_low: float | None = Field(default=None, gt=0)
    target_high: float | None = Field(default=None, gt=0)
    trailing_stop: float | None = Field(default=None, gt=0)
    risk_reward_ratio: float | None = Field(default=None, gt=0)
    break_even_win_rate: float | None = Field(default=None, ge=0, le=100)
    confirmation_price: float | None = Field(default=None, gt=0)
    minimum_volume_ratio: float | None = Field(default=None, ge=0)
    missing_conditions: list[str] = Field(default_factory=list)
    trigger: str = Field(min_length=1)
    rationale: str = Field(min_length=1)


class HistoricalReliability(str, Enum):
    INSUFFICIENT = "insufficient"
    PROVISIONAL = "provisional"
    RELIABLE = "reliable"


class HistoricalPerformance(ContractModel):
    sample_count: int = Field(ge=0)
    reliability: HistoricalReliability | None = None
    minimum_required: int = Field(default=30, ge=1)
    win_rate_1d: float | None = Field(default=None, ge=0, le=100)
    win_rate_3d: float | None = Field(default=None, ge=0, le=100)
    win_rate_5d: float | None = Field(default=None, ge=0, le=100)
    avg_return_1d: float | None = None
    avg_return_3d: float | None = None
    avg_return_5d: float | None = None
    note: str = Field(min_length=1)

    @model_validator(mode="after")
    def derive_reliability(self) -> "HistoricalPerformance":
        if self.reliability is None:
            if self.sample_count >= self.minimum_required:
                self.reliability = HistoricalReliability.RELIABLE
            elif self.sample_count >= min(10, self.minimum_required):
                self.reliability = HistoricalReliability.PROVISIONAL
            else:
                self.reliability = HistoricalReliability.INSUFFICIENT
        return self


class RadarRow(ContractModel):
    rank: int = Field(ge=1)
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    name: str = Field(min_length=1, max_length=80)
    score: float = Field(ge=0, le=100)
    opportunity: OpportunityScoreSnapshot | None = None
    confidence: float = Field(ge=0, le=100)
    risk_gate: RiskGate
    risk_flags: list[str] = Field(default_factory=list)
    risk_data_complete: bool = False
    dimension_scores: dict[str, float | None]
    contributions: dict[str, float]
    missing_dimensions: list[str] = Field(default_factory=list)
    timing_score: float | None = None
    quote: Quote
    sector: str | None = None
    catalyst_labels: list[str] = Field(default_factory=list)
    historical: HistoricalPerformance
    technical: TechnicalSnapshot | None = None
    entry_plan: EntryPlan
    rank_change: int | None = None
    dragon_tiger: DragonTigerSummary | None = None
    unlock: UnlockSummary | None = None
    announcements: list[AnnouncementRiskSummary] = Field(default_factory=list)


class DimensionQuality(ContractModel):
    available_count: int = Field(ge=0)
    total_count: int = Field(ge=0)
    coverage_pct: float = Field(ge=0, le=100)
    source: str = Field(min_length=1)
    as_of: datetime | None = None
    degraded: bool = False
    reason: str | None = None


class RadarDataQuality(ContractModel):
    dimensions: dict[str, DimensionQuality]
    complete_dimensions: list[str] = Field(default_factory=list)
    missing_dimensions: list[str] = Field(default_factory=list)
    stale_dimensions: list[str] = Field(default_factory=list)


class RadarRanking(ContractModel):
    meta: DataMeta
    score_version: str = Field(min_length=1)
    shadow_strategy_version: str | None = Field(default=None, min_length=1)
    universe_count: int = Field(ge=0)
    eligible_count: int = Field(ge=0)
    candidate_count: int = Field(ge=0)
    blocked_count: int = Field(ge=0)
    market_heat: MarketHeatSnapshot | None = None
    data_quality: RadarDataQuality
    rows: list[RadarRow]


class RadarReadResponse(ContractModel):
    data: RadarRanking | None = None
    refresh_job: JobState | None = None
    message: str | None = None
