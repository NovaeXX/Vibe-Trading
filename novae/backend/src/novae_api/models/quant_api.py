from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from novae_api.models.common import ContractModel, require_timezone
from novae_api.models.quant_strategy import StrategyAccountKind
from novae_api.models.simulation import FillSide, IntentState


class QuantApiModel(ContractModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, from_attributes=True,
        alias_generator=to_camel, populate_by_name=True,
    )


class QuantAccountSummary(QuantApiModel):
    account: StrategyAccountKind
    cash: Decimal
    initial_cash: Decimal
    equity: Decimal | None = None
    position_count: int = Field(ge=0)
    max_positions: int = Field(ge=1)
    daily_entry_count: int = Field(ge=0)
    max_daily_entries: int = Field(ge=1)
    industry_position_counts: dict[str, int] = Field(default_factory=dict)


class QuantCandidateView(QuantApiModel):
    id: str
    account: StrategyAccountKind
    signal_date: date
    full_code: str
    name: str
    industry: str | None = None
    score: float
    amount: float
    signal_atr: float
    reasons: list[str]
    wencai_enhanced: bool
    created_at: datetime


class SimulationIntentView(QuantApiModel):
    id: str
    candidate_id: str
    lot_id: str | None = None
    account: StrategyAccountKind
    full_code: str
    side: FillSide
    state: IntentState
    requested_quantity: int
    trigger_at: datetime
    reason: str
    updated_at: datetime


class SimulationPositionView(QuantApiModel):
    id: str
    candidate_id: str
    account: StrategyAccountKind
    full_code: str
    quantity: int
    sellable_quantity: int
    entry_trade_date: date
    entry_price: Decimal
    stop_price: Decimal
    target_price: Decimal
    holding_sessions: int


class SimulationFillView(QuantApiModel):
    id: str
    intent_id: str
    lot_id: str
    account: StrategyAccountKind
    full_code: str
    side: FillSide
    quantity: int
    price: Decimal
    fee: Decimal
    trade_date: date
    source_timestamp: datetime
    provenance: dict[str, Any]


class QuantPerformanceView(QuantApiModel):
    net_value: Decimal
    max_drawdown: Decimal
    realized_win_rate: Decimal
    realized_trades: int
    pending_exit_count: int
    plugin_coverage: Decimal
    fallback_coverage: Decimal
    as_of: date | None = None


class QuantSourceHealth(QuantApiModel):
    state: Literal["healthy", "degraded", "unavailable"]
    plugin_last_batch_at: datetime | None = None
    ws_last_event_at: datetime | None = None
    dropped_count: int = Field(default=0, ge=0)
    timestamp_regressions: int = Field(default=0, ge=0)
    rest_backfill_required: bool = False
    fallback_active: bool = False
    security_master_snapshot_id: str | None = None
    level2_state: Literal["available", "stale", "unavailable"] = "unavailable"
    level2_last_batch_at: datetime | None = None


class QuantDashboardResponse(QuantApiModel):
    simulation: Literal[True] = True
    strategy_version: str
    accounts: list[QuantAccountSummary]
    candidates: list[QuantCandidateView]
    buy_intents: list[SimulationIntentView]
    positions: list[SimulationPositionView]
    pending_exits: list[SimulationIntentView]
    trades: list[SimulationFillView]
    performance: QuantPerformanceView
    source_health: QuantSourceHealth
    updated_at: datetime

    _validate_updated_at = field_validator("updated_at")(require_timezone)


class QuantHealthResponse(QuantApiModel):
    strategy_version: str
    runtime_enabled: bool
    source_health: QuantSourceHealth
    updated_at: datetime

    _validate_updated_at = field_validator("updated_at")(require_timezone)


class QuantPhaseCommand(ContractModel):
    """External command body uses the public camel-case JSON field directly."""

    tradeDate: date

    @property
    def trade_date(self) -> date:
        return self.tradeDate


class QuantPhaseResult(QuantApiModel):
    strategy_version: str
    phase: str
    trade_date: date
    created_intents: int
    created_fills: int
    deferred_exits: int
    degraded: bool
    error_code: str | None = None
    result_hash: str
