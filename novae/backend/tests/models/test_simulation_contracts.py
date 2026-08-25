from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from novae_api.models.quant_strategy import StrategyAccountKind
from novae_api.models.simulation import (
    FillSide,
    SimulationFill,
    default_simulation_config,
)


NOW = datetime(2026, 8, 26, 1, 30, tzinfo=timezone.utc)


def fill(**updates) -> SimulationFill:
    values = {
        "id": "fill-1",
        "intent_id": "intent-1",
        "lot_id": "lot-1",
        "account": StrategyAccountKind.RSI,
        "full_code": "600000.SH",
        "side": FillSide.BUY,
        "quantity": 100,
        "price": Decimal("10.123456"),
        "fee": Decimal("5.00"),
        "trade_date": date(2026, 8, 26),
        "source_timestamp": NOW,
        "provenance": {"source": "tonghuasun_plugin"},
        "signal_atr": Decimal("0.500000"),
        "stop_price": Decimal("9.000000"),
        "target_price": Decimal("12.000000"),
    }
    values.update(updates)
    return SimulationFill(**values)


def test_default_config_seeds_exactly_three_isolated_accounts() -> None:
    config = default_simulation_config()

    assert {item.account for item in config.accounts} == set(StrategyAccountKind)
    assert all(item.initial_cash == Decimal("100000.00") for item in config.accounts)


def test_entry_lot_starts_at_holding_session_one() -> None:
    from novae_api.models.simulation import SimulationLot

    lot = SimulationLot(
        id="lot-1",
        candidate_id="candidate-1",
        account=StrategyAccountKind.RSI,
        strategy_version="a-stock-enhanced-v1.0.0",
        full_code="600000.SH",
        entry_fill_id="fill-1",
        quantity=100,
        sellable_quantity=0,
        entry_trade_date=date(2026, 8, 26),
        entry_price=Decimal("10"),
        signal_atr=Decimal("0.5"),
        stop_price=Decimal("9.25"),
        target_price=Decimal("11.5"),
    )

    assert lot.holding_sessions == 1


def test_buy_fill_requires_hundred_share_lot_but_sell_allows_odd_lot() -> None:
    with pytest.raises(ValidationError, match="100-share"):
        fill(quantity=101)

    sell = fill(
        side=FillSide.SELL,
        quantity=37,
        signal_atr=None,
        stop_price=None,
        target_price=None,
    )

    assert sell.quantity == 37


def test_money_and_price_precision_are_exact() -> None:
    with pytest.raises(ValidationError):
        fill(fee=Decimal("5.001"))
    with pytest.raises(ValidationError):
        fill(price=Decimal("10.1234567"))


def test_fill_requires_auditable_same_day_source_evidence() -> None:
    with pytest.raises(ValidationError):
        fill(provenance={})
    with pytest.raises(ValidationError, match="trade date"):
        fill(trade_date=date(2026, 8, 27))
