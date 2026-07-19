from datetime import datetime
from enum import Enum

from pydantic import Field, field_validator

from novae_api.models.common import ContractModel, require_timezone


class BacktestStrategy(str, Enum):
    LEGACY = "legacy"
    ATR_RSI_V1_SHADOW = "atr-rsi-v1-shadow"


class BacktestHorizonMetric(ContractModel):
    days: int = Field(ge=1, le=20)
    sample_count: int = Field(ge=0)
    win_rate_pct: float | None = Field(default=None, ge=0, le=100)
    average_return_pct: float | None = None
    median_return_pct: float | None = None


class StrategyBacktestResult(ContractModel):
    strategy: BacktestStrategy
    symbol: str = Field(min_length=1, max_length=24)
    bar_count: int = Field(ge=0)
    signal_count: int = Field(ge=0)
    start_at: datetime | None = None
    end_at: datetime | None = None
    horizons: list[BacktestHorizonMetric]
    max_adverse_excursion_pct: float = Field(le=0)
    max_drawdown_pct: float = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)

    _validate_times = field_validator("start_at", "end_at")(
        lambda value: require_timezone(value) if value is not None else value
    )


class UpgradeDecision(ContractModel):
    eligible: bool
    minimum_signals: int = Field(ge=1)
    reasons: list[str] = Field(default_factory=list)


class BacktestComparison(ContractModel):
    legacy: StrategyBacktestResult
    shadow: StrategyBacktestResult
    upgrade: UpgradeDecision
    recommended_strategy: BacktestStrategy
