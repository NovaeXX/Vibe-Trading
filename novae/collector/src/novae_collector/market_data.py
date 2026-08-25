from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from novae_collector.models import CollectorBatch, SourceProvenance


SNAPSHOT_FIELDS = (
    "full_code", "security_name", "latest", "prev_close", "open", "high",
    "low", "transaction_volume", "transaction_amount", "date_time",
)
CANDLE_FIELDS = ("open", "high", "low", "close", "volume", "amount")
AUCTION_FIELDS = (
    "indicative_price", "matched_volume", "unmatched_bid_volume",
    "unmatched_ask_volume", "date_time",
)


def _utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _aware_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            numeric = float(raw)
        except ValueError:
            numeric = None
        if numeric is not None and 1_000_000_000 <= numeric < 100_000_000_000_000:
            if numeric > 100_000_000_000:
                numeric /= 1000
            try:
                return datetime.fromtimestamp(numeric, tz=timezone.utc)
            except (OverflowError, OSError, ValueError):
                return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _item_timestamp(item: dict[str, Any]) -> datetime | None:
    values = item.get("values")
    values = values if isinstance(values, dict) else {}
    for candidate in (
        item.get("timestampUtc"), values.get("date_time"), values.get("timestamp")
    ):
        parsed = _aware_timestamp(candidate)
        if parsed is not None:
            return parsed
    return None


class MarketDataCollector:
    """Collect plugin market datasets into the signed NOVAE batch contract."""

    def __init__(
        self,
        client,
        *,
        collector_id: str,
        plugin_version: str,
        clock: Callable[[], datetime],
    ) -> None:
        self._client = client
        self._collector_id = collector_id
        self._plugin_version = plugin_version
        self._clock = clock

    def _batch(
        self,
        dataset: str,
        response,
        raw_items: Sequence[dict[str, Any]],
        *,
        received_at: datetime,
    ) -> CollectorBatch:
        items: list[dict[str, Any]] = []
        for raw in raw_items:
            item = dict(raw)
            source_timestamp = _item_timestamp(item)
            item["provenance"] = {
                "sourceTimestamp": _utc_text(source_timestamp or received_at),
                "receivedAt": _utc_text(received_at),
                "freshness": "fresh" if source_timestamp is not None else "unknown",
                "traceId": response.trace_id,
                "pluginVersion": self._plugin_version,
            }
            items.append(item)
        return CollectorBatch(
            batchId=str(uuid4()),
            collectorId=self._collector_id,
            dataset=dataset,
            capturedAt=received_at,
            pluginVersion=self._plugin_version,
            provenance=SourceProvenance(
                source="tonghuasun_plugin",
                sourceTimestamp=received_at,
                receivedAt=received_at,
                freshness="fresh",
                traceId=response.trace_id,
            ),
            items=items,
        )

    @staticmethod
    def _dynamic_items(
        data: dict[str, Any], *, verify_counts: bool = False
    ) -> list[dict[str, Any]]:
        raw = data.get("items")
        if not isinstance(raw, list):
            raise RuntimeError("plugin response items must be a list")
        if any(not isinstance(item, dict) for item in raw):
            raise RuntimeError("plugin response contains an invalid item")
        if verify_counts:
            returned_count = data.get("returnedCount")
            total_count = data.get("totalCount")
            if (
                not isinstance(returned_count, int)
                or not isinstance(total_count, int)
                or returned_count != len(raw)
                or total_count < returned_count
            ):
                raise RuntimeError("plugin response result counts are inconsistent")
            if bool(data.get("hasMore")) or total_count > returned_count:
                raise RuntimeError("plugin response is a partial page")
        return list(raw)

    def collect_snapshot(self, codes: Sequence[str]) -> CollectorBatch:
        """Collect a realtime quote snapshot for explicit full codes."""
        response = self._client.request(
            "/api/v2/quotes/snapshot",
            {"market": 1, "codes": list(codes), "fields": list(SNAPSHOT_FIELDS)},
        )
        received_at = self._clock()
        return self._batch(
            "quote", response, self._dynamic_items(response.data),
            received_at=received_at,
        )

    def collect_daily_candles(self, code: str, *, limit: int = 260) -> CollectorBatch:
        """Collect and flatten daily candles while retaining security identity."""
        response = self._client.request(
            "/api/v2/quotes/candle",
            {
                "period": 7,
                "market": 1,
                "security": {"market": 1, "fullCode": code},
                "codes": [code],
                "limit": limit,
                "fields": list(CANDLE_FIELDS),
            },
        )
        received_at = self._clock()
        items: list[dict[str, Any]] = []
        for series in self._dynamic_items(response.data):
            security = series.get("security")
            security = security if isinstance(security, dict) else {}
            for point in series.get("points") or []:
                if isinstance(point, dict):
                    items.append({
                        "security": security,
                        "timestampUtc": point.get("timestampUtc"),
                        "values": point.get("values") or {},
                    })
        return self._batch("candle", response, items, received_at=received_at)

    def collect_wencai(self, query_text: str) -> CollectorBatch:
        """Collect one immutable Wencai query result."""
        response = self._client.request(
            "/api/v2/wencai/query", {"queryText": query_text}
        )
        received_at = self._clock()
        items = self._dynamic_items(response.data, verify_counts=True)
        if not items:
            items = [{"queryText": query_text, "resultMeta": {"empty": True}}]
        for item in items:
            item["queryText"] = query_text
            if _item_timestamp(item) is None:
                item["timestampUtc"] = _utc_text(received_at)
            item["timestampKind"] = "query_response"
        return self._batch("wencai", response, items, received_at=received_at)

    def collect_auction(self, codes: Sequence[str]) -> CollectorBatch:
        """Collect plugin-exclusive call-auction fields without synthesis."""
        response = self._client.request(
            "/api/v2/auction/call",
            {"market": 1, "codes": list(codes), "fields": list(AUCTION_FIELDS)},
        )
        received_at = self._clock()
        items: list[dict[str, Any]] = []
        for item in self._dynamic_items(response.data):
            security = item.get("security")
            security = security if isinstance(security, dict) else {}
            envelope = item.get("values")
            envelope = envelope if isinstance(envelope, dict) else {}
            rows = envelope.get("rows")
            if not isinstance(rows, list):
                items.append(item)
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                values = dict(row)
                values["phase"] = envelope.get("phase")
                values["tradeDate"] = envelope.get("tradeDate")
                items.append({
                    "security": security,
                    "timestampUtc": row.get("date_time"),
                    "values": values,
                })
        items.sort(
            key=lambda item: _item_timestamp(item)
            or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        return self._batch(
            "auction", response, items, received_at=received_at
        )
