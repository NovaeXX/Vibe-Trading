from datetime import date
from enum import Enum

from pydantic import Field

from novae_api.models.common import ContractModel


class GrowthStage(str, Enum):
    ACCELERATING = "accelerating"
    EXPANDING = "expanding"
    MATURE = "mature"
    REPAIR = "repair"
    INSUFFICIENT_DATA = "insufficient_data"


class FinancialSnapshot(ContractModel):
    report_period: date | None = None
    financial_periods: int = Field(default=0, ge=0)
    revenue: float | None = None
    revenue_yoy: float | None = None
    operating_cost: float | None = None
    net_profit: float | None = None
    net_profit_yoy: float | None = None
    operating_cash_flow: float | None = None
    total_assets: float | None = None
    total_liabilities: float | None = None
    current_assets: float | None = None
    current_liabilities: float | None = None
    equity: float | None = None
    rd_expense: float | None = None
    ipo_date: date | None = None
    industry_code: str | None = None


class FundamentalProfile(ContractModel):
    report_period: date | None = None
    financial_periods: int = Field(default=0, ge=0)
    revenue_yoy: float | None = None
    net_profit_yoy: float | None = None
    gross_margin: float | None = None
    net_margin: float | None = None
    debt_ratio: float | None = None
    current_ratio: float | None = None
    ocf_to_profit: float | None = None
    roe: float | None = None
    rd_ratio: float | None = None
    pe_ttm: float | None = None
    pb: float | None = None
    market_cap: float | None = Field(default=None, ge=0)
    revenue: float | None = None
    net_profit: float | None = None
    operating_cash_flow: float | None = None
    missing_fields: list[str] = Field(default_factory=list)

