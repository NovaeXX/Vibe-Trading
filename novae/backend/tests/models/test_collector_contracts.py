from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from novae_api.models.collector import CollectorBatch, CollectorDataset


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)
BATCH_ID = "12345678-1234-4234-8234-1234567890ab"
GROUP_ID = "87654321-4321-4321-8321-ba0987654321"


def valid_batch(**overrides):
    payload = {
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
            "fallbackUsed": False,
            "traceId": "trace-1",
        },
        "items": [{"fullCode": "SH.600000", "price": 10.5}],
    }
    payload.update(overrides)
    return payload


def test_collector_batch_uses_bounded_versioned_contract() -> None:
    batch = CollectorBatch.model_validate(valid_batch())

    assert batch.dataset is CollectorDataset.QUOTE
    assert batch.batch_id == BATCH_ID
    assert batch.part_index == 0
    assert batch.part_count == 1


def test_collector_batch_never_accepts_plugin_token() -> None:
    with pytest.raises(ValidationError, match="pluginToken"):
        CollectorBatch.model_validate(
            {**valid_batch(), "pluginToken": "must-never-leave-windows"}
        )


def test_collector_batch_rejects_out_of_range_part_index() -> None:
    with pytest.raises(ValidationError, match="partIndex"):
        CollectorBatch.model_validate(valid_batch(partIndex=2, partCount=2))


def test_security_master_requires_group_partition_and_integrity_metadata() -> None:
    with pytest.raises(ValidationError):
        CollectorBatch.model_validate(valid_batch(dataset="security_master"))

    batch = CollectorBatch.model_validate(
        valid_batch(
            dataset="security_master",
            groupId=GROUP_ID,
            partition="USHA",
            contentSha256="0" * 64,
            partitionReport={"USHA": {"complete": True}},
        )
    )

    assert batch.group_id == GROUP_ID
    assert batch.partition == "USHA"


def test_collector_timestamps_must_include_timezone() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        CollectorBatch.model_validate(valid_batch(capturedAt="2026-08-25T01:30:00"))
