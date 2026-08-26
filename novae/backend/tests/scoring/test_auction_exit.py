from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from novae_api.models.auction import AuctionSimulatedTrade, AuctionTradeState
from novae_api.models.common import RiskGate
from novae_api.scoring.auction_exit import (
    AuctionExitAction,
    AuctionExitInput,
    evaluate_auction_exit,
)


SHANGHAI = ZoneInfo("Asia/Shanghai")


def _trade(**changes) -> AuctionSimulatedTrade:
    values = {
        "id": "trade-1",
        "signal_id": "signal-1",
        "strategy_version": "auction-board-v1.4.0",
        "code": "600000",
        "exchange": "SH",
        "name": "浦发银行",
        "state": AuctionTradeState.OPEN,
        "entry_timestamp": datetime(2026, 8, 3, 9, 31, tzinfo=SHANGHAI),
        "entry_price": 10.0,
        "highest_price": 10.4,
        "created_at": datetime(2026, 8, 3, 9, 31, tzinfo=SHANGHAI),
        "updated_at": datetime(2026, 8, 3, 9, 31, tzinfo=SHANGHAI),
    }
    values.update(changes)
    return AuctionSimulatedTrade(**values)


def _exit_input(**changes) -> AuctionExitInput:
    values = {
        "trade": _trade(),
        "moment": datetime(2026, 8, 4, 10, 0, tzinfo=SHANGHAI),
        "holding_trade_days": 1,
        "price": 10.2,
        "open_price": 10.25,
        "day_high": 10.4,
        "limit_up": 11.0,
        "limit_down": 9.0,
        "quote_fresh": True,
        "tradable": True,
        "risk_gate": RiskGate.PASSED,
        "atr_percent": 4.0,
        "provisional_rsi14": 52.0,
        "previous_rsi14": 55.0,
        "provisional_ma5": 10.1,
        "intraday_vwap": 10.15,
        "volume_ratio": 1.1,
    }
    values.update(changes)
    return AuctionExitInput(**values)


@pytest.mark.parametrize(
    ("changes", "action", "reason_code"),
    [
        ({"price": 9.55, "atr_percent": 4.0}, "sell", "hard_stop"),
        ({"price": 11.0, "limit_up": 11.0}, "hold", "sealed_limit_up"),
        ({"price": 9.0, "limit_down": 9.0}, "pending", "limit_down_locked"),
    ],
)
def test_priority_exit_rules(changes, action, reason_code) -> None:
    decision = evaluate_auction_exit(_exit_input(**changes))

    assert decision.action.value == action
    assert decision.reason_code == reason_code


def test_signal_day_never_sells() -> None:
    decision = evaluate_auction_exit(
        _exit_input(
            moment=datetime(2026, 8, 3, 14, 55, tzinfo=SHANGHAI),
            holding_trade_days=0,
            price=9.2,
            risk_gate=RiskGate.BLOCKED,
        )
    )

    assert decision.action is AuctionExitAction.HOLD
    assert decision.reason_code == "signal_day_t1_restricted"


def test_stale_quote_cannot_manufacture_an_exit() -> None:
    decision = evaluate_auction_exit(_exit_input(price=8.0, quote_fresh=False))

    assert decision.action is AuctionExitAction.HOLD
    assert decision.reason_code == "quote_stale"


def test_soft_weakness_must_persist_for_one_minute_before_sell() -> None:
    weak = _exit_input(
        price=9.95,
        provisional_ma5=10.1,
        intraday_vwap=10.05,
        provisional_rsi14=45,
        previous_rsi14=55,
    )

    first = evaluate_auction_exit(weak)
    second = evaluate_auction_exit(
        replace(
            weak,
            moment=datetime(2026, 8, 4, 10, 0, 30, tzinfo=SHANGHAI),
            trade=weak.trade.model_copy(
                update={
                    "state": AuctionTradeState.EXIT_PENDING,
                    "weakness_confirmations": first.next_weakness_confirmations,
                    "updated_at": datetime(2026, 8, 4, 10, 0, tzinfo=SHANGHAI),
                }
            ),
        )
    )
    third = evaluate_auction_exit(
        replace(
            weak,
            moment=datetime(2026, 8, 4, 10, 1, 1, tzinfo=SHANGHAI),
            trade=weak.trade.model_copy(
                update={
                    "state": AuctionTradeState.EXIT_PENDING,
                    "weakness_confirmations": second.next_weakness_confirmations,
                    "updated_at": datetime(2026, 8, 4, 10, 0, tzinfo=SHANGHAI),
                }
            ),
        )
    )

    assert first.action is AuctionExitAction.PENDING
    assert first.next_weakness_confirmations == 1
    assert second.action is AuctionExitAction.PENDING
    assert third.action is AuctionExitAction.SELL
    assert third.reason_code == "trend_weakness"


def test_opening_noise_does_not_repeat_the_production_false_exit() -> None:
    decision = evaluate_auction_exit(
        _exit_input(
            trade=_trade(entry_price=13.77, highest_price=14.03),
            moment=datetime(2026, 8, 4, 9, 30, 30, tzinfo=SHANGHAI),
            price=13.56,
            open_price=13.60,
            day_high=14.03,
            limit_up=15.15,
            limit_down=12.39,
            atr_percent=4.0,
            volume_ratio=2.0,
        )
    )

    assert decision.action is AuctionExitAction.HOLD
    assert decision.reason_code == "opening_protection"


def test_single_weak_indicator_resets_confirmation() -> None:
    decision = evaluate_auction_exit(
        _exit_input(
            trade=_trade(highest_price=10.0, weakness_confirmations=1),
            price=9.95,
            day_high=10.0,
            provisional_ma5=10.1,
            intraday_vwap=10.05,
            provisional_rsi14=54,
            previous_rsi14=55,
        )
    )

    assert decision.action is AuctionExitAction.HOLD
    assert decision.next_weakness_confirmations == 0


def test_t1_1455_holds_a_healthy_unsealed_position() -> None:
    decision = evaluate_auction_exit(
        _exit_input(moment=datetime(2026, 8, 4, 14, 55, tzinfo=SHANGHAI))
    )

    assert decision.action is AuctionExitAction.HOLD
    assert decision.reason_code == "hold"


def test_t3_1455_forces_exit_after_limit_up_holds() -> None:
    decision = evaluate_auction_exit(
        _exit_input(
            moment=datetime(2026, 8, 6, 14, 55, tzinfo=SHANGHAI),
            holding_trade_days=3,
            price=11.0,
            limit_up=11.0,
            provisional_ma5=10.1,
            intraday_vwap=10.05,
            provisional_rsi14=45,
            previous_rsi14=55,
        )
    )

    assert decision.action is AuctionExitAction.SELL
    assert decision.reason_code == "t3_forced_exit"


def test_missing_technical_data_does_not_force_a_t1_exit() -> None:
    decision = evaluate_auction_exit(
        _exit_input(
            moment=datetime(2026, 8, 4, 14, 55, tzinfo=SHANGHAI),
            atr_percent=None,
            provisional_rsi14=None,
            previous_rsi14=None,
            provisional_ma5=None,
            intraday_vwap=None,
            volume_ratio=None,
        )
    )

    assert decision.action is AuctionExitAction.HOLD
    assert decision.reason_code == "hold"


def test_new_high_is_preserved_in_decision() -> None:
    decision = evaluate_auction_exit(_exit_input(price=10.8, day_high=10.9))

    assert decision.next_highest_price == 10.9
