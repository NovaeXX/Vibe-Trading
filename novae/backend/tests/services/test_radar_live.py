from datetime import date, datetime, timezone

from novae_api.models.common import CacheState, DataMeta, MarketPhase
from novae_api.models.market import LiveQuoteBatch, Quote
from novae_api.models.radar import (
    DimensionQuality,
    EntryPlan,
    EntryState,
    HistoricalPerformance,
    RadarDataQuality,
    RadarRanking,
    RadarRow,
    TechnicalSnapshot,
)
from novae_api.models.common import RiskGate
from novae_api.services.radar_live import apply_live_quotes


BASE_TIME = datetime(2026, 7, 15, 1, 30, tzinfo=timezone.utc)
LIVE_TIME = datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc)


def _meta(as_of: datetime) -> DataMeta:
    return DataMeta(
        source="cached-radar",
        as_of=as_of,
        trade_date=date(2026, 7, 15),
        market_phase=MarketPhase.INTRADAY,
        cache_state=CacheState.FRESH,
    )


def _ranking() -> RadarRanking:
    dimensions = {
        key: DimensionQuality(
            available_count=1,
            total_count=1,
            coverage_pct=100,
            source="cached-radar",
            as_of=BASE_TIME,
        )
        for key in (
            "momentum",
            "sector_strength",
            "fund_flow",
            "trend_structure",
            "historical_performance",
            "catalyst",
            "liquidity",
        )
    }
    return RadarRanking(
        meta=_meta(BASE_TIME),
        score_version="radar-v1.1.0",
        universe_count=1,
        eligible_count=1,
        candidate_count=1,
        blocked_count=0,
        data_quality=RadarDataQuality(
            dimensions=dimensions,
            complete_dimensions=list(dimensions),
        ),
        rows=[
            RadarRow(
                rank=1,
                code="600001",
                exchange="SH",
                name="测试股份",
                score=50,
                confidence=50,
                risk_gate=RiskGate.PASSED,
                risk_data_complete=True,
                dimension_scores={
                    "momentum": 50,
                    "sector_strength": 50,
                    "fund_flow": 60,
                    "trend_structure": 70,
                    "historical_performance": 55,
                    "catalyst": 80,
                    "liquidity": 60,
                },
                contributions={},
                quote=Quote(
                    code="600001",
                    exchange="SH",
                    name="测试股份",
                    price=9.8,
                    pct=0,
                    amount=200_000_000,
                    turnover=2,
                    volume_ratio=1,
                    timestamp=BASE_TIME,
                ),
                historical=HistoricalPerformance(
                    sample_count=40,
                    win_rate_1d=55,
                    win_rate_3d=58,
                    win_rate_5d=60,
                    avg_return_1d=1,
                    avg_return_3d=2,
                    avg_return_5d=3,
                    note="可用",
                ),
                technical=TechnicalSnapshot(
                    ma5=10,
                    ma10=10.1,
                    ma20=9.8,
                    atr14=1,
                    support=9,
                    resistance=12,
                    trend_score=70,
                ),
                entry_plan=EntryPlan(
                    state=EntryState.WAIT_CONFIRMATION,
                    entry_low=9.5,
                    entry_high=10.5,
                    stop_loss=8.5,
                    trigger="等待量能确认",
                    rationale="量能不足",
                ),
            )
        ],
    )


def test_live_quotes_recalculate_dynamic_score_confidence_and_entry_state() -> None:
    batch = LiveQuoteBatch(
        meta=DataMeta(
            source="tencent",
            as_of=LIVE_TIME,
            trade_date=date(2026, 7, 15),
            market_phase=MarketPhase.INTRADAY,
            cache_state=CacheState.FRESH,
        ),
        requested_count=1,
        quotes=[
            Quote(
                code="600001",
                exchange="SH",
                name="测试股份",
                price=10,
                pct=4,
                amount=1_200_000_000,
                turnover=3,
                volume_ratio=1.5,
                timestamp=LIVE_TIME,
            )
        ],
    )

    result = apply_live_quotes(_ranking(), batch)
    row = result.rows[0]

    assert row.quote.price == 10
    assert row.dimension_scores["momentum"] == 95
    assert row.dimension_scores["liquidity"] == 95
    assert row.score == 71.75
    assert row.confidence == 90.5
    assert row.entry_plan.state is EntryState.READY
    assert row.rank == 1
    assert result.meta.as_of == LIVE_TIME
    assert result.meta.source == "cached-radar+tencent-live"
    assert result.data_quality.dimensions["momentum"].source == "tencent"


def test_live_scores_reorder_rows_and_show_intraday_rank_change() -> None:
    base = _ranking()
    first = base.rows[0].model_copy(
        update={"rank": 1, "code": "600001", "score": 80}
    )
    second = base.rows[0].model_copy(
        update={
            "rank": 2,
            "code": "000001",
            "exchange": "SZ",
            "score": 50,
        }
    )
    ranking = base.model_copy(update={"rows": [first, second]})
    batch = LiveQuoteBatch(
        meta=_meta(LIVE_TIME),
        requested_count=2,
        quotes=[
            Quote(
                code="600001",
                exchange="SH",
                name="first",
                price=9,
                pct=-5,
                amount=100_000_000,
                turnover=0.5,
                volume_ratio=0.6,
                timestamp=LIVE_TIME,
            ),
            Quote(
                code="000001",
                exchange="SZ",
                name="second",
                price=10,
                pct=4,
                amount=1_200_000_000,
                turnover=3,
                volume_ratio=1.5,
                timestamp=LIVE_TIME,
            ),
        ],
    )

    result = apply_live_quotes(ranking, batch)

    assert [row.code for row in result.rows] == ["000001", "600001"]
    assert [row.rank for row in result.rows] == [1, 2]
    assert [row.rank_change for row in result.rows] == [1, -1]


def test_live_overlay_uses_the_quote_time_instead_of_a_future_daily_bar_time() -> None:
    future_close = datetime(2026, 7, 15, 7, 0, tzinfo=timezone.utc)
    ranking = _ranking().model_copy(update={"meta": _meta(future_close)})
    batch = LiveQuoteBatch(
        meta=_meta(LIVE_TIME),
        requested_count=1,
        quotes=[],
    )

    result = apply_live_quotes(ranking, batch)

    assert result.meta.as_of == LIVE_TIME
