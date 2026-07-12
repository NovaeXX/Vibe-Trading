from dataclasses import dataclass
from datetime import date
from enum import Enum

from novae_api.models.market import Quote
from novae_api.models.universe import StockMaster


class ExclusionReason(str, Enum):
    NON_EQUITY = "non_equity"
    UNSUPPORTED_BOARD = "unsupported_board"
    RISK_NAME = "risk_name"
    NEW_LISTING = "new_listing"
    MISSING_QUOTE = "missing_quote"
    MISSING_PRICE = "missing_price"
    SUSPENDED = "suspended"
    MISSING_LIQUIDITY = "missing_liquidity"
    LOW_LIQUIDITY = "low_liquidity"


@dataclass(frozen=True, slots=True)
class EligibilityResult:
    eligible: bool
    reasons: tuple[ExclusionReason, ...]


class EligibilityPolicy:
    def __init__(
        self,
        *,
        minimum_listing_days: int = 60,
        minimum_liquidity_amount: float = 50_000_000,
    ) -> None:
        if minimum_listing_days < 0:
            raise ValueError("minimum_listing_days cannot be negative")
        if minimum_liquidity_amount < 0:
            raise ValueError("minimum_liquidity_amount cannot be negative")
        self.minimum_listing_days = minimum_listing_days
        self.minimum_liquidity_amount = minimum_liquidity_amount
        self._supported_boards = frozenset({"main", "chinext", "star"})

    def evaluate(
        self,
        security: StockMaster,
        quote: Quote | None,
        *,
        as_of: date,
        liquidity_amount: float | None,
        is_suspended: bool = False,
    ) -> EligibilityResult:
        reasons = list(self.security_reasons(security, as_of=as_of))

        if quote is None:
            reasons.append(ExclusionReason.MISSING_QUOTE)
        elif quote.price is None:
            reasons.append(ExclusionReason.MISSING_PRICE)

        if is_suspended:
            reasons.append(ExclusionReason.SUSPENDED)

        if liquidity_amount is None:
            reasons.append(ExclusionReason.MISSING_LIQUIDITY)
        elif liquidity_amount < self.minimum_liquidity_amount:
            reasons.append(ExclusionReason.LOW_LIQUIDITY)

        unique_reasons = tuple(dict.fromkeys(reasons))
        return EligibilityResult(eligible=not unique_reasons, reasons=unique_reasons)

    def security_reasons(
        self,
        security: StockMaster,
        *,
        as_of: date,
    ) -> tuple[ExclusionReason, ...]:
        reasons: list[ExclusionReason] = []
        if security.kind != "equity":
            reasons.append(ExclusionReason.NON_EQUITY)
        if security.board not in self._supported_boards:
            reasons.append(ExclusionReason.UNSUPPORTED_BOARD)
        if self._has_risk_name(security.name):
            reasons.append(ExclusionReason.RISK_NAME)
        if security.list_date is not None:
            listing_days = (as_of - security.list_date).days
            if listing_days < self.minimum_listing_days:
                reasons.append(ExclusionReason.NEW_LISTING)
        return tuple(dict.fromkeys(reasons))

    @staticmethod
    def _has_risk_name(name: str) -> bool:
        normalized = "".join(name.upper().split())
        return "退" in normalized or normalized.startswith(
            ("ST", "*ST", "S*ST", "SST", "PT")
        )
