from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from pydantic import Field, field_validator, model_validator
from zoneinfo import ZoneInfo

from novae_api.models.common import ContractModel, require_timezone
from novae_api.models.quant_strategy import STRATEGY_VERSION, StrategyAccountKind


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class IntentState(str, Enum):
    PENDING = "pending"
    FILLED = "filled"
    BLOCKED = "blocked"
    EXPIRED = "expired"
    DEFERRED_EXIT = "deferred_exit"


class ExitReason(str, Enum):
    STOP_LOSS = "stop_loss"
    TAKE_PROFIT = "take_profit"
    MAX_HOLD = "max_hold"


class FillSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class SimulationAccountConfig(ContractModel):
    account: StrategyAccountKind
    initial_cash: Decimal = Field(gt=0, decimal_places=2)
    max_positions: int = Field(default=10, ge=1, le=100)
    max_daily_entries: int = Field(default=2, ge=1, le=20)
    max_industry_positions: int = Field(default=4, ge=1, le=20)
    target_weight: Decimal = Field(
        default=Decimal("0.10"), gt=0, le=1, decimal_places=4
    )


class SimulationConfig(ContractModel):
    strategy_version: str = Field(default=STRATEGY_VERSION, min_length=1, max_length=64)
    accounts: list[SimulationAccountConfig] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def validate_three_accounts(self) -> "SimulationConfig":
        accounts = [item.account for item in self.accounts]
        if len(set(accounts)) != 3 or set(accounts) != set(StrategyAccountKind):
            raise ValueError("simulation config requires each strategy account once")
        return self


class StrategyAccount(ContractModel):
    account: StrategyAccountKind
    strategy_version: str = Field(min_length=1, max_length=64)
    cash: Decimal = Field(ge=0, decimal_places=2)
    initial_cash: Decimal = Field(gt=0, decimal_places=2)
    max_positions: int = Field(ge=1, le=100)
    max_daily_entries: int = Field(ge=1, le=20)
    max_industry_positions: int = Field(ge=1, le=20)
    target_weight: Decimal = Field(gt=0, le=1, decimal_places=4)


class SimulationIntent(ContractModel):
    id: str = Field(min_length=1, max_length=96)
    candidate_id: str = Field(min_length=1, max_length=96)
    lot_id: str | None = Field(default=None, max_length=96)
    account: StrategyAccountKind
    strategy_version: str = Field(default=STRATEGY_VERSION, min_length=1, max_length=64)
    full_code: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    side: FillSide
    state: IntentState
    requested_quantity: int = Field(gt=0)
    trigger_at: datetime
    reason: str = Field(min_length=1, max_length=128)
    created_at: datetime
    updated_at: datetime

    _validate_times = field_validator("trigger_at", "created_at", "updated_at")(
        require_timezone
    )

    @model_validator(mode="after")
    def validate_side_identity(self) -> "SimulationIntent":
        if self.updated_at < self.created_at:
            raise ValueError("intent update time cannot precede creation")
        if self.side is FillSide.BUY:
            if self.lot_id is not None or self.requested_quantity % 100:
                raise ValueError("buy intent requires a 100-share quantity and no lot")
        elif self.lot_id is None:
            raise ValueError("sell intent requires an existing lot")
        return self


class SimulationFill(ContractModel):
    id: str = Field(min_length=1, max_length=96)
    intent_id: str = Field(min_length=1, max_length=96)
    lot_id: str = Field(min_length=1, max_length=96)
    account: StrategyAccountKind
    strategy_version: str = Field(default=STRATEGY_VERSION, min_length=1, max_length=64)
    full_code: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    side: FillSide
    quantity: int = Field(gt=0)
    price: Decimal = Field(gt=0, decimal_places=6)
    fee: Decimal = Field(ge=0, decimal_places=2)
    trade_date: date
    source_timestamp: datetime
    provenance: dict = Field(min_length=1)
    signal_atr: Decimal | None = Field(default=None, gt=0, decimal_places=6)
    stop_price: Decimal | None = Field(default=None, gt=0, decimal_places=6)
    target_price: Decimal | None = Field(default=None, gt=0, decimal_places=6)

    _validate_source_timestamp = field_validator("source_timestamp")(
        require_timezone
    )

    @model_validator(mode="after")
    def validate_buy_lot(self) -> "SimulationFill":
        if self.source_timestamp.astimezone(SHANGHAI_TZ).date() != self.trade_date:
            raise ValueError("fill source timestamp must belong to trade date")
        lot_fields = (self.signal_atr, self.stop_price, self.target_price)
        if self.side is FillSide.BUY:
            if self.quantity % 100:
                raise ValueError("buy fill quantity must use a 100-share lot")
            if any(value is None for value in lot_fields):
                raise ValueError("buy fill requires ATR, stop and target")
        elif any(value is not None for value in lot_fields):
            raise ValueError("sell fill cannot redefine original lot controls")
        return self

    @property
    def gross_amount(self) -> Decimal:
        return self.price * self.quantity


class SimulationLot(ContractModel):
    id: str = Field(min_length=1, max_length=96)
    candidate_id: str = Field(min_length=1, max_length=96)
    account: StrategyAccountKind
    strategy_version: str = Field(min_length=1, max_length=64)
    full_code: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    entry_fill_id: str = Field(min_length=1, max_length=96)
    quantity: int = Field(ge=0)
    sellable_quantity: int = Field(ge=0)
    entry_trade_date: date
    entry_price: Decimal = Field(gt=0, decimal_places=6)
    signal_atr: Decimal = Field(gt=0, decimal_places=6)
    stop_price: Decimal = Field(gt=0, decimal_places=6)
    target_price: Decimal = Field(gt=0, decimal_places=6)
    holding_sessions: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_sellable_quantity(self) -> "SimulationLot":
        if self.sellable_quantity > self.quantity:
            raise ValueError("sellable quantity cannot exceed lot quantity")
        return self


def default_simulation_config() -> SimulationConfig:
    return SimulationConfig(accounts=[
        SimulationAccountConfig(
            account=account,
            initial_cash=Decimal("100000.00"),
        )
        for account in StrategyAccountKind
    ])
