from __future__ import annotations

from collections.abc import Callable
from statistics import median

from novae_api.models.backtest import (
    BacktestComparison,
    BacktestHorizonMetric,
    BacktestStrategy,
    StrategyBacktestResult,
    UpgradeDecision,
)
from novae_api.models.common import RiskGate
from novae_api.models.market import KlineBar, Quote
from novae_api.models.radar import EntryPlan, EntryState
from novae_api.scoring.confidence import detect_signal_indices
from novae_api.scoring.risk_gate import RiskAssessment
from novae_api.scoring.technical_strategy import build_atr_trade_plan
from novae_api.services.technical_indicators import TechnicalIndicatorService


LegacySignalDetector = Callable[[list[KlineBar]], list[int]]
ShadowSignal = Callable[[str, list[KlineBar]], bool]


def is_backtest_signal_candidate(plan: EntryPlan) -> bool:
    """Treat a fully formed static plan as the historical entry proxy."""
    return (
        plan.state is EntryState.NEAR_ENTRY
        and not plan.missing_conditions
    )


class StrategyBacktestService:
    """Evaluate strategy signals without allowing future bars into signal creation."""

    def __init__(
        self,
        *,
        indicators: TechnicalIndicatorService | None = None,
        legacy_signal_detector: LegacySignalDetector | None = None,
        shadow_signal: ShadowSignal | None = None,
        minimum_upgrade_signals: int = 30,
    ) -> None:
        self._indicators = indicators or TechnicalIndicatorService()
        self._legacy_signal_detector = legacy_signal_detector or detect_signal_indices
        self._shadow_signal = shadow_signal or self._default_shadow_signal
        self._minimum_upgrade_signals = minimum_upgrade_signals

    def backtest(
        self,
        strategy: BacktestStrategy,
        *,
        symbol: str,
        bars: list[KlineBar],
    ) -> StrategyBacktestResult:
        ordered = sorted(bars, key=lambda bar: bar.timestamp)
        indices = (
            self._legacy_signal_detector(ordered)
            if strategy is BacktestStrategy.LEGACY
            else self._shadow_signal_indices(symbol, ordered)
        )
        valid = sorted(
            {
                index
                for index in indices
                if 0 <= index < len(ordered) - 5
            }
        )
        return self._summarize(strategy, symbol, ordered, valid)

    def compare(self, *, symbol: str, bars: list[KlineBar]) -> BacktestComparison:
        legacy = self.backtest(BacktestStrategy.LEGACY, symbol=symbol, bars=bars)
        shadow = self.backtest(
            BacktestStrategy.ATR_RSI_V1_SHADOW,
            symbol=symbol,
            bars=bars,
        )
        decision = self._upgrade_decision(legacy, shadow)
        return BacktestComparison(
            legacy=legacy,
            shadow=shadow,
            upgrade=decision,
            recommended_strategy=(
                BacktestStrategy.ATR_RSI_V1_SHADOW
                if decision.eligible
                else BacktestStrategy.LEGACY
            ),
        )

    def _shadow_signal_indices(
        self,
        symbol: str,
        bars: list[KlineBar],
    ) -> list[int]:
        indices: list[int] = []
        for index in range(59, len(bars) - 5):
            history = bars[: index + 1]
            if self._shadow_signal(symbol, history):
                indices.append(index)
        return indices

    def _default_shadow_signal(
        self,
        symbol: str,
        history: list[KlineBar],
    ) -> bool:
        current = history[-1]
        previous = history[-2]
        prior_volumes = [bar.volume for bar in history[-21:-1]]
        average_volume = sum(prior_volumes) / len(prior_volumes)
        technical = self._indicators.calculate(
            symbol,
            history,
            completed_through=current.timestamp.date(),
        )
        quote = Quote(
            code=symbol.split(".")[0],
            exchange=symbol.split(".")[-1] if "." in symbol else None,
            name=symbol,
            price=current.close,
            pct=(current.close / previous.close - 1) * 100,
            volume=current.volume,
            amount=current.amount,
            turnover=None,
            previous_close=previous.close,
            open=current.open,
            high=current.high,
            low=current.low,
            volume_ratio=(
                current.volume / average_volume if average_volume > 0 else None
            ),
            timestamp=current.timestamp,
        )
        plan = build_atr_trade_plan(
            technical,
            history,
            quote,
            RiskAssessment(gate=RiskGate.PASSED, flags=[], data_complete=True),
        )
        return is_backtest_signal_candidate(plan)

    @staticmethod
    def _returns(
        bars: list[KlineBar],
        indices: list[int],
        days: int,
    ) -> list[float]:
        return [
            (bars[index + days].close / bars[index].close - 1) * 100
            for index in indices
        ]

    @classmethod
    def _summarize(
        cls,
        strategy: BacktestStrategy,
        symbol: str,
        bars: list[KlineBar],
        indices: list[int],
    ) -> StrategyBacktestResult:
        horizons: list[BacktestHorizonMetric] = []
        for days in (1, 3, 5):
            returns = cls._returns(bars, indices, days)
            horizons.append(
                BacktestHorizonMetric(
                    days=days,
                    sample_count=len(returns),
                    win_rate_pct=(
                        round(sum(value > 0 for value in returns) / len(returns) * 100, 2)
                        if returns
                        else None
                    ),
                    average_return_pct=(
                        round(sum(returns) / len(returns), 4) if returns else None
                    ),
                    median_return_pct=(round(median(returns), 4) if returns else None),
                )
            )

        adverse = [
            (min(bar.low for bar in bars[index + 1 : index + 6]) / bars[index].close - 1) * 100
            for index in indices
        ]
        warnings = [] if indices else ["历史区间内没有满足条件的信号"]
        return StrategyBacktestResult(
            strategy=strategy,
            symbol=symbol,
            bar_count=len(bars),
            signal_count=len(indices),
            start_at=bars[indices[0]].timestamp if indices else None,
            end_at=bars[indices[-1] + 5].timestamp if indices else None,
            horizons=horizons,
            max_adverse_excursion_pct=round(min([0.0, *adverse]), 4),
            max_drawdown_pct=round(cls._max_drawdown(bars, indices), 4),
            warnings=warnings,
        )

    @staticmethod
    def _max_drawdown(bars: list[KlineBar], indices: list[int]) -> float:
        equity = 1.0
        peak = 1.0
        maximum = 0.0
        last_exit = -1
        for index in indices:
            if index <= last_exit:
                continue
            equity *= bars[index + 5].close / bars[index].close
            peak = max(peak, equity)
            maximum = max(maximum, (peak - equity) / peak * 100)
            last_exit = index + 5
        return maximum

    def _upgrade_decision(
        self,
        legacy: StrategyBacktestResult,
        shadow: StrategyBacktestResult,
    ) -> UpgradeDecision:
        reasons: list[str] = []
        if shadow.signal_count < self._minimum_upgrade_signals:
            reasons.append(
                f"影子策略信号数 {shadow.signal_count}，低于 {self._minimum_upgrade_signals}"
            )
        if legacy.signal_count < self._minimum_upgrade_signals:
            reasons.append(
                f"旧策略信号数 {legacy.signal_count}，低于 {self._minimum_upgrade_signals}"
            )
        legacy_5d = next(item for item in legacy.horizons if item.days == 5)
        shadow_5d = next(item for item in shadow.horizons if item.days == 5)
        if (
            legacy_5d.win_rate_pct is None
            or shadow_5d.win_rate_pct is None
            or shadow_5d.win_rate_pct < legacy_5d.win_rate_pct + 3
        ):
            reasons.append("影子策略 5 日胜率尚未稳定领先至少 3 个百分点")
        if (
            legacy_5d.average_return_pct is None
            or shadow_5d.average_return_pct is None
            or shadow_5d.average_return_pct <= legacy_5d.average_return_pct
        ):
            reasons.append("影子策略 5 日平均收益尚未领先")
        if shadow.max_drawdown_pct > legacy.max_drawdown_pct + 2:
            reasons.append("影子策略最大回撤比旧策略高超过 2 个百分点")
        return UpgradeDecision(
            eligible=not reasons,
            minimum_signals=self._minimum_upgrade_signals,
            reasons=reasons,
        )
