from datetime import datetime, timedelta, timezone

from novae_api.models.backtest import BacktestStrategy
from novae_api.models.market import KlineBar
from novae_api.models.radar import EntryPlan, EntryState
from novae_api.services.strategy_backtest import (
    StrategyBacktestService,
    is_backtest_signal_candidate,
)


START = datetime(2025, 1, 2, 15, tzinfo=timezone(timedelta(hours=8)))


def make_bars(count: int = 90) -> list[KlineBar]:
    bars: list[KlineBar] = []
    close = 10.0
    for index in range(count):
        close *= 1 + ([0.012, -0.006, 0.009, -0.003, 0.015][index % 5])
        bars.append(
            KlineBar(
                timestamp=START + timedelta(days=index),
                open=close * 0.995,
                high=close * 1.02,
                low=close * 0.98,
                close=close,
                volume=1_000_000 + index * 5_000,
                amount=None,
            )
        )
    return bars


def metric(result, days: int):
    return next(item for item in result.horizons if item.days == days)


def test_backtest_uses_a_complete_near_entry_plan_as_the_historical_proxy() -> None:
    complete = EntryPlan(
        state=EntryState.NEAR_ENTRY,
        entry_low=10,
        entry_high=10.5,
        stop_loss=9,
        target_low=12,
        target_high=12.5,
        risk_reward_ratio=2,
        trigger="历史候选",
        rationale="静态条件完整。",
    )

    assert is_backtest_signal_candidate(complete) is True
    assert is_backtest_signal_candidate(
        complete.model_copy(update={"missing_conditions": ["突破量能"]})
    ) is False
    assert is_backtest_signal_candidate(
        complete.model_copy(update={"state": EntryState.WAIT_CONFIRMATION})
    ) is False


def test_backtest_uses_only_history_available_at_each_signal() -> None:
    bars = make_bars()
    observed_prefixes: list[tuple[int, datetime]] = []

    def shadow_signal(_symbol: str, history: list[KlineBar]) -> bool:
        observed_prefixes.append((len(history), history[-1].timestamp))
        return len(history) in {65, 72, 80}

    service = StrategyBacktestService(shadow_signal=shadow_signal)
    result = service.backtest(
        BacktestStrategy.ATR_RSI_V1_SHADOW,
        symbol="600001.SH",
        bars=bars,
    )

    assert result.signal_count == 3
    assert observed_prefixes[0] == (60, bars[59].timestamp)
    assert observed_prefixes[-1] == (85, bars[84].timestamp)
    assert all(timestamp == bars[length - 1].timestamp for length, timestamp in observed_prefixes)
    assert all(length <= len(bars) - 5 for length, _ in observed_prefixes)


def test_backtest_reports_1_3_5_day_results_adverse_move_and_drawdown() -> None:
    bars = make_bars(40)
    service = StrategyBacktestService(
        legacy_signal_detector=lambda _bars: [10, 18, 26, 32],
    )

    result = service.backtest(
        BacktestStrategy.LEGACY,
        symbol="600001.SH",
        bars=bars,
    )

    assert result.signal_count == 4
    assert [item.days for item in result.horizons] == [1, 3, 5]
    assert metric(result, 1).sample_count == 4
    assert metric(result, 3).win_rate_pct is not None
    assert metric(result, 5).average_return_pct is not None
    assert result.max_adverse_excursion_pct <= 0
    assert result.max_drawdown_pct >= 0
    assert result.start_at == bars[10].timestamp
    assert result.end_at == bars[37].timestamp


def test_comparison_keeps_shadow_in_observation_until_upgrade_gates_pass() -> None:
    bars = make_bars(120)
    legacy_indices = list(range(60, 101, 5))
    shadow_indices = {61, 66, 71, 76, 81, 86, 91, 96, 101}
    service = StrategyBacktestService(
        legacy_signal_detector=lambda _bars: legacy_indices,
        shadow_signal=lambda _symbol, history: len(history) - 1 in shadow_indices,
        minimum_upgrade_signals=30,
    )

    comparison = service.compare(symbol="600001.SH", bars=bars)

    assert comparison.legacy.strategy is BacktestStrategy.LEGACY
    assert comparison.shadow.strategy is BacktestStrategy.ATR_RSI_V1_SHADOW
    assert comparison.upgrade.eligible is False
    assert any("信号数" in reason for reason in comparison.upgrade.reasons)
    assert comparison.recommended_strategy is BacktestStrategy.LEGACY
