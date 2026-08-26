from datetime import datetime, timedelta, timezone

import pytest

from novae_api.models.collector import CollectorBatch
from novae_api.services.realtime_feed import RealtimeEvent, RealtimeFeed
from novae_api.services.quant_data import QuantDataService
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.database import Database


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)


def event(**updates):
    values = {
        "full_code": "600000.SH", "timestamp": NOW,
        "price": 10.1, "volume": 1000, "sequence_no": "42",
        "payload": {"source": "tonghuasun_plugin"},
    }
    values.update(updates)
    return RealtimeEvent(**values)


def feed(tmp_path):
    database = Database(tmp_path / "feed.db")
    database.initialize()
    return RealtimeFeed(database)


def test_duplicate_event_is_consumed_once(tmp_path):
    service = feed(tmp_path)
    assert service.ingest(event()) is True
    assert service.ingest(event()) is False


def test_dropped_count_blocks_fill_evidence_until_rest_backfill(tmp_path):
    service = feed(tmp_path)
    service.ingest(event(dropped_count=3))
    assert service.health().state == "degraded"
    service.mark_backfilled(NOW + timedelta(seconds=1))
    assert service.health().state == "healthy"


def test_backfill_only_clears_codes_that_were_repaired(tmp_path):
    service = feed(tmp_path)
    service.mark_degraded(NOW, ["600000.SH", "000001.SZ"])
    service.mark_backfilled(NOW + timedelta(seconds=1), codes=["600000.SH"])
    assert service.health().state == "degraded"
    service.mark_backfilled(
        NOW + timedelta(seconds=2), codes=["000001.SZ"]
    )
    assert service.health().state == "healthy"


def test_empty_subscription_plan_needs_no_backfill_evidence(tmp_path):
    service = feed(tmp_path)

    assert service._verified_backfill([], NOW) is True


def test_data_gate_is_scoped_to_the_unrepaired_security(tmp_path):
    database = Database(tmp_path / "scoped-gate.db")
    database.initialize()
    feed_service = RealtimeFeed(database)
    data = QuantDataService(CollectorBatchStore(database))
    feed_service.mark_degraded(NOW, ["600000.SH", "000001.SZ"])
    feed_service.mark_backfilled(NOW, codes=["600000.SH"])
    assert data._feed_backfill_required("600000.SH") is False
    assert data._feed_backfill_required("000001.SZ") is True


def test_timestamp_regression_degrades_feed(tmp_path):
    service = feed(tmp_path)
    service.ingest(event())
    service.ingest(event(
        sequence_no="43", timestamp=NOW - timedelta(seconds=1)
    ))
    health = service.health()
    assert health.timestamp_regressions == 1
    assert health.rest_backfill_required is True


def test_timestamp_regression_is_scoped_to_security(tmp_path):
    service = feed(tmp_path)
    service.ingest(event())
    service.ingest(event(
        full_code="000001.SZ", sequence_no="43",
        timestamp=NOW - timedelta(seconds=1),
    ))
    assert service.health().timestamp_regressions == 0


def test_same_event_in_one_batch_dispatches_once_with_exact_payload(tmp_path):
    database = Database(tmp_path / "exact.db")
    database.initialize()

    class Data:
        def __init__(self): self.rows = []
        def execution_evidence_for_event(self, row, *, at):
            self.rows.append((row, at)); return object()

    class Runtime:
        def __init__(self): self.calls = 0
        def consume_realtime(self, trade_date, evidence): self.calls += 1

    data, runtime = Data(), Runtime()
    service = RealtimeFeed(database, runtime=runtime, data=data)
    item = {
        "security": {"fullCode": "600000.SH"},
        "timestampUtc": NOW.isoformat(), "sequenceNo": "42",
        "values": {"latest": 10.1},
    }
    batch = CollectorBatch.model_validate({
        "batchId": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
        "collectorId": "novae-windows-1", "dataset": "realtime",
        "capturedAt": NOW.isoformat(), "pluginVersion": "0.2.5",
        "provenance": {
            "source": "tonghuasun_plugin", "sourceTimestamp": NOW.isoformat(),
            "receivedAt": NOW.isoformat(), "freshness": "fresh", "traceId": "trace",
        },
        "items": [item, item],
    })
    assert service.ingest_batch(batch) == 1
    assert runtime.calls == 1
    assert data.rows == [(item, NOW)]


def test_batch_retry_dispatches_persisted_but_unfinished_event(tmp_path):
    database = Database(tmp_path / "retry.db")
    database.initialize()

    class Data:
        def execution_evidence(self, symbol, *, at): return object()

    class Runtime:
        def __init__(self): self.fail = True; self.calls = 0
        def consume_realtime(self, trade_date, evidence):
            if self.fail: self.fail = False; raise RuntimeError("temporary")
            self.calls += 1

    runtime = Runtime()
    service = RealtimeFeed(database, runtime=runtime, data=Data())
    batch = CollectorBatch.model_validate({
        "batchId": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        "collectorId": "novae-windows-1", "dataset": "realtime",
        "capturedAt": NOW.isoformat(), "pluginVersion": "0.2.5",
        "provenance": {
            "source": "tonghuasun_plugin", "sourceTimestamp": NOW.isoformat(),
            "receivedAt": NOW.isoformat(), "freshness": "fresh",
            "traceId": "trace-realtime",
        },
        "items": [{
            "security": {"fullCode": "600000.SH"},
            "timestampUtc": NOW.isoformat(), "sequenceNo": "42",
            "values": {"latest": 10.1},
        }],
    })

    with pytest.raises(RuntimeError, match="temporary"):
        service.ingest_batch(batch)
    assert service.ingest_batch(batch) == 0
    assert runtime.calls == 1
