from datetime import date, datetime, timezone
from time import perf_counter

from novae_api.models.market import Quote
from novae_api.models.universe import StockMaster
from novae_api.services.eligibility import EligibilityPolicy


def test_filtering_5000_rows_finishes_under_two_seconds() -> None:
    policy = EligibilityPolicy()
    as_of = date(2026, 7, 10)
    timestamp = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)
    rows = [
        (
            StockMaster(
                code=f"{600000 + index:06d}",
                exchange="SH",
                name=f"样本股票{index}",
                board="main",
                kind="equity",
                list_date=date(2000, 1, 1),
            ),
            Quote(
                code=f"{600000 + index:06d}",
                exchange="SH",
                name=f"样本股票{index}",
                price=10,
                amount=100_000_000,
                timestamp=timestamp,
            ),
        )
        for index in range(5_000)
    ]

    started = perf_counter()
    results = [
        policy.evaluate(master, quote, as_of=as_of, liquidity_amount=100_000_000)
        for master, quote in rows
    ]
    elapsed = perf_counter() - started

    assert all(result.eligible for result in results)
    assert elapsed < 2.0
