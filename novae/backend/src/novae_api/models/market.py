from datetime import datetime

from pydantic import Field, field_validator, model_validator

from novae_api.models.common import ContractModel, require_timezone


class Quote(ContractModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=80)
    price: float | None = Field(default=None, ge=0)
    pct: float | None = None
    volume: float | None = Field(default=None, ge=0)
    amount: float | None = Field(default=None, ge=0)
    turnover: float | None = Field(default=None, ge=0)


class KlineBar(ContractModel):
    timestamp: datetime
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)
    amount: float | None = Field(default=None, ge=0)

    _validate_timestamp = field_validator("timestamp")(require_timezone)

    @model_validator(mode="after")
    def validate_price_range(self) -> "KlineBar":
        if self.high < max(self.open, self.low, self.close):
            raise ValueError("high must cover open, low and close")
        if self.low > min(self.open, self.high, self.close):
            raise ValueError("low must cover open, high and close")
        return self
