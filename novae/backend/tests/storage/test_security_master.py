from datetime import datetime, timezone

import pytest

from novae_api.models.universe import SecurityMasterSnapshot, StockMaster
from novae_api.storage.database import Database
from novae_api.storage.security_master import (
    IncompleteCatalogError,
    SecurityMasterStore,
    security_master_content_hash,
)


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)


def stock(code: str, exchange: str, *, host_market: str) -> StockMaster:
    return StockMaster(
        code=code,
        exchange=exchange,
        name=f"股票{code}",
        board="main",
        kind="equity",
        host_market_code=host_market,
    )


def snapshot(
    snapshot_id: str,
    records: list[StockMaster],
    *,
    complete: bool = True,
    content_hash: str | None = None,
) -> SecurityMasterSnapshot:
    return SecurityMasterSnapshot(
        snapshot_id=snapshot_id,
        captured_at=NOW,
        source="tonghuasun_plugin",
        plugin_version="0.2.5",
        complete=complete,
        partition_report={"USHA": {"complete": complete}},
        record_count=len(records),
        content_sha256=content_hash or security_master_content_hash(records),
        records=records,
    )


def store_at(tmp_path) -> SecurityMasterStore:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return SecurityMasterStore(database)


def test_incomplete_snapshot_does_not_replace_last_complete(tmp_path) -> None:
    store = store_at(tmp_path)
    first = snapshot(
        "12345678-1234-4234-8234-1234567890ab",
        [stock("600000", "SH", host_market="USHA")],
    )
    store.publish_complete(first)

    with pytest.raises(IncompleteCatalogError):
        store.publish_complete(
            snapshot(
                "87654321-4321-4321-8321-ba0987654321",
                [stock("000001", "SZ", host_market="USZA")],
                complete=False,
            )
        )

    assert store.current().snapshot_id == first.snapshot_id


def test_content_hash_and_count_are_validated_before_atomic_publish(tmp_path) -> None:
    store = store_at(tmp_path)
    invalid = snapshot(
        "12345678-1234-4234-8234-1234567890ab",
        [stock("600000", "SH", host_market="USHA")],
        content_hash="0" * 64,
    )

    with pytest.raises(IncompleteCatalogError, match="hash"):
        store.publish_complete(invalid)

    assert store.current_or_none() is None


def test_published_snapshot_round_trips_host_market_identity(tmp_path) -> None:
    store = store_at(tmp_path)
    expected = snapshot(
        "12345678-1234-4234-8234-1234567890ab",
        [
            stock("600000", "SH", host_market="USHA"),
            stock("000001", "SZ", host_market="USZA"),
        ],
    )

    store.publish_complete(expected)
    actual = store.current()

    assert actual.records == expected.records
    assert actual.published_at is not None
