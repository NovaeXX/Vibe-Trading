from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator

from novae_api.models.common import ContractModel, require_timezone


class SignalSnapshot(ContractModel):
    code: str = Field(pattern=r"^\d{6}$")
    exchange: Literal["SH", "SZ"]
    name: str = Field(min_length=1, max_length=80)
    industry: str | None = None
    price: float | None = Field(default=None, gt=0)
    pct: float | None = None
    main_net_inflow: float | None = None
    main_net_ratio: float | None = None

    @property
    def qualified(self) -> str:
        return f"{self.code}.{self.exchange}"


class DragonTigerSummary(ContractModel):
    latest_date: date
    appearances_20d: int = Field(ge=1)
    net_buy: float
    turnover: float | None = Field(default=None, ge=0)
    reasons: list[str] = Field(default_factory=list)
    institutional_net: float | None = None
    anomaly: bool = False


class UnlockSummary(ContractModel):
    next_date: date
    ratio: float = Field(ge=0)
    max_ratio_date: date
    shares: float | None = Field(default=None, ge=0)
    stock_type: str | None = None


class AnnouncementRiskSummary(ContractModel):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    published_at: datetime
    category: str | None = None
    url: str = Field(min_length=1)
    pdf_url: str | None = None
    risk_level: Literal["info", "caution", "blocked"]
    parse_status: Literal["metadata", "ready", "unparseable", "failed"]

    _validate_published_at = field_validator("published_at")(require_timezone)
