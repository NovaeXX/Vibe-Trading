from datetime import date, datetime, timezone

import pytest

from novae_api.models.market import Quote
from novae_api.models.universe import StockMaster
from novae_api.services.eligibility import EligibilityPolicy, ExclusionReason


AS_OF = date(2026, 7, 10)


def make_master(
    *,
    code: str = "600519",
    exchange: str = "SH",
    name: str = "贵州茅台",
    board: str = "main",
    kind: str = "equity",
    list_date: date | None = date(2001, 8, 27),
) -> StockMaster:
    return StockMaster(
        code=code,
        exchange=exchange,
        name=name,
        board=board,
        kind=kind,
        list_date=list_date,
    )


def make_quote(*, price: float | None = 1500.0, amount: float | None = 2_000_000_000) -> Quote:
    return Quote(
        code="600519",
        exchange="SH",
        name="贵州茅台",
        price=price,
        previous_close=1490.0,
        amount=amount,
        timestamp=datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc),
    )


def test_old_liquid_a_share_is_eligible() -> None:
    result = EligibilityPolicy().evaluate(
        make_master(),
        make_quote(),
        as_of=AS_OF,
        liquidity_amount=300_000_000,
    )

    assert result.eligible is True
    assert result.reasons == ()


@pytest.mark.parametrize(
    ("master", "reason"),
    [
        (make_master(name="ST示例"), ExclusionReason.RISK_NAME),
        (make_master(name="退市示例"), ExclusionReason.RISK_NAME),
        (
            make_master(code="832000", exchange="BJ", board="beijing"),
            ExclusionReason.UNSUPPORTED_BOARD,
        ),
        (
            make_master(code="510300", board="unknown", kind="fund"),
            ExclusionReason.NON_EQUITY,
        ),
        (
            make_master(code="900901", board="unknown", kind="b_share"),
            ExclusionReason.NON_EQUITY,
        ),
        (
            make_master(code="603999", list_date=date(2026, 6, 15)),
            ExclusionReason.NEW_LISTING,
        ),
    ],
)
def test_security_level_risks_are_excluded(master: StockMaster, reason: ExclusionReason) -> None:
    result = EligibilityPolicy().evaluate(
        master,
        make_quote(),
        as_of=AS_OF,
        liquidity_amount=300_000_000,
    )

    assert result.eligible is False
    assert reason in result.reasons


def test_missing_price_is_not_converted_to_zero() -> None:
    quote = make_quote(price=None)

    result = EligibilityPolicy().evaluate(
        make_master(),
        quote,
        as_of=AS_OF,
        liquidity_amount=300_000_000,
    )

    assert quote.price is None
    assert result.eligible is False
    assert ExclusionReason.MISSING_PRICE in result.reasons


def test_suspended_security_is_excluded_explicitly() -> None:
    result = EligibilityPolicy().evaluate(
        make_master(),
        make_quote(price=None),
        as_of=AS_OF,
        liquidity_amount=300_000_000,
        is_suspended=True,
    )

    assert ExclusionReason.SUSPENDED in result.reasons


@pytest.mark.parametrize(
    ("amount", "reason"),
    [
        (None, ExclusionReason.MISSING_LIQUIDITY),
        (49_999_999, ExclusionReason.LOW_LIQUIDITY),
    ],
)
def test_missing_or_low_liquidity_is_excluded(
    amount: float | None,
    reason: ExclusionReason,
) -> None:
    result = EligibilityPolicy().evaluate(
        make_master(),
        make_quote(),
        as_of=AS_OF,
        liquidity_amount=amount,
    )

    assert result.eligible is False
    assert reason in result.reasons
