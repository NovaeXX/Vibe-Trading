from enum import Enum

from pydantic import Field

from novae_api.models.common import ContractModel


class MarketCode(str, Enum):
    A = "A"
    US = "US"
    KR = "KR"
    JP = "JP"


class InstrumentId(ContractModel):
    market: MarketCode
    symbol: str = Field(min_length=1, max_length=24)
