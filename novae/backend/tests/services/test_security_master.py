from datetime import datetime, timezone
import hashlib
import json

import pytest

from novae_api.models.collector import CollectorBatch
from novae_api.services.security_master import (
    CatalogRecordError,
    SecurityMasterService,
)
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.database import Database
from novae_api.storage.security_master import SecurityMasterStore


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)
GROUP_ID = "12345678-1234-4234-8234-1234567890ab"
PARTITION_REPORT = {
    "USHA": {"complete": True, "recordCount": 1, "errors": []},
    "USZA": {"complete": True, "recordCount": 1, "errors": []},
    "USTA": {"complete": True, "recordCount": 0, "errors": []},
    "USTM": {"complete": True, "recordCount": 0, "errors": []},
}


def item(full_code: str, host_market: str, name: str) -> dict:
    code = full_code.split(".")[0]
    return {
        "security": {
            "market": 1,
            "code": code,
            "fullCode": full_code,
            "hostMarketCode": host_market,
            "hostFullCode": f"{host_market}{code}",
            "name": name,
        },
        "values": {},
    }


def raw_hash(items: list[dict]) -> str:
    payload = json.dumps(
        items, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def batch(
    *,
    group_id: str = GROUP_ID,
    part_index: int,
    part_count: int,
    partition: str,
    items: list[dict],
    content_hash: str,
) -> CollectorBatch:
    partition_report = json.loads(json.dumps(PARTITION_REPORT))
    if part_count == 1:
        for name in partition_report:
            partition_report[name]["recordCount"] = (
                len(items) if name == partition else 0
            )
    return CollectorBatch.model_validate(
        {
            "batchId": f"{group_id[:-2]}{part_index:02d}",
            "collectorId": "novae-windows-1",
            "dataset": "security_master",
            "capturedAt": NOW.isoformat(),
            "pluginVersion": "0.2.5",
            "groupId": group_id,
            "partition": partition,
            "partIndex": part_index,
            "partCount": part_count,
            "contentSha256": content_hash,
            "partitionReport": partition_report,
            "provenance": {
                "source": "tonghuasun_plugin",
                "sourceTimestamp": NOW.isoformat(),
                "receivedAt": NOW.isoformat(),
                "freshness": "fresh",
                "traceId": f"trace-{part_index}",
            },
            "items": items,
        }
    )


def service_at(tmp_path) -> SecurityMasterService:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return SecurityMasterService(
        SecurityMasterStore(database), CollectorBatchStore(database)
    )


def test_missing_catalog_batch_part_never_publishes(tmp_path) -> None:
    service = service_at(tmp_path)
    records = [item("600000.SH", "USHA", "浦发银行"), item("000001.SZ", "USZA", "平安银行")]
    combined_hash = raw_hash(records)

    service.accept(
        batch(
            part_index=0,
            part_count=2,
            partition="USHA",
            items=records[:1],
            content_hash=combined_hash,
        )
    )

    assert service.current_or_none() is None
    assert service.group_state(GROUP_ID) == "waiting_for_parts"


def test_complete_group_publishes_using_full_code_suffix(tmp_path) -> None:
    service = service_at(tmp_path)
    records = [item("600000.SH", "USHA", "浦发银行"), item("000001.SZ", "USZA", "平安银行")]
    combined_hash = raw_hash(records)
    for index, record in enumerate(records):
        service.accept(
            batch(
                part_index=index,
                part_count=2,
                partition=("USHA" if index == 0 else "USZA"),
                items=[record],
                content_hash=combined_hash,
            )
        )

    current = service.current()

    assert [stock.qualified for stock in current.data] == ["000001.SZ", "600000.SH"]
    assert [stock.host_market_code for stock in current.data] == ["USZA", "USHA"]
    assert service.group_state(GROUP_ID) == "published"
    assert service.verification_state() == "pending"


def test_invalid_full_code_never_replaces_previous_snapshot(tmp_path) -> None:
    service = service_at(tmp_path)
    valid = [item("600000.SH", "USHA", "浦发银行")]
    first_hash = raw_hash(valid)
    service.accept(
        batch(
            part_index=0,
            part_count=1,
            partition="USHA",
            items=valid,
            content_hash=first_hash,
        )
    )
    previous = service.current().data

    invalid = [item("600000.XX", "USHA", "错误证券")]
    with pytest.raises(CatalogRecordError, match="invalid_full_code"):
        service.accept(
            batch(
                group_id="87654321-4321-4321-8321-ba0987654321",
                part_index=0,
                part_count=1,
                partition="USHA",
                items=invalid,
                content_hash=raw_hash(invalid),
            )
        )

    assert service.current().data == previous


def test_two_equivalent_runs_remain_pending_without_fallback_reconciliation(tmp_path) -> None:
    service = service_at(tmp_path)
    records = [item("600000.SH", "USHA", "浦发银行")]
    content_hash = raw_hash(records)
    service.accept(
        batch(
            part_index=0,
            part_count=1,
            partition="USHA",
            items=records,
            content_hash=content_hash,
        )
    )
    service.accept(
        batch(
            group_id="87654321-4321-4321-8321-ba0987654321",
            part_index=0,
            part_count=1,
            partition="USHA",
            items=records,
            content_hash=content_hash,
        )
    )

    assert service.verification_state() == "pending"
    assert service.current().warnings == ("security master verification pending",)
