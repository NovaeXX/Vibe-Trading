from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from novae_api.commands.quant_phase import execute_phase
from novae_api.models.quant_strategy import STRATEGY_VERSION
from novae_api.models.simulation import IntentState
from novae_api.providers.astock.symbols import normalize_symbol
from tests.services.test_quant_runtime import OPEN_DAY, SIGNAL_DAY, make_runtime


class StaticCalendar:
    def __init__(self, trading: bool) -> None:
        self.trading = trading

    def is_trading_day(self, trade_date: date) -> bool:
        return self.trading


def quant_settings(tmp_path, **updates):
    values = {
        "database_path": tmp_path / "scheduled.db",
        "quant_runtime_enabled": True,
        "quant_strategy_version": STRATEGY_VERSION,
        "quant_shadow_mode": True,
    }
    values.update(updates)
    return SimpleNamespace(**values)


def test_scheduled_phase_skips_holiday_without_building_runtime(tmp_path) -> None:
    called = False

    def factory(**kwargs):
        nonlocal called
        called = True

    result = execute_phase(
        "open", OPEN_DAY,
        settings=quant_settings(tmp_path),
        calendar=StaticCalendar(False),
        runtime_factory=factory,
    )

    assert result is None
    assert called is False


def test_scheduled_phase_refuses_disabled_or_non_shadow_runtime(tmp_path) -> None:
    with pytest.raises(RuntimeError, match="not enabled"):
        execute_phase(
            "close", SIGNAL_DAY,
            settings=quant_settings(tmp_path, quant_runtime_enabled=False),
            calendar=StaticCalendar(True),
        )
    with pytest.raises(RuntimeError, match="shadow mode"):
        execute_phase(
            "close", SIGNAL_DAY,
            settings=quant_settings(tmp_path, quant_shadow_mode=False),
            calendar=StaticCalendar(True),
        )


def test_preopen_event_cannot_fill_but_later_open_event_can(tmp_path) -> None:
    runtime = make_runtime(tmp_path)
    runtime.run_close(SIGNAL_DAY)
    preopen = runtime.data.execution_evidence(
        normalize_symbol("600000.SH"),
        at=datetime(2026, 8, 25, 1, 29, 59, tzinfo=timezone.utc),
    )
    first = runtime.consume_realtime(OPEN_DAY, {"600000.SH": preopen})
    open_evidence = runtime.data.execution_evidence(
        normalize_symbol("600000.SH"),
        at=datetime(2026, 8, 25, 1, 30, 1, tzinfo=timezone.utc),
    )

    second = runtime.consume_realtime(OPEN_DAY, {"600000.SH": open_evidence})

    assert first.created_fills == 0
    assert second.created_fills == 1
    assert len(runtime.store.list_fills()) == 1


def test_late_persistent_timer_event_cannot_backfill_an_open_fill(tmp_path) -> None:
    runtime = make_runtime(tmp_path)
    runtime.run_close(SIGNAL_DAY)
    late = runtime.data.execution_evidence(
        normalize_symbol("600000.SH"),
        at=datetime(2026, 8, 25, 6, 0, tzinfo=timezone.utc),
    )

    result = runtime.consume_realtime(OPEN_DAY, {"600000.SH": late})

    assert result.created_fills == 0
    assert runtime.store.list_fills() == []
    intent = runtime.store.list_intents(execute_date=OPEN_DAY)[0]
    assert intent.state is IntentState.BLOCKED
    assert intent.reason == "EXECUTION_WINDOW_EXPIRED"
    runtime.run_day_end(OPEN_DAY)
    assert runtime.store.list_intents(execute_date=OPEN_DAY)[0].state is IntentState.EXPIRED


def test_ten_session_shadow_replay_contains_required_rule_evidence(tmp_path) -> None:
    runtime = make_runtime(tmp_path)
    end = SIGNAL_DAY + timedelta(days=9)

    first = runtime.replay(SIGNAL_DAY, end)
    second = runtime.replay(SIGNAL_DAY, end)

    equities = runtime.store.daily_equity()
    intents = runtime.store.list_intents()
    lots = runtime.store.list_lots()
    covered_sessions = {item["tradeDate"] for item in equities}
    blocked_samples = [
        item for item in intents
        if item.state in {IntentState.BLOCKED, IntentState.EXPIRED}
    ]
    assert len(covered_sessions) >= 10
    assert lots and lots[0].sellable_quantity > 0
    assert blocked_samples
    assert first.result_hash == second.result_hash
    assert len(first.operation_hashes) == 40
