from collections import defaultdict
from statistics import fmean, median

from novae_api.models.auction import (
    AuctionExecutionState,
    AuctionFormalState,
    AuctionPerformance,
)


MINIMUM_SAMPLES = 30
MINIMUM_TRADE_DAYS = 10


def _rate(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(value > 0 for value in values) / len(values) * 100, 2)


def _mean(values: list[float]) -> float | None:
    return round(fmean(values), 4) if values else None


def _maximum_drawdown(daily_returns: list[float]) -> float | None:
    if not daily_returns:
        return None
    equity = 1.0
    peak = 1.0
    drawdown = 0.0
    for value in daily_returns:
        equity *= 1 + value / 100
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak * 100)
    return round(drawdown, 4)


class AuctionPerformanceService:
    def __init__(self, store) -> None:
        self._store = store

    def summarize(self, strategy_version: str) -> AuctionPerformance:
        signals = self._store.list_signals(strategy_version=strategy_version)
        triggered = [
            signal
            for signal in signals
            if signal.formal_state is AuctionFormalState.TRIGGERED
        ]
        pairs = [
            (signal, outcome)
            for signal in triggered
            if (outcome := self._store.get_outcome(signal.id)) is not None
        ]
        executable = [pair for pair in pairs if pair[1].executable]
        covered_days = {signal.trade_date for signal, _ in executable}
        ready = (
            len(executable) >= MINIMUM_SAMPLES
            and len(covered_days) >= MINIMUM_TRADE_DAYS
        )

        returns_1d = [
            outcome.return_1d
            for _, outcome in executable
            if outcome.return_1d is not None
        ]
        returns_3d = [
            outcome.return_3d
            for _, outcome in executable
            if outcome.return_3d is not None
        ]
        returns_5d = [
            outcome.return_5d
            for _, outcome in executable
            if outcome.return_5d is not None
        ]
        favorable_1d = [
            outcome.max_favorable_1d
            for _, outcome in executable
            if outcome.max_favorable_1d is not None
        ]
        adverse_1d = [
            outcome.max_adverse_1d
            for _, outcome in executable
            if outcome.max_adverse_1d is not None
        ]
        baseline_1d = [
            outcome.baseline_return_1d
            for _, outcome in pairs
            if outcome.baseline_return_1d is not None
        ]
        daily: dict[object, list[float]] = defaultdict(list)
        for signal, outcome in executable:
            if outcome.return_1d is not None:
                daily[signal.trade_date].append(outcome.return_1d)
        daily_returns = [fmean(daily[day]) for day in sorted(daily)]

        latest_states = []
        for signal in triggered:
            events = self._store.list_execution_events(signal.id)
            if events:
                latest_states.append(events[-1].state)
        non_executable_baseline = [
            outcome.baseline_return_1d
            for _, outcome in pairs
            if not outcome.executable and outcome.baseline_return_1d is not None
        ]
        next_limit = [
            outcome.next_day_limit_up
            for _, outcome in executable
            if outcome.next_day_limit_up is not None
        ]

        return AuctionPerformance(
            strategy_version=strategy_version,
            formal_signal_count=len(signals),
            triggered_signal_count=len(triggered),
            execution_sample_count=len(executable),
            baseline_sample_count=len(baseline_1d),
            covered_trade_days=len(covered_days),
            ready=ready,
            minimum_samples=MINIMUM_SAMPLES,
            minimum_trade_days=MINIMUM_TRADE_DAYS,
            win_rate_1d=_rate(returns_1d) if ready else None,
            win_rate_3d=_rate(returns_3d) if ready else None,
            win_rate_5d=_rate(returns_5d) if ready else None,
            baseline_win_rate_1d=_rate(baseline_1d) if ready else None,
            average_return_1d=_mean(returns_1d) if ready else None,
            median_return_1d=(round(median(returns_1d), 4) if ready and returns_1d else None),
            average_return_3d=_mean(returns_3d) if ready else None,
            average_return_5d=_mean(returns_5d) if ready else None,
            average_max_favorable_1d=_mean(favorable_1d) if ready else None,
            average_max_adverse_1d=_mean(adverse_1d) if ready else None,
            daily_equal_weight_win_rate=_rate(daily_returns) if ready else None,
            next_day_limit_up_rate=(
                round(sum(next_limit) / len(next_limit) * 100, 2)
                if ready and next_limit
                else None
            ),
            execution_coverage_pct=(
                round(len(executable) / len(triggered) * 100, 2)
                if ready and triggered
                else None
            ),
            cancel_count=sum(
                state is AuctionExecutionState.CANCEL for state in latest_states
            ),
            untradeable_count=sum(
                state is AuctionExecutionState.UNTRADEABLE for state in latest_states
            ),
            missed_opportunity_rate=(
                _rate(non_executable_baseline)
                if ready and non_executable_baseline
                else None
            ),
            maximum_drawdown_pct=(
                _maximum_drawdown(daily_returns) if ready else None
            ),
        )
