import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from statistics import median
from typing import Protocol

from novae_api.models.common import CacheState, DataMeta, MarketPhase, RiskGate
from novae_api.models.radar import (
    DimensionQuality,
    OpportunityScoreSnapshot,
    RadarDataQuality,
    RadarRanking,
    RadarRow,
)
from novae_api.models.universe import StockMaster, UniverseMember, UniverseSnapshot
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.astock.ths import ThsProvider
from novae_api.providers.base import ProviderError, ProviderResult
from novae_api.scoring.confidence import (
    confidence_score,
    detect_signal_outcomes,
    history_dimension_score,
    summarize_history,
)
from novae_api.scoring.radar import (
    RadarDimension,
    RadarSignals,
    build_entry_plan,
    calculate_technical,
    score_liquidity,
    score_momentum,
    score_radar,
)
from novae_api.scoring.risk_gate import RiskInputs, assess_risk
from novae_api.scoring.market_heat import MarketHeatInputs, score_market_heat
from novae_api.scoring.technical_strategy import score_technical_strategy
from novae_api.services.radar_enrichment import (
    RadarEnrichment,
    merge_risk_enrichment,
)
from novae_api.services.trading_calendar import ChinaTradingCalendar
from novae_api.services.technical_indicators import TechnicalIndicatorService

SCORE_VERSION = "radar-v2.1.0"
SHADOW_STRATEGY_VERSION = "atr-rsi-fibonacci-entry-v2.1.0"


class UniverseProvider(Protocol):
    def get_snapshot(self, *, force_refresh: bool = False) -> UniverseSnapshot: ...


class HistoryProvider(Protocol):
    def fetch_daily(self, symbol, *, limit: int): ...


class RadarEnrichmentProvider(Protocol):
    def fetch(
        self,
        securities: Sequence[StockMaster],
        *,
        trade_date: date,
    ) -> ProviderResult[dict[str, RadarEnrichment]]: ...


class ThsRadarEnrichmentProvider:
    def __init__(self, provider: ThsProvider) -> None:
        self._provider = provider

    def fetch(
        self,
        securities: Sequence[StockMaster],
        *,
        trade_date: date,
    ) -> ProviderResult[dict[str, RadarEnrichment]]:
        result = self._provider.fetch_hot_reasons(trade_date)
        requested = {security.qualified for security in securities}
        rows: dict[str, RadarEnrichment] = {
            key: RadarEnrichment(
                catalyst=0.0,
                risk=RiskInputs(risk_data_complete=False),
            )
            for key in requested
        }
        for hot in result.data:
            key = f"{hot.code}.{hot.exchange}"
            if key not in requested:
                continue
            labels = tuple(
                dict.fromkeys(
                    part.strip()
                    for part in re.split(r"[+、,/|]", hot.reason or "")
                    if part.strip()
                )
            )
            catalyst = None
            if labels:
                catalyst = min(85.0, 65.0 + max(0, len(labels) - 1) * 5.0)
            rows[key] = RadarEnrichment(
                sector=labels[0] if labels else None,
                catalyst=catalyst,
                catalyst_labels=labels[:4],
                risk=RiskInputs(risk_data_complete=False),
            )
        return ProviderResult(
            source=result.source,
            as_of=result.as_of,
            data=rows,
            warnings=result.warnings,
        )


@dataclass(frozen=True, slots=True)
class _LightCandidate:
    member: UniverseMember
    enrichment: RadarEnrichment
    momentum: float | None
    liquidity: float | None
    light_score: float


class RadarService:
    def __init__(
        self,
        *,
        universe: UniverseProvider,
        history: HistoryProvider,
        enrichment: RadarEnrichmentProvider,
        risk_enrichment: RadarEnrichmentProvider | None = None,
        candidate_limit: int = 300,
        top_n: int = 100,
        history_limit: int = 260,
        minimum_history_bars: int = 40,
        calendar: ChinaTradingCalendar | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not 1 <= candidate_limit <= 1_000:
            raise ValueError("candidate_limit must be between 1 and 1000")
        if not 1 <= top_n <= 100:
            raise ValueError("top_n must be between 1 and 100")
        if top_n > candidate_limit:
            raise ValueError("top_n cannot exceed candidate_limit")
        if history_limit < minimum_history_bars or minimum_history_bars < 20:
            raise ValueError("history limits are inconsistent")
        self._universe = universe
        self._history = history
        self._enrichment = enrichment
        self._risk_enrichment = risk_enrichment
        self._candidate_limit = candidate_limit
        self._top_n = top_n
        self._history_limit = history_limit
        self._minimum_history_bars = minimum_history_bars
        self._calendar = calendar or ChinaTradingCalendar()
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._technical_indicators = TechnicalIndicatorService()

    def generate(
        self,
        *,
        previous_ranks: Mapping[str, int] | None = None,
        force_refresh: bool = False,
    ) -> RadarRanking:
        now = self._now()
        moment = self._calendar.inspect(now)
        universe = self._universe.get_snapshot(force_refresh=force_refresh)
        eligible_members = [
            member
            for member in universe.members
            if member.eligible and member.quote is not None and member.quote.price is not None
        ]
        market_heat = self._market_heat(universe)
        completed_through = (
            moment.trade_date
            if moment.phase in {MarketPhase.AFTER_CLOSE, MarketPhase.HOLIDAY}
            else moment.previous_trade_date
        )

        warnings = list(universe.warnings)
        sources = [universe.source]
        enrichment_failed = False
        try:
            enrichment_result = self._enrichment.fetch(
                [member.security for member in eligible_members],
                trade_date=moment.trade_date,
            )
            enrichment_rows = enrichment_result.data
            warnings.extend(enrichment_result.warnings)
            sources.append(enrichment_result.source)
            as_of_values = [universe.as_of, enrichment_result.as_of]
        except ProviderError as error:
            enrichment_rows = {}
            warnings.append(f"题材补充数据不可用: {error}")
            as_of_values = [universe.as_of]
            enrichment_failed = True

        light_candidates = self._light_candidates(eligible_members, enrichment_rows)
        candidates = light_candidates[: self._candidate_limit]
        risk_rows: Mapping[str, RadarEnrichment] = {}
        risk_enrichment_failed = False
        if self._risk_enrichment is not None and candidates:
            try:
                risk_result = self._risk_enrichment.fetch(
                    [candidate.member.security for candidate in candidates],
                    trade_date=moment.trade_date,
                )
                risk_rows = risk_result.data
                warnings.extend(risk_result.warnings)
                sources.append(risk_result.source)
                as_of_values.append(risk_result.as_of)
            except ProviderError as error:
                warnings.append(f"风险补充数据不可用: {error}")
                risk_enrichment_failed = True
        rows: list[RadarRow] = []
        blocked_count = 0
        recent_or_short_history_count = 0
        history_failures: list[str] = []
        excluded_core_dimensions: dict[str, int] = {}

        for candidate in candidates:
            security = candidate.member.security
            quote = candidate.member.quote
            assert quote is not None
            bars = []
            technical = None
            try:
                history_result = self._history.fetch_daily(
                    normalize_symbol(security.qualified),
                    limit=self._history_limit,
                )
                bars = history_result.data
                sources.append(history_result.source)
                warnings.extend(history_result.warnings)
                as_of_values.append(history_result.as_of)
            except ProviderError as error:
                history_failures.append(f"{security.code}: {error}")

            if (
                bars
                and len(bars) < self._minimum_history_bars
                and security.list_date is None
            ):
                recent_or_short_history_count += 1
                continue
            completed_bars = [
                bar
                for bar in bars
                if bar.timestamp.date() <= completed_through
            ]
            if len(completed_bars) >= 60:
                technical = self._technical_indicators.calculate(
                    security.qualified,
                    completed_bars,
                    completed_through=completed_through,
                )
            elif len(completed_bars) >= 20:
                technical = calculate_technical(completed_bars)

            historical = summarize_history(detect_signal_outcomes(bars))
            enrichment = merge_risk_enrichment(
                candidate.enrichment,
                risk_rows.get(security.qualified),
            )
            at_limit_up = bool(
                quote.limit_up is not None
                and quote.price is not None
                and quote.price >= quote.limit_up * 0.995
            )
            extreme_volatility = bool(
                (quote.amplitude is not None and quote.amplitude >= 15)
                or (quote.pct is not None and abs(quote.pct) >= 12)
            )
            risk_inputs = replace(
                enrichment.risk,
                st_or_delisting=self._risk_name(security.name),
                suspended=quote.price is None,
                extreme_volatility=(
                    enrichment.risk.extreme_volatility or extreme_volatility
                ),
                at_limit_up=enrichment.risk.at_limit_up or at_limit_up,
            )
            risk = assess_risk(risk_inputs)
            if risk.gate is RiskGate.BLOCKED:
                blocked_count += 1
            signals = RadarSignals(
                momentum=candidate.momentum,
                sector_strength=enrichment.sector_strength,
                fund_flow=enrichment.fund_flow,
                trend_structure=technical.trend_score if technical else None,
                historical_performance=history_dimension_score(historical),
                catalyst=enrichment.catalyst,
                liquidity=candidate.liquidity,
            )
            values = signals.as_dict()
            missing_core_dimensions = [
                dimension
                for dimension in (
                    RadarDimension.MOMENTUM,
                    RadarDimension.TREND_STRUCTURE,
                    RadarDimension.LIQUIDITY,
                )
                if values[dimension.value] is None
            ]
            if missing_core_dimensions:
                for dimension in missing_core_dimensions:
                    key = dimension.value
                    excluded_core_dimensions[key] = (
                        excluded_core_dimensions.get(key, 0) + 1
                    )
                continue
            score = score_radar(signals)
            opportunity = None
            if (
                technical is not None
                and technical.trend_state is not None
                and quote.price is not None
            ):
                technical_score = score_technical_strategy(
                    technical,
                    close=completed_bars[-1].close,
                )
                shadow_values = signals.as_dict()
                shadow_values[RadarDimension.TREND_STRUCTURE.value] = (
                    technical_score.score
                )
                shadow_score = score_radar(RadarSignals(**shadow_values))
                opportunity = OpportunityScoreSnapshot(
                    base_value_score=shadow_score.score,
                    intraday_opportunity_score=None,
                    intraday_adjustment=0,
                    current_opportunity_score=shadow_score.score,
                )
            confidence = confidence_score(
                signals,
                sample_count=historical.sample_count,
            )
            entry_plan = build_entry_plan(technical, completed_bars, quote, risk)
            if risk.gate is RiskGate.BLOCKED:
                continue

            rows.append(
                RadarRow(
                    rank=1,
                    code=security.code,
                    exchange=security.exchange,
                    name=security.name,
                    score=score.score,
                    opportunity=opportunity,
                    confidence=confidence,
                    risk_gate=risk.gate,
                    risk_flags=risk.flags,
                    risk_data_complete=risk.data_complete,
                    dimension_scores=signals.as_dict(),
                    contributions=score.contributions,
                    missing_dimensions=score.missing_dimensions,
                    quote=quote,
                    sector=enrichment.sector,
                    catalyst_labels=list(enrichment.catalyst_labels),
                    historical=historical,
                    technical=technical,
                    entry_plan=entry_plan,
                    dragon_tiger=enrichment.dragon_tiger,
                    unlock=enrichment.unlock,
                    announcements=list(enrichment.announcements),
                )
            )

        if history_failures:
            warnings.extend(history_failures[:10])
            if len(history_failures) > 10:
                warnings.append(f"另有 {len(history_failures) - 10} 只股票日K获取失败")
        if recent_or_short_history_count:
            warnings.append(
                f"{recent_or_short_history_count} 只股票历史不足，未进入最终榜单"
            )

        rows.sort(
            key=lambda row: (
                (
                    row.opportunity.current_opportunity_score
                    if row.opportunity is not None
                    else row.score
                ),
                row.confidence,
                row.quote.amount or 0,
                row.code,
            ),
            reverse=True,
        )
        previous = previous_ranks or {}
        ranked_rows = [
            row.model_copy(
                update={
                    "rank": rank,
                    "rank_change": (
                        previous[row.code] - rank if row.code in previous else None
                    ),
                }
            )
            for rank, row in enumerate(rows[: self._top_n], start=1)
        ]
        warnings = list(dict.fromkeys(warnings))
        cache_state = (
            CacheState.STALE
            if history_failures or enrichment_failed or risk_enrichment_failed
            else CacheState.FRESH
        )
        as_of = min(max(as_of_values), moment.as_of)
        return RadarRanking(
            meta=DataMeta(
                source="+".join(dict.fromkeys(sources)),
                as_of=as_of,
                trade_date=moment.trade_date,
                market_phase=moment.phase,
                cache_state=cache_state,
                warnings=warnings,
            ),
            score_version=SCORE_VERSION,
            shadow_strategy_version=SHADOW_STRATEGY_VERSION,
            universe_count=universe.total_count,
            eligible_count=universe.eligible_count,
            candidate_count=len(candidates),
            blocked_count=blocked_count,
            market_heat=market_heat,
            data_quality=self._data_quality(
                ranked_rows,
                source="+".join(dict.fromkeys(sources)),
                as_of=as_of,
                stale=cache_state is CacheState.STALE,
                excluded_core_dimensions=excluded_core_dimensions,
            ),
            rows=ranked_rows,
        )

    @staticmethod
    def _market_heat(universe: UniverseSnapshot):
        quotes = [
            member.quote
            for member in universe.members
            if member.eligible and member.quote is not None
        ]
        quoted = [quote for quote in quotes if quote.pct is not None]
        denominator = max(universe.eligible_count, len(quotes), 1)
        limit_up_count = sum(
            bool(
                (quote.price is not None and quote.limit_up is not None
                 and quote.price >= quote.limit_up * 0.995)
                or (quote.pct is not None and quote.pct >= 8.5)
            )
            for quote in quoted
        )
        limit_down_count = sum(
            bool(
                (quote.price is not None and quote.limit_down is not None
                 and quote.price <= quote.limit_down * 1.005)
                or (quote.pct is not None and quote.pct <= -8.5)
            )
            for quote in quoted
        )
        turnover_values = [
            quote.amount for quote in quotes if quote.amount is not None
        ]
        result = score_market_heat(
            MarketHeatInputs(
                up_count=sum((quote.pct or 0) > 0 for quote in quoted),
                down_count=sum((quote.pct or 0) < 0 for quote in quoted),
                median_pct=(
                    median(quote.pct for quote in quoted if quote.pct is not None)
                    if quoted
                    else None
                ),
                limit_up_count=limit_up_count,
                limit_down_count=limit_down_count,
                broken_limit_count=None,
                turnover_amount=(sum(turnover_values) if turnover_values else None),
                average_turnover_20d=None,
                quote_coverage_pct=len(quoted) / denominator * 100,
            )
        )
        return result.to_snapshot()

    @staticmethod
    def _data_quality(
        rows: Sequence[RadarRow],
        *,
        source: str,
        as_of: datetime,
        stale: bool,
        excluded_core_dimensions: Mapping[str, int] | None = None,
    ) -> RadarDataQuality:
        total = len(rows)
        dimensions: dict[str, DimensionQuality] = {}
        complete: list[str] = []
        missing: list[str] = []
        excluded = excluded_core_dimensions or {}
        for dimension in RadarDimension:
            key = dimension.value
            available = sum(
                row.dimension_scores.get(key) is not None for row in rows
            )
            coverage = round(available / total * 100, 1) if total else 0.0
            reason = None
            if available < total:
                reason = f"{total - available} 只股票缺少该维度"
                if dimension is RadarDimension.HISTORICAL_PERFORMANCE:
                    reason = (
                        f"{total - available} 只股票历史信号样本不足 30 次，"
                        "暂不计算胜率；并非 K 线缺失"
                    )
            if excluded.get(key):
                reason = f"{excluded[key]} 只候选股缺少核心维度，未进入最终榜单"
            dimensions[key] = DimensionQuality(
                available_count=available,
                total_count=total,
                coverage_pct=coverage,
                source=source,
                as_of=as_of,
                degraded=available < total or bool(excluded.get(key)),
                reason=reason,
            )
            if available == total and total and not excluded.get(key):
                complete.append(key)
            else:
                missing.append(key)
        return RadarDataQuality(
            dimensions=dimensions,
            complete_dimensions=complete,
            missing_dimensions=missing,
            stale_dimensions=list(dimensions) if stale else [],
        )

    @staticmethod
    def _light_candidates(
        members: Sequence[UniverseMember],
        enrichment_rows: Mapping[str, RadarEnrichment],
    ) -> list[_LightCandidate]:
        rows: list[_LightCandidate] = []
        for member in members:
            quote = member.quote
            if quote is None:
                continue
            enrichment = enrichment_rows.get(member.security.qualified, RadarEnrichment())
            momentum = score_momentum(quote)
            liquidity = score_liquidity(member.liquidity.amount, quote.turnover)
            light = score_radar(
                RadarSignals(
                    momentum=momentum,
                    catalyst=enrichment.catalyst,
                    liquidity=liquidity,
                )
            )
            rows.append(
                _LightCandidate(
                    member=member,
                    enrichment=enrichment,
                    momentum=momentum,
                    liquidity=liquidity,
                    light_score=light.score,
                )
            )
        rows.sort(
            key=lambda row: (
                row.light_score,
                row.member.liquidity.amount or 0,
                row.member.security.code,
            ),
            reverse=True,
        )
        return rows

    @staticmethod
    def _risk_name(name: str) -> bool:
        normalized = "".join(name.upper().split())
        return "退" in normalized or normalized.startswith(
            ("ST", "*ST", "S*ST", "SST", "PT")
        )
