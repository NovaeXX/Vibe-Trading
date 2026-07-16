import logging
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
from novae_api.services.radar_timing_state import RadarTimingStabilizer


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
                    target_low=12,
                    target_high=13,
                    risk_reward_ratio=2,
                    trigger="等待量能确认",
                    rationale="量能不足",
                ),
            )
        ],
    )


def test_live_quotes_only_overlay_intraday_fields() -> None:
    ranking = _ranking()
    original = ranking.rows[0]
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
                open=9.8,
                high=10.2,
                low=9.5,
                timestamp=LIVE_TIME,
            )
        ],
    )

    result = apply_live_quotes(ranking, batch, RadarTimingStabilizer())
    row = result.rows[0]

    assert row.quote.price == 10
    assert row.timing_score is not None
    assert row.score == original.score
    assert row.confidence == original.confidence
    assert row.dimension_scores == original.dimension_scores
    assert row.contributions == original.contributions
    assert row.missing_dimensions == original.missing_dimensions
    assert row.rank == original.rank
    assert row.rank_change == original.rank_change
    assert row.entry_plan.state is EntryState.WAIT_CONFIRMATION
    assert (
        row.entry_plan.trigger
        == "进入参考买入区，盘中时机分达到 70，且趋势、风险与收益风险比通过"
    )
    assert result.meta.as_of == LIVE_TIME
    assert result.meta.source == "cached-radar+tencent-live"
    assert result.data_quality.dimensions["momentum"] == ranking.data_quality.dimensions["momentum"]
    assert result.data_quality.dimensions["liquidity"] == ranking.data_quality.dimensions["liquidity"]
    assert result.data_quality.dimensions["intraday_timing"].available_count == 1
    assert result.data_quality.dimensions["intraday_timing"].source == "tencent"


def test_live_overlay_preserves_row_order_rank_and_rank_change() -> None:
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
                open=9.5,
                high=10,
                low=8.5,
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
                open=9.8,
                high=10.2,
                low=9.5,
                timestamp=LIVE_TIME,
            ),
        ],
    )

    result = apply_live_quotes(ranking, batch, RadarTimingStabilizer())

    assert [row.code for row in result.rows] == ["600001", "000001"]
    assert [row.rank for row in result.rows] == [1, 2]
    assert [row.rank_change for row in result.rows] == [None, None]
    assert [row.score for row in result.rows] == [80, 50]


def test_missing_live_quote_degrades_timing_without_changing_stable_fields() -> None:
    ranking = _ranking()
    original = ranking.rows[0]
    batch = LiveQuoteBatch(
        meta=_meta(LIVE_TIME),
        requested_count=1,
        quotes=[],
    )

    result = apply_live_quotes(ranking, batch, RadarTimingStabilizer())
    row = result.rows[0]

    assert row.quote == original.quote
    assert row.timing_score is None
    assert row.entry_plan.state is EntryState.INSUFFICIENT_DATA
    assert row.entry_plan.entry_low == original.entry_plan.entry_low
    assert row.entry_plan.entry_high == original.entry_plan.entry_high
    assert row.entry_plan.stop_loss == original.entry_plan.stop_loss
    assert row.entry_plan.target_low == original.entry_plan.target_low
    assert row.entry_plan.target_high == original.entry_plan.target_high
    assert row.score == original.score
    assert row.rank == original.rank
    assert result.data_quality.dimensions["intraday_timing"].available_count == 0


def test_missing_live_quote_is_insufficient_even_for_a_blocked_base_row() -> None:
    ranking = _ranking()
    blocked = ranking.rows[0].model_copy(
        update={"risk_gate": RiskGate.BLOCKED}
    )
    ranking = ranking.model_copy(update={"rows": [blocked]})
    batch = LiveQuoteBatch(
        meta=_meta(LIVE_TIME),
        requested_count=1,
        quotes=[],
    )

    result = apply_live_quotes(ranking, batch, RadarTimingStabilizer())

    assert result.rows[0].timing_score is None
    assert result.rows[0].entry_plan.state is EntryState.INSUFFICIENT_DATA


def test_quote_without_timestamp_keeps_score_but_cannot_confirm_ready() -> None:
    batch = LiveQuoteBatch(
        meta=_meta(LIVE_TIME),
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
                open=9.8,
                high=10.2,
                low=9.5,
                timestamp=None,
            )
        ],
    )

    result = apply_live_quotes(_ranking(), batch, RadarTimingStabilizer())

    assert result.rows[0].timing_score is not None
    assert result.rows[0].entry_plan.state is EntryState.INSUFFICIENT_DATA
    assert result.data_quality.dimensions["intraday_timing"].available_count == 1


def test_stabilizer_failure_falls_back_without_blocking_the_overlay(caplog) -> None:
    class BrokenStabilizer:
        def update(self, *args, **kwargs) -> EntryState:
            raise RuntimeError("state store unavailable")

    quote = Quote(
        code="600001",
        exchange="SH",
        name="测试股份",
        price=10,
        pct=4,
        amount=1_200_000_000,
        turnover=3,
        volume_ratio=1.5,
        open=9.8,
        high=10.2,
        low=9.5,
        timestamp=LIVE_TIME,
    )
    batch = LiveQuoteBatch(
        meta=_meta(LIVE_TIME),
        requested_count=1,
        quotes=[quote],
    )

    with caplog.at_level(logging.WARNING):
        result = apply_live_quotes(_ranking(), batch, BrokenStabilizer())  # type: ignore[arg-type]

    assert result.rows[0].timing_score is not None
    assert result.rows[0].entry_plan.state is EntryState.WAIT_CONFIRMATION
    assert any("盘中状态确认失败" in warning for warning in result.meta.warnings)
    assert "state store unavailable" not in " ".join(result.meta.warnings)
    assert "盘中状态确认失败" in caplog.text


def test_stabilizer_failure_always_falls_back_to_wait_confirmation() -> None:
    class BrokenStabilizer:
        def update(self, *args, **kwargs) -> EntryState:
            raise RuntimeError("state store unavailable")

    ranking = _ranking()
    blocked_row = ranking.rows[0].model_copy(update={"risk_gate": RiskGate.BLOCKED})
    batch = LiveQuoteBatch(
        meta=_meta(LIVE_TIME),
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
                open=9.8,
                high=10.2,
                low=9.5,
                timestamp=LIVE_TIME,
            )
        ],
    )

    result = apply_live_quotes(
        ranking.model_copy(update={"rows": [blocked_row]}),
        batch,
        BrokenStabilizer(),  # type: ignore[arg-type]
    )

    assert result.rows[0].entry_plan.state is EntryState.WAIT_CONFIRMATION


def test_live_overlay_uses_the_quote_time_instead_of_a_future_daily_bar_time() -> None:
    future_close = datetime(2026, 7, 15, 7, 0, tzinfo=timezone.utc)
    ranking = _ranking().model_copy(update={"meta": _meta(future_close)})
    batch = LiveQuoteBatch(
        meta=_meta(LIVE_TIME),
        requested_count=1,
        quotes=[],
    )

    result = apply_live_quotes(ranking, batch, RadarTimingStabilizer())

    assert result.meta.as_of == LIVE_TIME
