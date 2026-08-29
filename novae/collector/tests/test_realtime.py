import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from novae_collector.realtime import (
    CloudSubscriptionProvider,
    CollectionWorkPlan,
    RealtimeCollector,
    RealtimeProtocolError,
    SubscriptionPlanner,
    realtime_event_key,
)


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)


class Uploader:
    def __init__(self): self.batches = []
    def send(self, batch): self.batches.append(batch); return True


def collector(*, monotonic=lambda: 0):
    return RealtimeCollector(
        base_url="http://127.0.0.1:17180", token="secret",
        collector_id="novae-windows-1", plugin_version="0.2.5",
        uploader=Uploader(), subscription_provider=lambda: SubscriptionPlanner().plan(
            exits=[], positions=[], candidates=[]
        ),
        rest_backfill=lambda codes: True, clock=lambda: NOW,
        monotonic=monotonic,
    )


def event(sequence="42", *, timestamp=NOW):
    return {
        "security": {"fullCode": "600000.SH"},
        "timestampUtc": timestamp.isoformat(),
        "sequenceNo": sequence,
        "values": {"latest": 10.1, "transaction_volume": 1000},
    }


def test_subscription_priority_is_exit_then_position_then_candidate():
    plan = SubscriptionPlanner(max_codes=80).plan(
        exits=["600000.SH"], positions=["000001.SZ"],
        candidates=[f"600{i:03d}.SH" for i in range(100)],
    )
    assert plan.codes[:2] == ("600000.SH", "000001.SZ")
    assert len(plan.codes) == 80
    assert plan.dropped_candidates


def test_cloud_subscription_provider_prioritizes_dashboard_execution_risk():
    response = {
        "pendingExits": [{"fullCode": "600000.SH"}],
        "positions": [{"fullCode": "000001.SZ"}],
        "buyIntents": [{"fullCode": "920001.BJ"}],
        "candidates": [{"fullCode": "600519.SH"}],
    }
    client = httpx.Client(
        base_url="https://novae.example",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json=response)
        ),
    )

    plan = CloudSubscriptionProvider(
        client=client, planner=SubscriptionPlanner(max_codes=80)
    )()

    assert plan.codes == (
        "600000.SH",
        "000001.SZ",
        "920001.BJ",
        "600519.SH",
    )


def test_cloud_subscription_provider_prefers_signed_unified_plan() -> None:
    provider = CloudSubscriptionProvider(
        planner=SubscriptionPlanner(max_codes=100),
        plan_fetcher=lambda: {
            "generatedAt": "2026-08-25T01:30:00Z",
            "catalogDue": True,
            "closeSnapshotCodes": ["600000.SH", "000001.SZ"],
            "candleCodes": ["600000.SH"],
            "candleMode": "backfill70",
            "minuteCandleCodes": ["000001.SZ", "600000.SH"],
            "classificationCodes": ["600000.SH", "000001.SZ"],
            "rankingsDue": True,
            "newsKeywords": ["浦发银行"],
            "auctionCodes": ["000001.SZ"],
            "realtime": {
                "codes": ["600000.SH", "000001.SZ"],
                "droppedCodes": ["920001.BJ"],
            },
            "level2": {
                "codes": ["600000.SH", "000001.SZ", "920001.BJ"],
                "fallbackAllowed": False,
            },
        },
    )

    plan = provider()

    assert plan.codes == ("600000.SH", "000001.SZ")
    assert plan.dropped_candidates == ("920001.BJ",)
    assert provider.level2_codes == (
        "600000.SH", "000001.SZ", "920001.BJ"
    )
    assert provider.collection_plan == CollectionWorkPlan(
        generated_at="2026-08-25T01:30:00Z",
        catalog_due=True,
        close_snapshot_codes=("600000.SH", "000001.SZ"),
        candle_codes=("600000.SH",),
        candle_limit=70,
        minute_candle_codes=("000001.SZ", "600000.SH"),
        classification_codes=("600000.SH", "000001.SZ"),
        rankings_due=True,
        news_keywords=("浦发银行",),
        auction_codes=("000001.SZ",),
    )


def test_cloud_plan_fetch_is_throttled_and_keeps_last_complete_plan() -> None:
    calls = []
    current = [0.0]

    def fetcher():
        calls.append(current[0])
        return {
            "catalogDue": False,
            "closeSnapshotCodes": ["600000.SH"],
            "candleCodes": ["600000.SH"],
            "candleMode": "incremental2",
            "auctionCodes": [],
            "realtime": {"codes": ["600000.SH"], "droppedCodes": []},
            "level2": {"codes": ["600000.SH"]},
        }

    provider = CloudSubscriptionProvider(
        planner=SubscriptionPlanner(max_codes=100),
        plan_fetcher=fetcher,
        monotonic=lambda: current[0],
        refresh_interval_seconds=30,
    )

    assert provider().codes == ("600000.SH",)
    current[0] = 10
    assert provider().codes == ("600000.SH",)
    current[0] = 30
    assert provider().codes == ("600000.SH",)

    assert calls == [0.0, 30]


def test_dropped_count_requires_rest_backfill():
    instance = collector()
    instance.handle_message({
        "type": "data", "data": {"droppedCount": 3, "items": [event()]}
    })
    assert instance.rest_backfill_requested is True
    assert instance.dropped_count == 3


def test_timestamp_regression_requires_rest_backfill():
    instance = collector()
    instance.handle_message({"type": "data", "data": {"items": [event()]}})
    instance.handle_message({
        "type": "data",
        "data": {"items": [event("43", timestamp=NOW - timedelta(seconds=1))]},
    })
    assert instance.rest_backfill_requested is True


def test_event_key_prefers_tick_then_sequence_then_hash():
    assert realtime_event_key({**event(), "sourceTickId": "abc"}) == "tick:abc"
    assert realtime_event_key(event()) == "seq:600000.SH:42"
    no_ids = event(); no_ids.pop("sequenceNo")
    assert len(realtime_event_key(no_ids)) == 64


def test_batch_flushes_at_100_events():
    instance = collector()
    instance.handle_message({
        "type": "data",
        "data": {"items": [event(str(index)) for index in range(100)]},
    })
    batch = instance.flush_if_due()
    assert batch is not None
    assert len(batch.items) == 100


def test_aged_batch_flushes_every_buffered_event():
    ticks = [0.0, 2.0, 2.0, 2.0]
    instance = collector(monotonic=lambda: ticks.pop(0) if ticks else 2.0)
    instance.handle_message({
        "type": "data",
        "data": {"items": [event(str(index)) for index in range(250)]},
    })
    instance.flush_if_due()
    assert [len(batch.items) for batch in instance.uploader.batches] == [100, 100, 50]
    assert instance.buffer == []


def test_dropped_count_is_attached_once_per_envelope():
    instance = collector()
    accepted = instance.handle_message({
        "type": "data", "data": {"droppedCount": 3, "items": [event("1"), event("2")]}
    })
    assert [item["droppedCount"] for item in accepted] == [3, 0]


def test_live_plugin_top_level_items_are_consumed() -> None:
    instance = collector()

    accepted = instance.handle_message(
        {"type": "data", "droppedCount": 0, "items": [event("live-1")]}
    )

    assert len(accepted) == 1
    assert accepted[0]["security"]["fullCode"] == "600000.SH"


def test_timestamp_watermark_is_per_security():
    instance = collector()
    later = event("1", timestamp=NOW)
    earlier_other = event("2", timestamp=NOW - timedelta(seconds=1))
    earlier_other["security"]["fullCode"] = "000001.SZ"
    instance.handle_message({"type": "data", "data": {"items": [later]}})
    instance.handle_message({"type": "data", "data": {"items": [earlier_other]}})
    assert instance.rest_backfill_requested is False


def test_malformed_data_and_dropped_count_are_protocol_errors():
    instance = collector()
    with pytest.raises(RealtimeProtocolError, match="data_invalid"):
        instance.handle_message({"type": "data", "data": []})
    with pytest.raises(RealtimeProtocolError, match="dropped_count_invalid"):
        instance.handle_message({
            "type": "data", "data": {"droppedCount": "bad", "items": []}
        })


def test_dropped_count_goes_to_first_valid_item():
    instance = collector()
    accepted = instance.handle_message({
        "type": "data",
        "data": {"droppedCount": 2, "items": [None, event("1")]},
    })
    assert accepted[0]["droppedCount"] == 2


def test_subscription_request_matches_plugin_protocol():
    instance = collector()
    plan = SubscriptionPlanner().plan(
        exits=["600000.SH"], positions=[], candidates=[]
    )
    request = instance.request(plan)
    assert request["action"] == "subscribe"
    assert request["kind"] == "realtime"
    assert request["market"] == "cn-a"
    assert request["capture"] is False
    assert "suspended" not in request["fields"]
    assert "limit_up" not in request["fields"]
    assert "limit_down" not in request["fields"]
    assert request["maxItems"] == 100
    assert request["waitTimeoutMs"] == 15_000
    assert request["heartbeatMs"] == 15_000


def test_empty_subscription_plan_emits_periodic_health_heartbeat():
    current = [0.0]
    instance = collector(monotonic=lambda: current[0])
    plan = SubscriptionPlanner().plan(exits=[], positions=[], candidates=[])

    assert asyncio.run(instance.maintain_idle_plan(plan, force=True)) is True
    assert len(instance.uploader.batches) == 1

    current[0] = 59.0
    assert asyncio.run(instance.maintain_idle_plan(plan)) is False
    assert len(instance.uploader.batches) == 1

    current[0] = 60.0
    assert asyncio.run(instance.maintain_idle_plan(plan)) is True
    assert len(instance.uploader.batches) == 2
    assert instance.uploader.batches[-1].items[0]["control"] == {
        "restBackfillCompleted": True,
        "codes": [],
    }


def test_rest_backfill_timeout_keeps_stream_degraded_for_retry() -> None:
    def timed_out(_codes):
        raise httpx.ReadTimeout("plugin snapshot timed out")

    instance = RealtimeCollector(
        base_url="http://127.0.0.1:17180",
        token="secret",
        collector_id="novae-windows-1",
        plugin_version="0.2.5",
        uploader=Uploader(),
        subscription_provider=lambda: SubscriptionPlanner().plan(
            exits=[], positions=[], candidates=["600000.SH"]
        ),
        rest_backfill=timed_out,
        clock=lambda: NOW,
        monotonic=lambda: 1.0,
    )
    plan = SubscriptionPlanner().plan(
        exits=[], positions=[], candidates=["600000.SH"]
    )
    instance.rest_backfill_requested = True

    assert asyncio.run(instance._perform_backfill(plan)) is False
    assert instance.rest_backfill_requested is True
    assert instance.uploader.batches[-1].items[0]["control"]["reason"] == (
        "rest_backfill_ReadTimeout"
    )
