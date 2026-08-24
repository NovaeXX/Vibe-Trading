from datetime import datetime, timedelta, timezone

from novae_collector.models import CollectorBatch, SourceProvenance
from novae_collector.spool import Spool


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)
BATCH_ID = "12345678-1234-4234-8234-1234567890ab"


def batch() -> CollectorBatch:
    return CollectorBatch(
        batchId=BATCH_ID,
        collectorId="novae-windows-1",
        dataset="quote",
        capturedAt=NOW,
        pluginVersion="0.2.5",
        provenance=SourceProvenance(
            source="tonghuasun_plugin",
            sourceTimestamp=NOW,
            receivedAt=NOW,
            freshness="fresh",
            traceId="trace-1",
        ),
        items=[{"fullCode": "SH.600000", "price": 10.5}],
    )


def test_enqueue_is_idempotent_and_ack_deletes_only_named_batch(tmp_path) -> None:
    spool = Spool(tmp_path / "spool.db")
    spool.enqueue(batch(), now=NOW)
    spool.enqueue(batch(), now=NOW)

    assert [item.batch_id for item in spool.due(now=NOW)] == [BATCH_ID]

    spool.ack(BATCH_ID)

    assert spool.due(now=NOW) == []


def test_failures_follow_bounded_backoff_schedule(tmp_path) -> None:
    spool = Spool(tmp_path / "spool.db")
    spool.enqueue(batch(), now=NOW)
    expected_delays = [1, 2, 5, 10, 30, 60, 60]
    cursor = NOW

    for attempt, delay in enumerate(expected_delays, start=1):
        stored = spool.mark_failed(BATCH_ID, now=cursor)
        assert stored.attempt_count == attempt
        assert stored.next_attempt_at == cursor + timedelta(seconds=delay)
        cursor = stored.next_attempt_at


def test_payload_bytes_are_stable_while_waiting_for_retry(tmp_path) -> None:
    spool = Spool(tmp_path / "spool.db")
    spool.enqueue(batch(), now=NOW)
    before = spool.get(BATCH_ID)

    spool.mark_failed(BATCH_ID, now=NOW)
    after = spool.get(BATCH_ID)

    assert before is not None and after is not None
    assert before.payload == after.payload
