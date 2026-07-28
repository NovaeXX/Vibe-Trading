import logging
from datetime import date, datetime, timedelta, timezone

from novae_api.models.common import CacheState, DataMeta, MarketPhase
from novae_api.models.market import LiveQuoteBatch, Quote
from novae_api.models.radar import (
    DimensionQuality,
    EntryPlan,
    EntryState,
    HistoricalPerformance,
    OpportunityScoreSnapshot,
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
                opportunity=OpportunityScoreSnapshot(
                    base_value_score=68,
                    intraday_opportunity_score=None,
                    intraday_adjustment=0,
                    current_opportunity_score=68,
                ),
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
    assert row.opportunity is not None
    assert row.opportunity.intraday_opportunity_score is not None
    assert abs(row.opportunity.intraday_adjustment) <= 8
    assert row.opportunity.current_opportunity_score != row.opportunity.base_value_score
    assert row.confidence == original.confidence
    assert row.dimension_scores == original.dimension_scores
    assert row.contributions == original.contributions
    assert row.missing_dimensions == original.missing_dimensions
    assert row.rank == original.rank
    assert row.rank_change == original.rank_change
    assert row.entry_plan.state is EntryState.WAIT_CONFIRMATION
    assert (
        row.entry_plan.trigger
        == "进入参考买入区，盘中时机分达到 65，且趋势、风险与收益风险比通过"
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


def test_live_overlay_resets_ready_when_any_plan_price_changes() -> None:
    def batch(timestamp: datetime) -> LiveQuoteBatch:
        return LiveQuoteBatch(
            meta=_meta(timestamp),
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
                    timestamp=timestamp,
                )
            ],
        )

    ranking = _ranking()
    source_row = ranking.rows[0]
    ranking = ranking.model_copy(
        update={
            "rows": [
                source_row.model_copy(
                    update={
                        "entry_plan": source_row.entry_plan.model_copy(
                            update={"missing_conditions": ["突破确认", "突破量能"]}
                        )
                    }
                )
            ]
        }
    )
    second_time = LIVE_TIME + timedelta(seconds=30)
    third_time = second_time + timedelta(seconds=30)
    for field in (
        "entry_low",
        "entry_high",
        "stop_loss",
        "target_low",
        "target_high",
    ):
        stabilizer = RadarTimingStabilizer()
        apply_live_quotes(ranking, batch(LIVE_TIME), stabilizer)
        ready = apply_live_quotes(ranking, batch(second_time), stabilizer)
        assert ready.rows[0].entry_plan.state is EntryState.READY
        assert ready.rows[0].entry_plan.missing_conditions == []

        plan = ranking.rows[0].entry_plan
        changed_plan = plan.model_copy(update={field: getattr(plan, field) + 0.01})
        changed_row = ranking.rows[0].model_copy(update={"entry_plan": changed_plan})
        changed_ranking = ranking.model_copy(update={"rows": [changed_row]})

        result = apply_live_quotes(changed_ranking, batch(third_time), stabilizer)

        assert result.rows[0].entry_plan.state is EntryState.WAIT_CONFIRMATION, field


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
    assert row.entry_plan.state is EntryState.WAIT_CONFIRMATION
    assert row.entry_plan.entry_low == original.entry_plan.entry_low
    assert row.entry_plan.entry_high == original.entry_plan.entry_high
    assert row.entry_plan.stop_loss == original.entry_plan.stop_loss
    assert row.entry_plan.target_low == original.entry_plan.target_low
    assert row.entry_plan.target_high == original.entry_plan.target_high
    assert row.score == original.score
    assert row.opportunity is not None
    assert row.opportunity.intraday_opportunity_score is None
    assert row.opportunity.current_opportunity_score == 68
    assert row.opportunity.intraday_adjustment == 0
    assert row.rank == original.rank
    assert result.data_quality.dimensions["intraday_timing"].available_count == 0


def test_missing_live_quote_preserves_daily_plan_outside_intraday() -> None:
    ranking = _ranking()
    original = ranking.rows[0]
    batch = LiveQuoteBatch(
        meta=_meta(LIVE_TIME).model_copy(
            update={"market_phase": MarketPhase.PRE_MARKET}
        ),
        requested_count=1,
        quotes=[],
        missing_symbols=["600001.SH"],
    )

    result = apply_live_quotes(ranking, batch, RadarTimingStabilizer())
    row = result.rows[0]

    assert row.quote == original.quote
    assert row.timing_score is None
    assert row.entry_plan == original.entry_plan
    assert row.opportunity == original.opportunity
    assert result.meta.market_phase is MarketPhase.PRE_MARKET
    assert "intraday_timing" not in result.data_quality.dimensions


def test_missing_live_quote_preserves_blocked_base_row() -> None:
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
    assert result.rows[0].entry_plan.state is EntryState.BLOCKED


def test_stale_fallback_only_degrades_the_marked_symbol() -> None:
    def quote(code: str, exchange: str, timestamp: datetime) -> Quote:
        return Quote(
            code=code,
            exchange=exchange,
            name=code,
            price=10,
            pct=4,
            amount=1_200_000_000,
            turnover=3,
            volume_ratio=1.5,
            open=9.8,
            high=10.2,
            low=9.5,
            timestamp=timestamp,
        )

    ranking = _ranking()
    second_row = ranking.rows[0].model_copy(
        update={"rank": 2, "code": "000001", "exchange": "SZ"}
    )
    ranking = ranking.model_copy(update={"rows": [ranking.rows[0], second_row]})
    stabilizer = RadarTimingStabilizer()
    second_time = LIVE_TIME + timedelta(seconds=30)
    third_time = second_time + timedelta(seconds=30)
    for timestamp in (LIVE_TIME, second_time):
        batch = LiveQuoteBatch(
            meta=_meta(timestamp),
            requested_count=2,
            quotes=[
                quote("600001", "SH", timestamp),
                quote("000001", "SZ", timestamp),
            ],
        )
        result = apply_live_quotes(ranking, batch, stabilizer)

    assert [row.entry_plan.state for row in result.rows] == [
        EntryState.READY,
        EntryState.READY,
    ]

    fallback = LiveQuoteBatch(
        meta=_meta(third_time).model_copy(update={"cache_state": CacheState.STALE}),
        requested_count=2,
        quotes=[
            quote("600001", "SH", second_time),
            quote("000001", "SZ", third_time),
        ],
        stale_symbols=["600001.SH"],
    )
    result = apply_live_quotes(ranking, fallback, stabilizer)

    assert result.rows[0].timing_score is None
    assert result.rows[0].entry_plan.state is EntryState.WAIT_CONFIRMATION
    assert result.rows[1].timing_score is not None
    assert result.rows[1].entry_plan.state is EntryState.READY
    assert result.data_quality.dimensions["intraday_timing"].available_count == 1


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
    assert result.rows[0].entry_plan.state is EntryState.WAIT_CONFIRMATION
    assert result.data_quality.dimensions["intraday_timing"].available_count == 1


def test_stabilizer_failure_falls_back_without_blocking_the_overlay(caplog) -> None:
    class BrokenStabilizer:
        def update(self, *args, **kwargs) -> EntryState:
            raise RuntimeError("state store unavailable")

        def invalidate(self, symbol: str) -> None:
            pass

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


def test_stabilizer_failure_preserves_immediate_candidate_states() -> None:
    class BrokenStabilizer:
        def update(self, *args, **kwargs) -> EntryState:
            raise RuntimeError("state store unavailable")

        def invalidate(self, symbol: str) -> None:
            pass

    ranking = _ranking()
    complete_quote = Quote(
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
    scenarios = (
        (
            ranking.rows[0].model_copy(update={"risk_gate": RiskGate.BLOCKED}),
            complete_quote,
            EntryState.BLOCKED,
        ),
        (
            ranking.rows[0],
            complete_quote.model_copy(update={"pct": 9}),
            EntryState.DO_NOT_CHASE,
        ),
        (
            ranking.rows[0],
            complete_quote.model_copy(update={"amount": None}),
            EntryState.WAIT_CONFIRMATION,
        ),
    )
    for row, quote, expected in scenarios:
        batch = LiveQuoteBatch(
            meta=_meta(LIVE_TIME),
            requested_count=1,
            quotes=[quote],
        )
        result = apply_live_quotes(
            ranking.model_copy(update={"rows": [row]}),
            batch,
            BrokenStabilizer(),  # type: ignore[arg-type]
        )

        assert result.rows[0].entry_plan.state is expected
        assert any("盘中状态确认失败" in item for item in result.meta.warnings)


def test_one_time_stabilizer_failure_invalidates_previous_ready_history() -> None:
    class FailOnceStabilizer:
        def __init__(self, delegate: RadarTimingStabilizer) -> None:
            self.delegate = delegate
            self.fail_next = False

        def update(self, *args, **kwargs) -> EntryState:
            if self.fail_next:
                self.fail_next = False
                raise RuntimeError("state store unavailable")
            return self.delegate.update(*args, **kwargs)

        def invalidate(self, symbol: str) -> None:
            self.delegate.invalidate(symbol)

    def batch(timestamp: datetime) -> LiveQuoteBatch:
        return LiveQuoteBatch(
            meta=_meta(timestamp),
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
                    timestamp=timestamp,
                )
            ],
        )

    ranking = _ranking()
    delegate = RadarTimingStabilizer()
    stabilizer = FailOnceStabilizer(delegate)
    second_time = LIVE_TIME + timedelta(seconds=30)
    failure_time = second_time + timedelta(seconds=30)
    recovery_time = failure_time + timedelta(seconds=30)
    confirmed_time = recovery_time + timedelta(seconds=30)
    apply_live_quotes(ranking, batch(LIVE_TIME), stabilizer)  # type: ignore[arg-type]
    ready = apply_live_quotes(ranking, batch(second_time), stabilizer)  # type: ignore[arg-type]
    assert ready.rows[0].entry_plan.state is EntryState.READY

    blocked_row = ranking.rows[0].model_copy(update={"risk_gate": RiskGate.BLOCKED})
    stabilizer.fail_next = True
    failed = apply_live_quotes(
        ranking.model_copy(update={"rows": [blocked_row]}),
        batch(failure_time),
        stabilizer,  # type: ignore[arg-type]
    )

    assert failed.rows[0].entry_plan.state is EntryState.BLOCKED
    first_recovery = apply_live_quotes(
        ranking,
        batch(recovery_time),
        stabilizer,  # type: ignore[arg-type]
    )
    second_recovery = apply_live_quotes(
        ranking,
        batch(confirmed_time),
        stabilizer,  # type: ignore[arg-type]
    )
    assert first_recovery.rows[0].entry_plan.state is EntryState.WAIT_CONFIRMATION
    assert second_recovery.rows[0].entry_plan.state is EntryState.READY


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
