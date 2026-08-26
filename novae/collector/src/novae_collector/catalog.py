from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from typing import Any
from uuid import uuid4

from novae_collector.models import CollectorBatch, SourceProvenance


CATALOG_PARTITIONS = ("USHA", "USZA", "USTA", "USTM")
INVESTABLE_PARTITIONS = {"USHA", "USZA", "USTM"}
NAME_FIELDS = ("full_code", "security_name")


@dataclass(frozen=True, slots=True)
class CatalogPage:
    items: list[dict[str, Any]]
    has_more: bool
    next_cursor: str
    trace_id: str


@dataclass(frozen=True, slots=True)
class CatalogPartitionResult:
    partition: str
    complete: bool
    records: list[dict[str, Any]]
    errors: tuple[str, ...]
    trace_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CatalogSyncResult:
    complete: bool
    partitions: dict[str, CatalogPartitionResult]

    @property
    def records(self) -> list[dict[str, Any]]:
        return [
            record
            for partition in CATALOG_PARTITIONS
            for record in self.partitions[partition].records
        ]


def catalog_content_hash(records: list[dict[str, Any]]) -> str:
    payload = json.dumps(
        records,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _security(item: dict[str, Any]) -> dict[str, Any]:
    security = item.get("security")
    return security if isinstance(security, dict) else {}


def _record_key(item: dict[str, Any]) -> str:
    return str(_security(item).get("fullCode") or "")


def _record_identity(item: dict[str, Any]) -> tuple[str, str, str, str]:
    security = _security(item)
    return (
        str(security.get("fullCode") or ""),
        str(security.get("code") or ""),
        str(security.get("hostMarketCode") or ""),
        str(security.get("name") or ""),
    )


def _fingerprint(items: list[dict[str, Any]]) -> str:
    identities = sorted(
        f"{_security(item).get('fullCode', '')}|{_security(item).get('hostMarketCode', '')}"
        for item in items
    )
    return hashlib.sha256("\n".join(identities).encode("utf-8")).hexdigest()


class CatalogCollector:
    def __init__(self, client, *, page_size: int = 200, max_pages: int = 50) -> None:
        if page_size < 1 or max_pages < 1:
            raise ValueError("page_size and max_pages must be positive")
        self._client = client
        self._page_size = page_size
        self._max_pages = max_pages

    def _fetch(self, partition: str, *, offset: int) -> CatalogPage:
        response = self._client.request(
            "/api/v2/markets/catalog",
            {
                "market": 1,
                "hostMarketCode": partition,
                "offset": offset,
                "limit": self._page_size,
            },
        )
        data = response.data
        raw_items = data.get("items") or []
        if not isinstance(raw_items, list):
            raw_items = []
        return CatalogPage(
            items=[item for item in raw_items if isinstance(item, dict)],
            has_more=bool(data.get("hasMore", False)),
            next_cursor=str(data.get("nextCursor") or ""),
            trace_id=response.trace_id,
        )

    @staticmethod
    def _merge(
        records: dict[str, dict[str, Any]], items: list[dict[str, Any]]
    ) -> str | None:
        for item in items:
            key = _record_key(item)
            if not key:
                return "missing_full_code"
            existing = records.get(key)
            if existing is not None and _record_identity(existing) != _record_identity(item):
                return "conflicting_duplicate"
            records.setdefault(key, item)
        return None

    def _complete_partition(
        self,
        partition: str,
        records: dict[str, dict[str, Any]],
        trace_ids: list[str],
    ) -> CatalogPartitionResult:
        if partition not in INVESTABLE_PARTITIONS:
            return CatalogPartitionResult(partition, True, [], (), tuple(trace_ids))

        missing_codes = [
            code
            for code, item in records.items()
            if not str(_security(item).get("name") or "").strip()
        ]
        names: dict[str, str] = {}
        for start in range(0, len(missing_codes), 200):
            response = self._client.request(
                "/api/v2/quotes/snapshot",
                {
                    "market": 1,
                    "codes": missing_codes[start : start + 200],
                    "fields": list(NAME_FIELDS),
                },
            )
            trace_ids.append(response.trace_id)
            for item in response.data.get("items") or []:
                if not isinstance(item, dict):
                    continue
                values = item.get("values")
                values = values if isinstance(values, dict) else {}
                code = str(_security(item).get("fullCode") or values.get("full_code") or "")
                name = str(values.get("security_name") or _security(item).get("name") or "").strip()
                if code and name:
                    names[code] = name

        if any(code not in names for code in missing_codes):
            return CatalogPartitionResult(
                partition,
                False,
                list(records.values()),
                ("missing_security_name",),
                tuple(trace_ids),
            )
        enriched: list[dict[str, Any]] = []
        for code, item in records.items():
            if code not in names:
                enriched.append(item)
                continue
            normalized = dict(item)
            security = dict(_security(item))
            security["name"] = names[code]
            normalized["security"] = security
            if not str(normalized.get("title") or "").strip():
                normalized["title"] = names[code]
            enriched.append(normalized)
        return CatalogPartitionResult(partition, True, enriched, (), tuple(trace_ids))

    def collect_partition(self, partition: str) -> CatalogPartitionResult:
        records: dict[str, dict[str, Any]] = {}
        fingerprints: set[str] = set()
        first_page_fingerprint: str | None = None
        trace_ids: list[str] = []
        offset = 0

        for _ in range(self._max_pages):
            page = self._fetch(partition, offset=offset)
            trace_ids.append(page.trace_id)
            fingerprint = _fingerprint(page.items)
            if fingerprint in fingerprints:
                return CatalogPartitionResult(
                    partition, False, list(records.values()), ("repeated_page",), tuple(trace_ids)
                )
            if first_page_fingerprint is None:
                first_page_fingerprint = fingerprint
            fingerprints.add(fingerprint)
            if not page.items:
                return CatalogPartitionResult(
                    partition, False, list(records.values()), ("empty_page_before_terminal",), tuple(trace_ids)
                )
            if page.next_cursor.isdecimal() and int(page.next_cursor) <= offset:
                return CatalogPartitionResult(
                    partition, False, list(records.values()), ("offset_regression",), tuple(trace_ids)
                )
            conflict = self._merge(records, page.items)
            if conflict is not None:
                return CatalogPartitionResult(
                    partition, False, list(records.values()), (conflict,), tuple(trace_ids)
                )

            offset += self._page_size
            if len(page.items) >= self._page_size:
                continue

            verification = self._fetch(partition, offset=offset)
            trace_ids.append(verification.trace_id)
            verification_fingerprint = _fingerprint(verification.items)
            if verification_fingerprint in fingerprints:
                if (
                    verification_fingerprint == first_page_fingerprint
                    and len(fingerprints) > 1
                    and len(verification.items) == self._page_size
                ):
                    return self._complete_partition(partition, records, trace_ids)
                return CatalogPartitionResult(
                    partition, False, list(records.values()), ("repeated_page",), tuple(trace_ids)
                )
            if not verification.items:
                return self._complete_partition(partition, records, trace_ids)
            verification_conflict = self._merge(records, verification.items)
            error = verification_conflict or "verification_returned_new_records"
            return CatalogPartitionResult(
                partition, False, list(records.values()), (error,), tuple(trace_ids)
            )

        return CatalogPartitionResult(
            partition, False, list(records.values()), ("page_limit_exceeded",), tuple(trace_ids)
        )

    def collect_all(self) -> CatalogSyncResult:
        partitions = {
            partition: self.collect_partition(partition)
            for partition in CATALOG_PARTITIONS
        }
        return CatalogSyncResult(
            complete=all(result.complete for result in partitions.values()),
            partitions=partitions,
        )

    def build_batches(
        self,
        result: CatalogSyncResult,
        *,
        collector_id: str,
        plugin_version: str,
        captured_at: datetime,
        max_batch_items: int = 5000,
    ) -> list[CollectorBatch]:
        if not result.complete:
            raise ValueError("cannot build batches from an incomplete catalog")
        if max_batch_items < 1 or max_batch_items > 5000:
            raise ValueError("max_batch_items must be between 1 and 5000")

        grouped_chunks: list[tuple[str, list[dict[str, Any]]]] = []
        for partition in CATALOG_PARTITIONS:
            records = result.partitions[partition].records
            chunks = [
                records[index : index + max_batch_items]
                for index in range(0, len(records), max_batch_items)
            ] or [[]]
            grouped_chunks.extend((partition, chunk) for chunk in chunks)

        group_id = str(uuid4())
        content_sha256 = catalog_content_hash(result.records)
        partition_report = {
            name: {
                "complete": partition.complete,
                "recordCount": len(partition.records),
                "errors": list(partition.errors),
                "traceIds": list(partition.trace_ids),
            }
            for name, partition in result.partitions.items()
        }
        part_count = len(grouped_chunks)
        batches = []
        for part_index, (partition, items) in enumerate(grouped_chunks):
            trace_ids = result.partitions[partition].trace_ids
            trace_id = trace_ids[-1] if trace_ids else f"catalog-{partition}"
            batches.append(
                CollectorBatch(
                    batchId=str(uuid4()),
                    collectorId=collector_id,
                    dataset="security_master",
                    capturedAt=captured_at,
                    pluginVersion=plugin_version,
                    groupId=group_id,
                    partition=partition,
                    partIndex=part_index,
                    partCount=part_count,
                    contentSha256=content_sha256,
                    partitionReport=partition_report,
                    provenance=SourceProvenance(
                        source="tonghuasun_plugin",
                        sourceTimestamp=captured_at,
                        receivedAt=captured_at,
                        freshness="fresh",
                        traceId=trace_id,
                    ),
                    items=items,
                )
            )
        return batches
