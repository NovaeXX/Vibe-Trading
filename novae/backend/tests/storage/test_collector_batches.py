from datetime import datetime, timezone

import pytest

from novae_api.models.collector import CollectorBatch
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


def test_nonce_is_scoped_by_collector_and_expires(tmp_path) -> None:
    store = store_at(tmp_path)
    nonce = "0123456789abcdef0123456789abcdef"

    assert store.claim_nonce("collector-a", nonce, expires_at=NOW) is True
    assert store.claim_nonce("collector-a", nonce, expires_at=NOW) is False
    assert store.claim_nonce("collector-b", nonce, expires_at=NOW) is True
