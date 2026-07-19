from datetime import datetime

from pydantic import Field, field_validator, model_validator

from novae_api.models.common import ContractModel, require_timezone
from novae_api.models.instruments import MarketCode


class PortfolioPositionCreate(ContractModel):
    market: MarketCode = MarketCode.A
    symbol: str = Field(min_length=1, max_length=24)
    name: str | None = Field(default=None, max_length=80)
    quantity: float = Field(gt=0)
    average_cost: float = Field(gt=0)


class PortfolioPositionUpdate(ContractModel):
    name: str | None = Field(default=None, max_length=80)
    quantity: float | None = Field(default=None, gt=0)
    average_cost: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def require_change(self) -> "PortfolioPositionUpdate":
        if self.name is None and self.quantity is None and self.average_cost is None:
            raise ValueError("at least one position field is required")
        return self


class PortfolioPosition(ContractModel):
    id: str = Field(min_length=1)
    market: MarketCode
    symbol: str = Field(min_length=1, max_length=24)
    code: str | None = Field(default=None, pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=80)
    quantity: float = Field(gt=0)
    average_cost: float = Field(gt=0)
    latest_price: float | None = Field(default=None, ge=0)
    market_value: float | None = None
    unrealized_pnl: float | None = None
    return_percent: float | None = None
    quote_available: bool
    quote_as_of: datetime | None = None
    created_at: datetime
    updated_at: datetime

    _validate_times = field_validator("quote_as_of", "created_at", "updated_at")(
        lambda value: require_timezone(value) if value is not None else value
    )


class PortfolioPositionsResponse(ContractModel):
    items: list[PortfolioPosition]
    quote_warning: str | None = None
