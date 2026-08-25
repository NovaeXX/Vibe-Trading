from collections.abc import Callable
import hashlib
import json
import re

from novae_api.models.collector import CollectorBatch, CollectorDataset
from novae_api.models.universe import SecurityMasterSnapshot, StockMaster
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderResult
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.security_master import (
    IncompleteCatalogError,
    SecurityMasterStore,
    security_master_content_hash,
)


REQUIRED_PARTITIONS = {"USHA", "USZA", "USTA", "USTM"}
_FULL_CODE = re.compile(r"^(\d{6})\.(SH|SZ|BJ)$")


class CatalogRecordError(IncompleteCatalogError):
    pass


def _raw_content_hash(items: list[dict]) -> str:
    payload = json.dumps(
        items,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _map_record(item: dict) -> StockMaster:
    security = item.get("security")
    if not isinstance(security, dict):
        raise CatalogRecordError("missing_security")
    full_code = str(security.get("fullCode") or "")
    match = _FULL_CODE.fullmatch(full_code)
    if match is None:
        raise CatalogRecordError("invalid_full_code")
    name = str(security.get("name") or "").strip()
    host_market_code = str(security.get("hostMarketCode") or "").strip()
    if not name or not host_market_code:
        raise CatalogRecordError("missing_security_identity")
    symbol = normalize_symbol(full_code)
    if symbol.code != match.group(1) or symbol.exchange.value != match.group(2):
        raise CatalogRecordError("exchange_mismatch")
    return StockMaster(
        code=symbol.code,
        exchange=symbol.exchange.value,
        name=name,
        board=symbol.board.value,
        kind=symbol.kind.value,
        host_market_code=host_market_code,
    )


class SecurityMasterService:
    def __init__(
        self,
        store: SecurityMasterStore,
        batch_store: CollectorBatchStore,
        fallback_reconciler: Callable[[list[StockMaster]], bool] | None = None,
    ) -> None:
        self.store = store
        self.batch_store = batch_store
        self.fallback_reconciler = fallback_reconciler

    def accept(self, batch: CollectorBatch) -> SecurityMasterSnapshot | None:
        if batch.dataset is not CollectorDataset.SECURITY_MASTER or batch.group_id is None:
            raise IncompleteCatalogError("batch is not a security master part")
        self.batch_store.insert_once(batch)
        parts = self.batch_store.list_group(batch.group_id)
        expected_count = batch.part_count
        if any(part.part_count != expected_count for part in parts):
            raise IncompleteCatalogError("catalog group has inconsistent part counts")
        by_index = {part.part_index: part for part in parts}
        if len(by_index) != len(parts):
            raise IncompleteCatalogError("catalog group has duplicate part indexes")
        if set(by_index) != set(range(expected_count)):
            return None
        ordered = [by_index[index] for index in range(expected_count)]

        hashes = {part.content_sha256 for part in ordered}
        reports = {
            json.dumps(part.partition_report, ensure_ascii=False, sort_keys=True)
            for part in ordered
        }
        versions = {part.plugin_version for part in ordered}
        if len(hashes) != 1 or None in hashes:
            raise IncompleteCatalogError("catalog group content hashes disagree")
        if len(reports) != 1 or len(versions) != 1:
            raise IncompleteCatalogError("catalog group metadata disagrees")

        items = [item for part in ordered for item in part.items]
        expected_hash = next(iter(hashes))
        if _raw_content_hash(items) != expected_hash:
            raise IncompleteCatalogError("catalog group content hash mismatch")
        partition_report = ordered[0].partition_report or {}
        if not REQUIRED_PARTITIONS <= set(partition_report):
            raise IncompleteCatalogError("catalog partition report is incomplete")
        for partition in REQUIRED_PARTITIONS:
            report = partition_report.get(partition) or {}
            if report.get("complete") is not True or report.get("errors"):
                raise IncompleteCatalogError("catalog partition did not complete")

        partition_counts = {partition: 0 for partition in REQUIRED_PARTITIONS}
        for part in ordered:
            if part.partition not in partition_counts:
                raise IncompleteCatalogError("catalog batch has an unknown partition")
            partition_counts[part.partition] += len(part.items)
        for partition, count in partition_counts.items():
            if int(partition_report[partition].get("recordCount", -1)) != count:
                raise IncompleteCatalogError("catalog partition record count mismatch")

        records_by_code: dict[str, StockMaster] = {}
        for item in items:
            record = _map_record(item)
            if record.qualified in records_by_code:
                raise CatalogRecordError("duplicate_full_code")
            records_by_code[record.qualified] = record
        records = sorted(records_by_code.values(), key=lambda item: item.qualified)
        snapshot = SecurityMasterSnapshot(
            snapshot_id=batch.group_id,
            captured_at=max(part.captured_at for part in ordered),
            source="tonghuasun_plugin",
            plugin_version=next(iter(versions)),
            complete=True,
            partition_report=partition_report,
            record_count=len(records),
            content_sha256=security_master_content_hash(records),
            records=records,
        )
        return self.store.publish_complete(snapshot)

    def group_state(self, group_id: str) -> str:
        current = self.store.current_or_none()
        if current is not None and current.snapshot_id == group_id:
            return "published"
        parts = self.batch_store.list_group(group_id)
        if not parts:
            return "unknown"
        expected = parts[0].part_count
        return "ready" if len({part.part_index for part in parts}) == expected else "waiting_for_parts"

    def verification_state(self) -> str:
        snapshots = self.store.list_recent(2)
        if len(snapshots) < 2:
            return "pending"
        current, previous = snapshots
        if current.content_sha256 == previous.content_sha256:
            stable = True
        else:
            previous_count = max(previous.record_count, 1)
            drift = abs(current.record_count - previous.record_count) / previous_count
            previous_exchanges = {record.exchange for record in previous.records}
            current_exchanges = {record.exchange for record in current.records}
            stable = drift <= 0.005 and previous_exchanges <= current_exchanges
        if stable and self.fallback_reconciler is not None:
            try:
                if self.fallback_reconciler(current.records):
                    return "verified"
            except Exception:
                return "pending"
        return "pending"

    def current_or_none(self) -> ProviderResult[list[StockMaster]] | None:
        snapshot = self.store.current_or_none()
        if snapshot is None:
            return None
        warnings = (
            ("security master verification pending",)
            if self.verification_state() != "verified"
            else ()
        )
        return ProviderResult(
            source=snapshot.source,
            as_of=snapshot.captured_at,
            data=snapshot.records,
            warnings=warnings,
        )

    def current(self) -> ProviderResult[list[StockMaster]]:
        result = self.current_or_none()
        if result is None:
            raise LookupError("no complete security master is available")
        return result
