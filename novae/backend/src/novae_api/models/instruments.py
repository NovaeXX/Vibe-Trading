from dataclasses import dataclass
from enum import Enum


class MarketCode(str, Enum):
    A = "A"
    US = "US"
    KR = "KR"
    JP = "JP"


@dataclass(frozen=True, slots=True)
class InstrumentId:
    market: MarketCode
    symbol: str
