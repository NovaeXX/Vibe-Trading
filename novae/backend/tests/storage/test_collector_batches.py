from datetime import datetime, timedelta, timezone
import json

import pytest

from novae_api.models.collector import CollectorBatch, CollectorDataset
from novae_api.storage.collector_batches import (
    CollectorBatchConflict,
    CollectorBatchStore,
)
from novae_api.storage.database import Database


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)
BATCH_ID = "12345678-1234-4234-8234-1234567890ab"


def batch_with_price(price: float) -> CollectorBatch:
    return CollectorBatch.model_validate(
        {
            "schemaVersion": 1,
            "batchId": BATCH_ID,
            "collectorId": "novae-windows-1",
            "dataset": "quote",
            "capturedAt": NOW.isoformat(),
            "pluginVersion": "0.2.5",
            "provenance": {
                "source": "tonghuasun_plugin",
                "sourceTimestamp": NOW.isoformat(),
                "receivedAt": NOW.isoformat(),
                "freshness": "fresh",
                "traceId": "trace-1",
            },
            "items": [{"fullCode": "SH.600000", "price": price}],
        }
    )


def store_at(tmp_path) -> CollectorBatchStore:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return CollectorBatchStore(database)


def test_insert_once_is_idempotent_for_identical_batch(tmp_path) -> None:
    store = store_at(tmp_path)
    batch = batch_with_price(10.5)

    first = store.insert_once(batch)
    second = store.insert_once(batch)

    assert first == batch
    assert second == batch
    assert store.get(BATCH_ID) == batch


def test_insert_once_rejects_same_id_with_different_payload(tmp_path) -> None:
    store = store_at(tmp_path)
    store.insert_once(batch_with_price(10.5))

    with pytest.raises(CollectorBatchConflict):
        store.insert_once(batch_with_price(10.6))


def test_insert_once_compares_exact_transport_bytes(tmp_path) -> None:
    store = store_at(tmp_path)
    batch = batch_with_price(10.5)
    document = batch.model_dump(mode="json", by_alias=True)
    compact = json.dumps(document, separators=(",", ":")).encode()
    pretty = json.dumps(document, indent=2).encode()

    store.insert_once(batch, payload_bytes=compact)

    with pytest.raises(CollectorBatchConflict):
        store.insert_once(batch, payload_bytes=pretty)


def test_nonce_is_scoped_by_collector_and_expires(tmp_path) -> None:
    store = store_at(tmp_path)
    nonce = "0123456789abcdef0123456789abcdef"

    assert store.claim_nonce("collector-a", nonce, expires_at=NOW) is True
    assert store.claim_nonce("collector-a", nonce, expires_at=NOW) is False
    assert store.claim_nonce("collector-b", nonce, expires_at=NOW) is True


def test_expired_nonce_is_removed_before_a_new_claim(tmp_path) -> None:
    store = store_at(tmp_path)
    nonce = "0123456789abcdef0123456789abcdef"
    store.claim_nonce(
        "collector-a", nonce, expires_at=NOW - timedelta(seconds=1)
    )

    assert store.claim_nonce(
        "collector-a",
        nonce,
        expires_at=NOW + timedelta(seconds=300),
        now=NOW,
    ) is True


def test_latest_returns_newest_batch_for_only_the_requested_dataset(tmp_path) -> None:
    store = store_at(tmp_path)
    older = batch_with_price(10.5)
    newer = older.model_copy(
        update={
            "batch_id": "abcdefab-1234-4234-8234-1234567890ab",
            "captured_at": NOW + timedelta(seconds=1),
            "items": [{"fullCode": "SH.600000", "price": 10.6}],
        }
    )
    candle = older.model_copy(
        update={
            "batch_id": "fedcbafe-1234-4234-8234-1234567890ab",
            "dataset": CollectorDataset.CANDLE,
            "captured_at": NOW + timedelta(seconds=2),
        }
    )
    store.insert_once(older)
    store.insert_once(newer)
    store.insert_once(candle)

    assert store.latest(CollectorDataset.QUOTE) == newer
    assert store.latest(CollectorDataset.CANDLE) == candle
    assert store.latest(CollectorDataset.AUCTION) is None


def test_recent_preserves_separate_batches_in_newest_first_order(tmp_path) -> None:
    store = store_at(tmp_path)
    older = batch_with_price(10.5)
    newer = older.model_copy(
        update={
            "batch_id": "abcdefab-1234-4234-8234-1234567890ab",
            "captured_at": NOW + timedelta(seconds=1),
            "items": [{"fullCode": "SZ.000001", "price": 11.0}],
        }
    )
    store.insert_once(older)
    store.insert_once(newer)

    assert store.recent(CollectorDataset.QUOTE) == [newer, older]


def test_scoped_batch_queries_do_not_depend_on_a_global_scan_limit(tmp_path) -> None:
    store = store_at(tmp_path)
    quote_batch = batch_with_price(10.5).model_copy(update={"items": [{
        "security": {"fullCode": "600000.SH"}, "values": {"latest": 10.5}
    }]})
    wencai_batch = quote_batch.model_copy(update={
        "batch_id": "abcdefab-1234-4234-8234-1234567890ab",
        "dataset": CollectorDataset.WENCAI,
        "items": [{"queryText": "昨日涨停", "resultMeta": {"empty": True}}],
    })
    store.insert_once(quote_batch)
    store.insert_once(wencai_batch)

    assert store.recent_for_symbol(
        CollectorDataset.QUOTE, "600000.SH"
    ) == [quote_batch]
    assert store.recent_for_symbol(CollectorDataset.QUOTE, "000001.SZ") == []
    assert store.recent_for_symbols(
        CollectorDataset.QUOTE, ["600000.SH", "000001.SZ"]
    ) == [quote_batch]
    assert store.recent_for_query("昨日涨停") == [wencai_batch]
    assert store.for_query_date("昨日涨停", NOW.date()) == [wencai_batch]


def test_bulk_symbol_limit_is_applied_per_symbol(tmp_path) -> None:
    store = store_at(tmp_path)
    cold = batch_with_price(9.8).model_copy(update={
        "batch_id": "11111111-1111-4111-8111-111111111111",
        "captured_at": NOW - timedelta(seconds=1),
        "items": [{
            "security": {"fullCode": "000001.SZ"},
            "values": {"latest": 9.8},
        }],
    })
    hot = batch_with_price(10.5).model_copy(update={
        "batch_id": "22222222-2222-4222-8222-222222222222",
        "items": [{
            "security": {"fullCode": "600000.SH"},
            "values": {"latest": 10.5},
        }],
    })
    store.insert_once(cold)
    store.insert_once(hot)

    result = store.recent_for_symbols(
        CollectorDataset.QUOTE, ["600000.SH", "000001.SZ"], limit=1
    )

    assert {batch.batch_id for batch in result} == {
        hot.batch_id,
        cold.batch_id,
    }
