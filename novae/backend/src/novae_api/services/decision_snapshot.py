from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import RLock

from novae_api.models.common import MarketPhase
from novae_api.models.decision import DecisionSnapshot, DecisionSnapshotBatch
from novae_api.models.radar import EntryState, HistoricalPerformance
from novae_api.providers.astock.symbols import (
    AStockSymbol,
    Exchange,
    InstrumentKind,
    normalize_symbol,
)
from novae_api.providers.base import ProviderError
from novae_api.scoring.confidence import (
    detect_signal_outcomes,
    history_dimension_score,
    summarize_history,
)
from novae_api.scoring.radar import clamp, score_liquidity, score_momentum
from novae_api.scoring.risk_gate import RiskInputs, assess_risk
from novae_api.scoring.technical_strategy import (
    build_atr_trade_plan,
    score_technical_strategy,
)
from novae_api.services.technical_indicators import TechnicalIndicatorService
from novae_api.services.trading_calendar import ChinaTradingCalendar


class DecisionSnapshotUnavailable(RuntimeError):
    pass


class DecisionSnapshotService:
    def __init__(
        self,
        *,
        quotes,
        history,
        sector_provider=None,
        fund_flow=None,
        indicators: TechnicalIndicatorService | None = None,
        calendar: ChinaTradingCalendar | None = None,
        ttl_seconds: int = 30,
        now=None,
    ) -> None:
        self._quotes = quotes
        self._history = history
        self._sector_provider = sector_provider
        self._fund_flow = fund_flow
        self._indicators = indicators or TechnicalIndicatorService()
        self._calendar = calendar or ChinaTradingCalendar()
        self._ttl = timedelta(seconds=ttl_seconds)
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._cache: dict[str, tuple[datetime, DecisionSnapshot]] = {}
        self._lock = RLock()

    def snapshot(self, code: str, *, force_refresh: bool = False) -> DecisionSnapshot:
        symbol = self._normalize(code)
        now = self._now()
        with self._lock:
            cached = self._cache.get(symbol.qualified)
            if (
                not force_refresh
                and cached is not None
                and now - cached[0] <= self._ttl
            ):
                return cached[1]

        result = self._build(symbol, now)
        with self._lock:
            self._cache[symbol.qualified] = (now, result)
        return result

    def batch(self, codes: list[str]) -> DecisionSnapshotBatch:
        snapshots: list[DecisionSnapshot] = []
        errors: dict[str, str] = {}
        seen: set[str] = set()
        for raw_code in codes:
            code = raw_code.strip()
            if not code or code in seen:
                continue
            seen.add(code)
            try:
                snapshots.append(self.snapshot(code))
            except (ValueError, DecisionSnapshotUnavailable) as error:
                errors[raw_code] = str(error)
        return DecisionSnapshotBatch(snapshots=snapshots, errors=errors)

    @staticmethod
    def _normalize(code: str) -> AStockSymbol:
        symbol = normalize_symbol(code)
        if (
            symbol.exchange not in {Exchange.SHANGHAI, Exchange.SHENZHEN}
            or symbol.kind is not InstrumentKind.EQUITY
        ):
            raise ValueError("当前决策快照仅支持沪深 A 股")
        return symbol

    def _build(self, symbol: AStockSymbol, now: datetime) -> DecisionSnapshot:
        warnings: list[str] = []
        timestamps: list[datetime] = []
        try:
            quote_result = self._quotes.fetch_quotes([symbol])
            quote = quote_result.data.get(symbol.qualified)
            if quote is None:
                raise LookupError("missing quote")
            timestamps.append(quote.timestamp or quote_result.as_of)
            warnings.extend(quote_result.warnings)
        except (ProviderError, LookupError, RuntimeError, ValueError) as error:
            raise DecisionSnapshotUnavailable("最新行情暂不可用") from error

        sector = None
        if self._sector_provider is not None:
            try:
                sector = self._sector_provider.fetch_primary_sector(symbol)
                if sector is None:
                    warnings.append("板块归属暂不可用")
            except (ProviderError, RuntimeError, ValueError, KeyError, TypeError):
                warnings.append("板块归属暂不可用")

        fund_flow_score = None
        if self._fund_flow is not None:
            try:
                fund_result = self._fund_flow.fetch([symbol])
                fund_flow_score = fund_result.data.get(symbol.qualified)
                timestamps.append(fund_result.as_of)
                warnings.extend(fund_result.warnings)
                if fund_flow_score is None:
                    warnings.append("资金流评分暂不可用")
            except (ProviderError, RuntimeError, ValueError, KeyError, TypeError):
                warnings.append("资金流评分暂不可用")

        bars = []
        technical = None
        historical = HistoricalPerformance(sample_count=0, note="样本不足")
        try:
            history_result = self._history.fetch_daily(symbol, limit=260)
            bars = history_result.data
            timestamps.append(history_result.as_of)
            warnings.extend(history_result.warnings)
            moment = self._calendar.inspect(now)
            completed_through = (
                moment.previous_trade_date
                if moment.phase in {
                    MarketPhase.PRE_MARKET,
                    MarketPhase.INTRADAY,
                    MarketPhase.LUNCH_BREAK,
                }
                else moment.trade_date
            )
            technical = self._indicators.calculate(
                symbol.qualified,
                bars,
                completed_through=completed_through,
            )
            historical = summarize_history(detect_signal_outcomes(bars))
        except (ProviderError, RuntimeError, ValueError, IndexError, KeyError):
            warnings.append("日 K 技术指标暂不可用")

        at_limit_up = bool(
            (quote.pct is not None and quote.pct >= 8.5)
            or (
                quote.price is not None
                and quote.limit_up is not None
                and quote.price >= quote.limit_up * 0.995
            )
        )
        risk = assess_risk(
            RiskInputs(
                extreme_volatility=bool(
                    quote.pct is not None and abs(quote.pct) >= 15
                ),
                at_limit_up=at_limit_up,
                risk_data_complete=False,
            )
        )
        entry_plan = build_atr_trade_plan(technical, bars, quote, risk)
        if at_limit_up:
            entry_plan = entry_plan.model_copy(
                update={
                    "state": EntryState.DO_NOT_CHASE,
                    "rationale": "价格接近涨停或当日涨幅过高，暂不追价。",
                }
            )

        technical_score = (
            score_technical_strategy(technical, close=quote.price).score
            if technical is not None and quote.price is not None
            else None
        )
        momentum = score_momentum(quote)
        liquidity = score_liquidity(quote.amount, quote.turnover)
        historical_score = history_dimension_score(historical)
        dimension_scores = {
            "trend_structure": technical_score,
            "momentum": momentum,
            "fund_flow": fund_flow_score,
            "liquidity": liquidity,
            "historical_performance": historical_score,
        }
        dimension_statuses = {
            "trend_structure": (
                "已计算" if technical_score is not None else "日 K 技术指标暂不可用"
            ),
            "momentum": "已计算" if momentum is not None else "当日动量暂不可用",
            "fund_flow": (
                "已计算" if fund_flow_score is not None else "资金流评分暂不可用"
            ),
            "liquidity": "已计算" if liquidity is not None else "流动性评分暂不可用",
            "historical_performance": (
                "已计算"
                if historical_score is not None
                else historical.note or "样本不足"
            ),
        }
        weighted_scores = [
            (value, weight)
            for value, weight in (
                (technical_score, 50),
                (momentum, 20),
                (fund_flow_score, 20),
                (liquidity, 10),
            )
            if value is not None
        ]
        available_weight = sum(weight for _, weight in weighted_scores)
        score = (
            round(
                clamp(
                    sum(value * weight for value, weight in weighted_scores)
                    / available_weight
                ),
                2,
            )
            if available_weight
            else None
        )
        return DecisionSnapshot(
            code=symbol.code,
            exchange=symbol.exchange.value,
            name=quote.name,
            sector=sector,
            quote=quote,
            score=score,
            dimension_scores=dimension_scores,
            dimension_statuses=dimension_statuses,
            historical=historical,
            confidence=float(available_weight),
            risk_gate=risk.gate,
            risk_flags=risk.flags,
            technical=technical,
            entry_plan=entry_plan,
            generated_at=now,
            data_as_of=max(timestamps) if timestamps else now,
            warnings=list(dict.fromkeys(warnings)),
        )
