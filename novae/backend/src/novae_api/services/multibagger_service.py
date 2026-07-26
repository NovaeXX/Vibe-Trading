from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from typing import Protocol

from novae_api.models.common import CacheState, DataMeta, MarketPhase, RiskGate
from novae_api.models.fundamentals import FundamentalProfile, GrowthStage
from novae_api.models.multibagger import PotentialRanking, PotentialRow
from novae_api.models.universe import StockMaster, UniverseMember, UniverseSnapshot
from novae_api.providers.astock.symbols import AStockSymbol, normalize_symbol
from novae_api.providers.base import ProviderError, ProviderResult
from novae_api.scoring.multibagger import (
    PotentialRiskInputs,
    PotentialSignals,
    assess_potential_risk,
    classify_growth_stage,
    potential_confidence,
    score_competitive_advantage,
    score_financial_safety,
    score_growth_quality,
    score_potential,
    score_valuation_space,
)
from novae_api.scoring.fibonacci import blend_trend_confirmation
from novae_api.scoring.radar import calculate_technical, score_liquidity, score_momentum
from novae_api.services.radar_service import RadarEnrichment, RadarEnrichmentProvider
from novae_api.services.trading_calendar import ChinaTradingCalendar

SCORE_VERSION = "potential-v1.1.0"
METHOD_NOTE = "面向未来 6-24 个月的研究候选排序；缺失维度按 0 分处理，不构成收益承诺。"


class UniverseProvider(Protocol):
    def get_snapshot(self, *, force_refresh: bool = False) -> UniverseSnapshot: ...


class FundamentalsProvider(Protocol):
    def quick(
        self,
        symbol: AStockSymbol,
        quote,
    ) -> ProviderResult[FundamentalProfile]: ...

    def deep(
        self,
        symbol: AStockSymbol,
        quote,
    ) -> ProviderResult[FundamentalProfile]: ...


class HistoryProvider(Protocol):
    def fetch_daily(self, symbol: AStockSymbol, *, limit: int): ...


@dataclass(frozen=True, slots=True)
class _QuickCandidate:
    member: UniverseMember
    enrichment: RadarEnrichment
    profile: FundamentalProfile
    preliminary_score: float


class MultibaggerService:
    def __init__(
        self,
        *,
        universe: UniverseProvider,
        fundamentals: FundamentalsProvider,
        history: HistoryProvider,
        enrichment: RadarEnrichmentProvider,
        candidate_limit: int = 300,
        deep_limit: int = 120,
        top_n: int = 100,
        history_limit: int = 260,
        calendar: ChinaTradingCalendar | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not 1 <= candidate_limit <= 1_000:
            raise ValueError("candidate_limit must be between 1 and 1000")
        if not 1 <= deep_limit <= candidate_limit:
            raise ValueError("deep_limit must be between 1 and candidate_limit")
        if not 1 <= top_n <= 100 or top_n > deep_limit:
            raise ValueError("top_n must be between 1 and min(100, deep_limit)")
        if history_limit < 20:
            raise ValueError("history_limit must be at least 20")
        self._universe = universe
        self._fundamentals = fundamentals
        self._history = history
        self._enrichment = enrichment
        self._candidate_limit = candidate_limit
        self._deep_limit = deep_limit
        self._top_n = top_n
        self._history_limit = history_limit
        self._calendar = calendar or ChinaTradingCalendar()
        self._now = now or (lambda: datetime.now(timezone.utc))

    def generate(
        self,
        *,
        previous_ranks: Mapping[str, int] | None = None,
        force_refresh: bool = False,
    ) -> PotentialRanking:
        now = self._now()
        moment = self._calendar.inspect(now)
        completed_through = (
            moment.trade_date
            if moment.phase in {MarketPhase.AFTER_CLOSE, MarketPhase.HOLIDAY}
            else moment.previous_trade_date
        )
        universe = self._universe.get_snapshot(force_refresh=force_refresh)
        eligible_members = [
            member
            for member in universe.members
            if member.eligible and member.quote is not None and member.quote.price is not None
        ]
        warnings = list(universe.warnings)
        sources = [universe.source]
        as_of_values = [universe.as_of]
        partial_failure = False

        try:
            enrichment_result = self._enrichment.fetch(
                [member.security for member in eligible_members],
                trade_date=moment.trade_date,
            )
            enrichment_rows = enrichment_result.data
            warnings.extend(enrichment_result.warnings)
            sources.append(enrichment_result.source)
            as_of_values.append(enrichment_result.as_of)
        except ProviderError as error:
            enrichment_rows = {}
            warnings.append(f"题材补充数据不可用: {error}")
            partial_failure = True

        light_candidates = sorted(
            eligible_members,
            key=self._light_sort_key,
            reverse=True,
        )[: self._candidate_limit]
        quick_candidates: list[_QuickCandidate] = []
        quick_failures: list[str] = []
        for member in light_candidates:
            quote = member.quote
            assert quote is not None
            symbol = normalize_symbol(member.security.qualified)
            try:
                quick = self._fundamentals.quick(symbol, quote)
            except ProviderError as error:
                quick_failures.append(f"{member.security.code}: {error}")
                continue
            sources.append(quick.source)
            as_of_values.append(quick.as_of)
            warnings.extend(quick.warnings)
            enrichment = enrichment_rows.get(
                member.security.qualified,
                RadarEnrichment(),
            )
            signals = self._signals(quick.data, enrichment, trend=None)
            quick_candidates.append(
                _QuickCandidate(
                    member=member,
                    enrichment=enrichment,
                    profile=quick.data,
                    preliminary_score=score_potential(signals).score,
                )
            )

        quick_candidates.sort(
            key=lambda candidate: (
                candidate.preliminary_score,
                candidate.profile.financial_periods,
                candidate.member.liquidity.amount or 0,
                candidate.member.security.code,
            ),
            reverse=True,
        )
        deep_candidates = quick_candidates[: self._deep_limit]
        rows: list[PotentialRow] = []
        blocked_count = 0
        insufficient_count = 0
        deep_failures: list[str] = []
        history_failures: list[str] = []

        for candidate in deep_candidates:
            member = candidate.member
            quote = member.quote
            assert quote is not None
            symbol = normalize_symbol(member.security.qualified)
            try:
                deep = self._fundamentals.deep(symbol, quote)
            except ProviderError as error:
                deep_failures.append(f"{member.security.code}: {error}")
                continue
            sources.append(deep.source)
            as_of_values.append(deep.as_of)
            warnings.extend(deep.warnings)

            bars = []
            technical = None
            try:
                history = self._history.fetch_daily(symbol, limit=self._history_limit)
                bars = history.data
                sources.append(history.source)
                as_of_values.append(history.as_of)
                warnings.extend(history.warnings)
            except ProviderError as error:
                history_failures.append(f"{member.security.code}: {error}")
            completed_bars = [
                bar for bar in bars if bar.timestamp.date() <= completed_through
            ]
            if len(completed_bars) >= 20:
                technical = calculate_technical(completed_bars)

            signals = self._signals(
                deep.data,
                candidate.enrichment,
                trend=(
                    blend_trend_confirmation(technical)
                    if technical is not None
                    else None
                ),
            )
            core_dimensions = (
                signals.growth_quality,
                signals.financial_safety,
                signals.valuation_space,
                signals.competitive_advantage,
            )
            if sum(value is not None for value in core_dimensions) < 2:
                insufficient_count += 1
                continue

            base_risk = self._market_risk(
                candidate.enrichment,
                member.security,
                quote,
            )
            risk = assess_potential_risk(
                PotentialRiskInputs(
                    base=base_risk,
                    debt_ratio=deep.data.debt_ratio,
                    operating_cash_flow=deep.data.operating_cash_flow,
                    net_profit=deep.data.net_profit,
                    revenue_yoy=deep.data.revenue_yoy,
                )
            )
            if risk.gate is RiskGate.BLOCKED:
                blocked_count += 1
                continue

            score = score_potential(signals)
            stage = classify_growth_stage(deep.data)
            rows.append(
                PotentialRow(
                    rank=1,
                    code=member.security.code,
                    exchange=member.security.exchange,
                    name=member.security.name,
                    score=score.score,
                    confidence=potential_confidence(
                        signals,
                        financial_periods=deep.data.financial_periods,
                    ),
                    growth_stage=stage,
                    risk_gate=risk.gate,
                    risk_flags=risk.flags,
                    dimension_scores=signals.as_dict(),
                    contributions=score.contributions,
                    missing_dimensions=score.missing_dimensions,
                    quote=quote,
                    fundamentals=deep.data,
                    technical=technical,
                    sector=candidate.enrichment.sector,
                    catalyst_labels=list(candidate.enrichment.catalyst_labels),
                    research_summary=self._research_summary(deep.data, stage, risk.flags),
                )
            )

        if quick_failures:
            self._append_failure_warnings(warnings, "快速财务数据失败", quick_failures)
        if deep_failures:
            self._append_failure_warnings(warnings, "多期财报失败", deep_failures)
        if history_failures:
            self._append_failure_warnings(warnings, "日 K 数据失败", history_failures)
        if insufficient_count:
            warnings.append(f"{insufficient_count} 只股票核心财务维度不足，未进入最终榜单")
        partial_failure = partial_failure or bool(
            quick_failures or deep_failures or history_failures
        )

        rows.sort(
            key=lambda row: (
                row.score,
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
        return PotentialRanking(
            meta=DataMeta(
                source="+".join(dict.fromkeys(sources)),
                as_of=min(max(as_of_values), moment.as_of),
                trade_date=moment.trade_date,
                market_phase=moment.phase,
                cache_state=CacheState.STALE if partial_failure else CacheState.FRESH,
                warnings=list(dict.fromkeys(warnings)),
            ),
            score_version=SCORE_VERSION,
            method_note=METHOD_NOTE,
            universe_count=universe.total_count,
            eligible_count=universe.eligible_count,
            candidate_count=len(light_candidates),
            deep_candidate_count=len(deep_candidates),
            blocked_count=blocked_count,
            rows=ranked_rows,
        )

    @staticmethod
    def _light_sort_key(member: UniverseMember) -> tuple[float, float, float, str]:
        quote = member.quote
        assert quote is not None
        liquidity = score_liquidity(member.liquidity.amount, quote.turnover) or 0
        valuation = score_valuation_space(
            FundamentalProfile(
                pe_ttm=quote.pe_ttm,
                pb=quote.pb,
                market_cap=quote.market_cap,
            )
        ) or 0
        momentum = score_momentum(quote) or 0
        composite = liquidity * 0.4 + valuation * 0.35 + momentum * 0.25
        return composite, member.liquidity.amount or 0, quote.market_cap or 0, member.security.code

    @staticmethod
    def _signals(
        profile: FundamentalProfile,
        enrichment: RadarEnrichment,
        *,
        trend: float | None,
    ) -> PotentialSignals:
        return PotentialSignals(
            industry_space=enrichment.sector_strength,
            growth_quality=score_growth_quality(profile),
            financial_safety=score_financial_safety(profile),
            valuation_space=score_valuation_space(profile),
            competitive_advantage=score_competitive_advantage(profile),
            catalyst=enrichment.catalyst,
            trend_confirmation=trend,
        )

    @staticmethod
    def _market_risk(enrichment: RadarEnrichment, security: StockMaster, quote):
        at_limit_up = bool(
            quote.limit_up is not None
            and quote.price is not None
            and quote.price >= quote.limit_up * 0.995
        )
        extreme_volatility = bool(
            (quote.amplitude is not None and quote.amplitude >= 15)
            or (quote.pct is not None and abs(quote.pct) >= 12)
        )
        normalized_name = "".join(security.name.upper().split())
        return replace(
            enrichment.risk,
            st_or_delisting=(
                "退" in normalized_name
                or normalized_name.startswith(("ST", "*ST", "S*ST", "SST", "PT"))
            ),
            suspended=quote.price is None,
            extreme_volatility=(
                enrichment.risk.extreme_volatility or extreme_volatility
            ),
            at_limit_up=enrichment.risk.at_limit_up or at_limit_up,
        )

    @staticmethod
    def _research_summary(
        profile: FundamentalProfile,
        stage: GrowthStage,
        risk_flags: list[str],
    ) -> str:
        stage_labels = {
            GrowthStage.ACCELERATING: "成长加速",
            GrowthStage.EXPANDING: "稳步扩张",
            GrowthStage.MATURE: "成熟经营",
            GrowthStage.REPAIR: "经营修复",
            GrowthStage.INSUFFICIENT_DATA: "数据待验证",
        }
        metrics: list[str] = []
        if profile.revenue_yoy is not None:
            metrics.append(f"营收同比 {profile.revenue_yoy:.1f}%")
        if profile.net_profit_yoy is not None:
            metrics.append(f"归母净利润同比 {profile.net_profit_yoy:.1f}%")
        if profile.roe is not None:
            metrics.append(f"年化 ROE {profile.roe:.1f}%")
        detail = "、".join(metrics) if metrics else "关键增长数据尚不完整"
        risk_note = f"；需关注{'、'.join(risk_flags[:2])}" if risk_flags else ""
        return f"{stage_labels[stage]}：{detail}{risk_note}。"

    @staticmethod
    def _append_failure_warnings(
        warnings: list[str],
        label: str,
        failures: Sequence[str],
    ) -> None:
        warnings.extend(f"{label}: {failure}" for failure in failures[:10])
        if len(failures) > 10:
            warnings.append(f"{label}: 另有 {len(failures) - 10} 只股票失败")
