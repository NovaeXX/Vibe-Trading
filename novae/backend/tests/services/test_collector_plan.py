from datetime import datetime, timedelta, timezone

from novae_api.models.collector import CollectorBatch, SourceProvenance
from novae_api.services.collector_plan import CollectorPlanService
from novae_api.storage.database import Database


NOW = datetime(2026, 8, 28, 2, 0, tzinfo=timezone.utc)


def test_priority_plan_covers_all_business_pools_and_never_synthesizes_level2(
    tmp_path,
) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    service = CollectorPlanService(
        database,
        strategy_version="a-stock-enhanced-v2.0.0",
        max_codes=6,
        now=lambda: NOW,
    )

    plan = service._priority_plan({
        "pending_exits": ["600001.SH", "600002.SH"],
        "positions": ["600002.SH", "600003.SH"],
        "buy_intents": ["600004.SH"],
        "candidates": ["600005.SH"],
        "watchlist": ["600006.SH"],
        "auction_focus": ["600007.SH"],
        "shortline_focus": ["600008.SH"],
    })

    assert plan.codes == [
        "600001.SH", "600002.SH", "600003.SH",
        "600004.SH", "600005.SH", "600006.SH",
    ]
    assert plan.dropped_codes == ["600007.SH", "600008.SH"]
    assert [group.name for group in plan.groups] == [
        "pending_exits", "positions", "buy_intents", "candidates",
        "watchlist", "auction_focus", "shortline_focus",
    ]

    full_plan = service.build()
    assert full_plan.level2.fallback_allowed is False
    assert full_plan.level2.capabilities == ("orders", "cancels", "trades")
    assert full_plan.candle_mode == "backfill70"


def test_recent_chart_request_preempts_priority_minute_candle_prefetch(
    tmp_path,
) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    service = CollectorPlanService(
        database,
        strategy_version="a-stock-enhanced-v2.0.0",
        max_codes=2,
        now=lambda: NOW,
    )
    service.kline_requests.request(
        "600519.SH", period=2, requested_at=NOW - timedelta(minutes=1)
    )
    service.kline_requests.request(
        "000001.SZ", period=7, requested_at=NOW - timedelta(minutes=1)
    )

    plan = service.build()

    assert plan.minute_candle_codes == ["600519.SH"]
    assert plan.candle_codes[0] == "000001.SZ"


def test_candle_plan_backfills_only_uncovered_symbols_then_turns_incremental(
    tmp_path,
) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    service = CollectorPlanService(
        database,
        strategy_version="a-stock-enhanced-v2.0.0",
        now=lambda: NOW,
    )

    def accept(code: str, suffix: str, *, period: int = 7) -> None:
        service.batches.insert_once(CollectorBatch(
            batchId=f"12345678-1234-4234-8234-1234567890{suffix}",
            collectorId="novae-windows-1",
            dataset="candle",
            capturedAt=NOW,
            pluginVersion="0.2.5",
            provenance=SourceProvenance(
                source="tonghuasun_plugin",
                sourceTimestamp=NOW,
                receivedAt=NOW,
                freshness="fresh",
                traceId=f"trace-{suffix}",
            ),
            items=[{"security": {"fullCode": code}, "period": period}],
        ))

    accept("600000.SH", "00", period=2)
    assert service._candle_work(["600000.SH", "000001.SZ"])[0] == [
        "600000.SH", "000001.SZ"
    ]

    accept("600000.SH", "01")
    assert service._candle_work(["600000.SH", "000001.SZ"]) == (
        ["000001.SZ"],
        "backfill70",
    )

    accept("000001.SZ", "02")
    assert service._candle_work(["600000.SH", "000001.SZ"]) == (
        ["600000.SH", "000001.SZ"],
        "incremental2",
    )


def test_classification_requires_both_industry_and_block_and_ranking_feeds_focus(
    tmp_path,
) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    service = CollectorPlanService(
        database,
        strategy_version="a-stock-enhanced-v2.0.0",
        now=lambda: NOW,
    )
    service.batches.insert_once(CollectorBatch(
        batchId="22345678-1234-4234-8234-123456789001",
        collectorId="novae-windows-1",
        dataset="classification",
        capturedAt=NOW,
        pluginVersion="0.2.5",
        provenance=SourceProvenance(
            source="tonghuasun_plugin", sourceTimestamp=NOW,
            receivedAt=NOW, freshness="fresh", traceId="trace-classification",
        ),
        items=[{
            "security": {"fullCode": "600000.SH"},
            "classificationKind": "industry",
        }],
    ))
    assert service._classification_work(["600000.SH"]) == ["600000.SH"]

    service.batches.insert_once(CollectorBatch(
        batchId="22345678-1234-4234-8234-123456789002",
        collectorId="novae-windows-1",
        dataset="classification",
        capturedAt=NOW,
        pluginVersion="0.2.5",
        provenance=SourceProvenance(
            source="tonghuasun_plugin", sourceTimestamp=NOW,
            receivedAt=NOW, freshness="fresh", traceId="trace-block",
        ),
        items=[{
            "security": {"fullCode": "600000.SH"},
            "classificationKind": "block",
        }],
    ))
    assert service._classification_work(["600000.SH"]) == []

    service.batches.insert_once(CollectorBatch(
        batchId="22345678-1234-4234-8234-123456789003",
        collectorId="novae-windows-1",
        dataset="ranking",
        capturedAt=NOW,
        pluginVersion="0.2.5",
        provenance=SourceProvenance(
            source="tonghuasun_plugin", sourceTimestamp=NOW,
            receivedAt=NOW, freshness="fresh", traceId="trace-ranking",
        ),
        items=[{"security": {"fullCode": "000001.SZ"}}],
    ))
    assert service._shortline_focus_codes() == ["000001.SZ"]
