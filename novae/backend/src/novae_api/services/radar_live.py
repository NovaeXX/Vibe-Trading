from novae_api.models.common import CacheState, RiskGate
from novae_api.models.market import LiveQuoteBatch, Quote
from novae_api.models.radar import (
    DimensionQuality,
    EntryPlan,
    EntryState,
    RadarRanking,
    RadarRow,
)
from novae_api.scoring.confidence import confidence_score
from novae_api.scoring.radar import (
    RadarSignals,
    score_liquidity,
    score_momentum,
    score_radar,
)


def _refresh_entry_plan(row: RadarRow, quote: Quote) -> EntryPlan:
    plan = row.entry_plan
    technical = row.technical
    if row.risk_gate is RiskGate.BLOCKED:
        return plan.model_copy(
            update={
                "state": EntryState.BLOCKED,
                "rationale": "存在阻断级风险，不进入交易池。",
            }
        )
    if (
        technical is None
        or quote.price is None
        or plan.entry_low is None
        or plan.entry_high is None
    ):
        return plan.model_copy(
            update={
                "state": EntryState.INSUFFICIENT_DATA,
                "rationale": "技术区间或最新价格不足，暂不判断入场状态。",
            }
        )

    price = quote.price
    at_limit_up = (
        quote.limit_up is not None and price >= quote.limit_up * 0.995
    ) or (quote.limit_up is None and quote.pct is not None and quote.pct >= 8.5)
    if at_limit_up:
        state = EntryState.DO_NOT_CHASE
        rationale = "价格接近涨停或当日急涨，等待回落到均线区间。"
    elif price > plan.entry_high + technical.atr14 * 0.5:
        state = EntryState.WAIT_PULLBACK
        rationale = "价格偏离均线和 ATR 区间，等待回踩。"
    elif (
        plan.entry_low <= price <= plan.entry_high
        and quote.volume_ratio is not None
        and quote.volume_ratio >= 1.2
        and technical.trend_score >= 60
        and row.risk_gate is RiskGate.PASSED
    ):
        state = EntryState.READY
        rationale = "价格位于观察区，盘中量比和趋势同时确认。"
    else:
        state = EntryState.WAIT_CONFIRMATION
        rationale = "价格、量比、趋势或风险核验尚未同时满足。"
    return plan.model_copy(
        update={
            "state": state,
            "trigger": "进入观察区且盘中量比达到 1.2",
            "rationale": rationale,
        }
    )


def _update_dynamic_quality(
    ranking: RadarRanking,
    batch: LiveQuoteBatch,
    *,
    live_count: int,
) -> dict[str, DimensionQuality]:
    dimensions = dict(ranking.data_quality.dimensions)
    total = len(ranking.rows)
    degraded = live_count < total
    reason = f"{total - live_count} 只股票未取得最新行情" if degraded else None
    for key in ("momentum", "liquidity"):
        dimensions[key] = DimensionQuality(
            available_count=live_count,
            total_count=total,
            coverage_pct=round(live_count / total * 100, 1) if total else 100,
            source=batch.meta.source,
            as_of=batch.meta.as_of,
            degraded=degraded,
            reason=reason,
        )
    return dimensions


def apply_live_quotes(
    ranking: RadarRanking,
    batch: LiveQuoteBatch,
) -> RadarRanking:
    previous_ranks = {row.code: row.rank for row in ranking.rows}
    live_quotes = {
        f"{quote.code}.{quote.exchange}": quote
        for quote in batch.quotes
        if quote.exchange is not None
    }
    rows: list[RadarRow] = []
    live_count = 0
    for row in ranking.rows:
        quote = live_quotes.get(f"{row.code}.{row.exchange}")
        if quote is None:
            rows.append(row)
            continue
        live_count += 1
        dimensions = dict(row.dimension_scores)
        dimensions["momentum"] = score_momentum(quote)
        dimensions["liquidity"] = score_liquidity(quote.amount, quote.turnover)
        signals = RadarSignals(
            momentum=dimensions.get("momentum"),
            sector_strength=dimensions.get("sector_strength"),
            fund_flow=dimensions.get("fund_flow"),
            trend_structure=dimensions.get("trend_structure"),
            historical_performance=dimensions.get("historical_performance"),
            catalyst=dimensions.get("catalyst"),
            liquidity=dimensions.get("liquidity"),
        )
        score = score_radar(signals)
        rows.append(
            row.model_copy(
                update={
                    "quote": quote,
                    "score": score.score,
                    "confidence": confidence_score(
                        signals,
                        sample_count=row.historical.sample_count,
                    ),
                    "dimension_scores": dimensions,
                    "contributions": score.contributions,
                    "missing_dimensions": score.missing_dimensions,
                    "entry_plan": _refresh_entry_plan(row, quote),
                }
            )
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
    rows = [
        row.model_copy(
            update={
                "rank": rank,
                "rank_change": previous_ranks[row.code] - rank,
            }
        )
        for rank, row in enumerate(rows, start=1)
    ]

    dimensions = _update_dynamic_quality(ranking, batch, live_count=live_count)
    complete = [key for key, value in dimensions.items() if not value.degraded]
    missing = [key for key, value in dimensions.items() if value.degraded]
    state = (
        CacheState.STALE
        if ranking.meta.cache_state is CacheState.STALE
        or batch.meta.cache_state is CacheState.STALE
        else batch.meta.cache_state
    )
    source = "+".join(
        dict.fromkeys((ranking.meta.source, f"{batch.meta.source}-live"))
    )
    warnings = list(dict.fromkeys((*ranking.meta.warnings, *batch.meta.warnings)))
    return ranking.model_copy(
        update={
            "meta": ranking.meta.model_copy(
                update={
                    "source": source,
                    "as_of": batch.meta.as_of,
                    "trade_date": batch.meta.trade_date,
                    "market_phase": batch.meta.market_phase,
                    "cache_state": state,
                    "warnings": warnings,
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
