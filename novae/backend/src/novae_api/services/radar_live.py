import logging

from novae_api.models.common import CacheState, MarketPhase
from novae_api.models.market import LiveQuoteBatch
from novae_api.models.radar import (
    DimensionQuality,
    EntryPlan,
    EntryState,
    OpportunityScoreSnapshot,
    RadarRanking,
    RadarRow,
)
from novae_api.scoring.radar_timing import (
    READY_TIMING_SCORE,
    TimingEvaluation,
    combine_opportunity_scores,
    evaluate_intraday_timing,
    score_intraday_opportunity,
)
from novae_api.services.radar_timing_state import RadarTimingStabilizer


logger = logging.getLogger(__name__)
ENTRY_TRIGGER = (
    f"进入参考买入区，盘中时机分达到 {READY_TIMING_SCORE}，"
    "且趋势、风险与收益风险比通过"
)
_IMMEDIATE_STATES = {
    EntryState.BLOCKED,
    EntryState.DO_NOT_CHASE,
}
_LIVE_TIMING_PHASES = {MarketPhase.INTRADAY, MarketPhase.LUNCH_BREAK}


def _plan_fingerprint(
    plan: EntryPlan,
) -> tuple[float | None, ...]:
    return (
        plan.entry_low,
        plan.entry_high,
        plan.stop_loss,
        plan.target_low,
        plan.target_high,
        plan.confirmation_price,
        plan.minimum_volume_ratio,
    )


def _updated_entry_plan(
    plan: EntryPlan,
    state: EntryState,
    rationale: str,
) -> EntryPlan:
    missing_conditions = [] if state is EntryState.READY else plan.missing_conditions
    return plan.model_copy(
        update={
            "state": state,
            "trigger": ENTRY_TRIGGER,
            "rationale": rationale,
            "missing_conditions": missing_conditions,
        }
    )


def _timing_quality(
    batch: LiveQuoteBatch,
    *,
    available_count: int,
    total_count: int,
) -> DimensionQuality:
    degraded = available_count < total_count
    return DimensionQuality(
        available_count=available_count,
        total_count=total_count,
        coverage_pct=(
            round(available_count / total_count * 100, 1) if total_count else 100
        ),
        source=batch.meta.source,
        as_of=batch.meta.as_of,
        degraded=degraded,
        reason=(
            f"{total_count - available_count} 只股票缺少盘中时机分"
            if degraded
            else None
        ),
    )


def apply_live_quotes(
    ranking: RadarRanking,
    batch: LiveQuoteBatch,
    stabilizer: RadarTimingStabilizer,
) -> RadarRanking:
    live_quotes = {
        f"{quote.code}.{quote.exchange}": quote
        for quote in batch.quotes
        if quote.exchange is not None
    }
    stale_symbols = set(batch.stale_symbols)
    if batch.meta.market_phase not in _LIVE_TIMING_PHASES:
        confirmed_quotes = {
            symbol: quote
            for symbol, quote in live_quotes.items()
            if symbol not in stale_symbols
        }
        rows = [
            row.model_copy(
                update={
                    "quote": confirmed_quotes.get(
                        f"{row.code}.{row.exchange}", row.quote
                    ),
                    "timing_score": None,
                    "opportunity": (
                        row.opportunity.model_copy(
                            update={
                                "intraday_opportunity_score": None,
                                "intraday_adjustment": 0,
                                "current_opportunity_score": (
                                    row.opportunity.base_value_score
                                ),
                            }
                        )
                        if row.opportunity is not None
                        else None
                    ),
                }
            )
            for row in ranking.rows
        ]
        confirmed_times = [
            quote.timestamp
            for quote in confirmed_quotes.values()
            if quote.timestamp is not None
        ]
        return ranking.model_copy(
            update={
                "meta": ranking.meta.model_copy(
                    update={
                        "source": (
                            "+".join(
                                dict.fromkeys(
                                    (ranking.meta.source, f"{batch.meta.source}-close")
                                )
                            )
                            if confirmed_quotes
                            else ranking.meta.source
                        ),
                        "as_of": (
                            max([ranking.meta.as_of, *confirmed_times])
                            if confirmed_times
                            else ranking.meta.as_of
                        ),
                        "market_phase": batch.meta.market_phase,
                        "warnings": list(
                            dict.fromkeys(
                                (*ranking.meta.warnings, *batch.meta.warnings)
                            )
                        ),
                    }
                ),
                "rows": rows,
            }
        )

    rows: list[RadarRow] = []
    timing_count = 0
    warnings = list(dict.fromkeys((*ranking.meta.warnings, *batch.meta.warnings)))
    for row in ranking.rows:
        symbol = f"{row.code}.{row.exchange}"
        quote = live_quotes.get(f"{row.code}.{row.exchange}")
        quote_is_stale = symbol in stale_symbols
        if quote is None or quote_is_stale:
            evaluation = TimingEvaluation(
                timing_score=None,
                candidate_state=(
                    EntryState.BLOCKED
                    if row.risk_gate.value == "blocked"
                    else EntryState.WAIT_CONFIRMATION
                ),
                rationale=(
                    "风险闸门已阻断，当前不参与。"
                    if row.risk_gate.value == "blocked"
                    else (
                        "实时行情回退为旧缓存，等待有效报价确认。"
                        if quote_is_stale
                        else "未取得最新盘中报价，等待有效报价确认。"
                    )
                ),
            )
        else:
            evaluation = evaluate_intraday_timing(
                row.entry_plan,
                row.technical,
                quote,
                row.risk_gate,
            )
            if evaluation.candidate_state is EntryState.INSUFFICIENT_DATA:
                evaluation = TimingEvaluation(
                    timing_score=evaluation.timing_score,
                    candidate_state=EntryState.WAIT_CONFIRMATION,
                    rationale="盘中信号字段不完整，等待下一次有效报价确认。",
                )
        if quote is None or quote_is_stale:
            stabilizer.invalidate(symbol)
            stable_state = evaluation.candidate_state
        else:
            try:
                stable_state = stabilizer.update(
                    symbol,
                    batch.meta.trade_date,
                    quote.timestamp,
                    _plan_fingerprint(row.entry_plan),
                    evaluation,
                )
            except Exception:
                logger.warning("盘中状态确认失败: %s", symbol, exc_info=True)
                try:
                    stabilizer.invalidate(symbol)
                except Exception:
                    logger.warning("盘中状态失效失败: %s", symbol, exc_info=True)
                stable_state = (
                    evaluation.candidate_state
                    if evaluation.candidate_state in _IMMEDIATE_STATES
                    else EntryState.WAIT_CONFIRMATION
                )
                warnings.append(f"盘中状态确认失败: {symbol}")
        if evaluation.timing_score is not None:
            timing_count += 1
        updates: dict[str, object] = {
            "timing_score": evaluation.timing_score,
            "entry_plan": _updated_entry_plan(
                row.entry_plan,
                stable_state,
                evaluation.rationale,
            ),
        }
        base_score = (
            row.opportunity.base_value_score
            if row.opportunity is not None
            else row.score
        )
        relative_values = [
            value
            for value in (
                row.dimension_scores.get("sector_strength"),
                row.dimension_scores.get("momentum"),
            )
            if value is not None
        ]
        intraday = score_intraday_opportunity(
            row.entry_plan,
            row.technical,
            quote if not quote_is_stale else None,
            relative_strength_score=(
                sum(relative_values) / len(relative_values)
                if relative_values
                else None
            ),
            fund_flow_score=row.dimension_scores.get("fund_flow"),
        )
        opportunity = combine_opportunity_scores(
            base_score,
            intraday.score,
        )
        updates["opportunity"] = OpportunityScoreSnapshot(
            base_value_score=opportunity.base_score,
            intraday_opportunity_score=opportunity.intraday_score,
            intraday_adjustment=opportunity.adjustment,
            current_opportunity_score=opportunity.current_score,
            intraday_coverage_pct=(
                intraday.coverage_pct
            ),
        )
        if quote is not None:
            updates["quote"] = quote
        rows.append(
            row.model_copy(update=updates)
        )

    dimensions = dict(ranking.data_quality.dimensions)
    timing_quality = _timing_quality(
        batch,
        available_count=timing_count,
        total_count=len(rows),
    )
    dimensions["intraday_timing"] = timing_quality
    complete = [
        key
        for key in ranking.data_quality.complete_dimensions
        if key != "intraday_timing"
    ]
    missing = [
        key
        for key in ranking.data_quality.missing_dimensions
        if key != "intraday_timing"
    ]
    (missing if timing_quality.degraded else complete).append("intraday_timing")
    state = (
        CacheState.STALE
        if ranking.meta.cache_state is CacheState.STALE
        or batch.meta.cache_state is CacheState.STALE
        else batch.meta.cache_state
    )
    source = "+".join(
        dict.fromkeys((ranking.meta.source, f"{batch.meta.source}-live"))
    )
    return ranking.model_copy(
        update={
            "meta": ranking.meta.model_copy(
                update={
                    "source": source,
                    "as_of": batch.meta.as_of,
                    "trade_date": batch.meta.trade_date,
                    "market_phase": batch.meta.market_phase,
                    "cache_state": state,
                    "warnings": list(dict.fromkeys(warnings)),
                }
            ),
            "data_quality": ranking.data_quality.model_copy(
                update={
                    "dimensions": dimensions,
                    "complete_dimensions": complete,
                    "missing_dimensions": missing,
                }
            ),
            "rows": rows,
        }
    )
