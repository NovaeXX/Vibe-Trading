from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timezone
from statistics import fmean, median

from novae_api.models.auction import (
    AuctionExecutionState,
    AuctionFormalState,
    AuctionPerformance,
)
from novae_api.services.auction_mark_freshness import sanitize_auction_trade_mark
from novae_api.services.trading_calendar import ChinaTradingCalendar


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
    def __init__(
        self,
        store,
        trade_store,
        *,
        clock: Callable[[], datetime] | None = None,
        calendar: ChinaTradingCalendar | None = None,
    ) -> None:
        self._store = store
        self._trade_store = trade_store
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._calendar = calendar or ChinaTradingCalendar()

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
        completed_trades = [
            trade
            for trade in self._trade_store.list_trades(strategy_version)
            if trade.state.value == "closed" and trade.return_pct is not None
        ]
        # The strategy summary stays version-isolated, but the holdings button must
        # include positions opened by an older version and still managed today.
        as_of = self._clock()
        open_trades = [
            sanitize_auction_trade_mark(
                trade,
                as_of=as_of,
                calendar=self._calendar,
            )
            for trade in self._trade_store.list_open()
        ]
        open_returns = [
            float(trade.mark_return_pct)
            for trade in open_trades
            if trade.mark_return_pct is not None
        ]

        covered_days = {trade.entry_timestamp.date() for trade in completed_trades}
        ready = (
            len(completed_trades) >= MINIMUM_SAMPLES
            and len(covered_days) >= MINIMUM_TRADE_DAYS
        )
        trade_returns = [float(trade.return_pct) for trade in completed_trades]

        trade_daily: dict[object, list[float]] = defaultdict(list)
        for trade in completed_trades:
            trade_daily[(trade.exit_timestamp or trade.updated_at).date()].append(
                float(trade.return_pct)
            )
        trade_daily_returns = [
            fmean(trade_daily[day]) for day in sorted(trade_daily)
        ]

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
            win_rate_1d=_rate(returns_1d),
            win_rate_3d=_rate(returns_3d),
            win_rate_5d=_rate(returns_5d),
            baseline_win_rate_1d=_rate(baseline_1d),
            average_return_1d=_mean(returns_1d),
            median_return_1d=(round(median(returns_1d), 4) if returns_1d else None),
            average_return_3d=_mean(returns_3d),
            average_return_5d=_mean(returns_5d),
            average_max_favorable_1d=_mean(favorable_1d),
            average_max_adverse_1d=_mean(adverse_1d),
            daily_equal_weight_win_rate=_rate(daily_returns),
            next_day_limit_up_rate=(
                round(sum(next_limit) / len(next_limit) * 100, 2)
                if next_limit
                else None
            ),
            execution_coverage_pct=(
                round(len(executable) / len(triggered) * 100, 2)
                if triggered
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
                if non_executable_baseline
                else None
            ),
            maximum_drawdown_pct=_maximum_drawdown(daily_returns),
            completed_trade_count=len(completed_trades),
            closed_trades=completed_trades,
            open_trade_count=len(open_trades),
            open_trades=open_trades,
            trade_win_rate=_rate(trade_returns),
            average_trade_return=_mean(trade_returns),
            average_open_return=(
                _mean(open_returns)
                if len(open_returns) == len(open_trades)
                else None
            ),
            trade_maximum_drawdown_pct=_maximum_drawdown(trade_daily_returns),
        )
