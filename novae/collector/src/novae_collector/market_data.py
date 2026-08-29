from collections.abc import Callable, Sequence
from datetime import date, datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from novae_collector.models import CollectorBatch, SourceProvenance


SNAPSHOT_FIELDS = (
    "full_code", "security_name", "latest", "prev_close", "open", "high",
    "low", "transaction_volume", "transaction_amount", "date_time",
)
CANDLE_FIELDS = ("open", "high", "low", "close", "volume", "amount")
CANDLE_PERIODS = frozenset(range(2, 10))
AUCTION_FIELDS = (
    "indicative_price", "matched_volume", "unmatched_bid_volume",
    "unmatched_ask_volume", "date_time",
)
LEVEL2_FIELDS = {
    "orders": (
        "orderNo", "orderId", "price", "volume", "amount", "time",
        "requestTime", "tradeTime", "side", "volclass", "buy_in",
    ),
    "cancels": (
        "price", "volume", "cancelTime", "requestTime", "orderNo",
        "orderId", "amount", "side", "raw_side", "volclass",
    ),
    "trades": (
        "full_code", "price", "volume", "amount", "transaction_volume",
        "transaction_amount", "date_time", "volclass", "raw_side", "side",
        "source_tick_id", "sequence_no",
    ),
}
LEVEL2_PATHS = {
    "orders": "/api/v2/level2/query",
    "cancels": "/api/v2/level2/cancel-query",
    "trades": "/api/v2/level2/trade-query",
}
Level2Mode = Literal["orders", "cancels", "trades"]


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
        item.get("timestampUtc"),
        item.get("publishedAt"),
        item.get("publishTime"),
        item.get("publish_time"),
        values.get("date_time"),
        values.get("publishedAt"),
        values.get("publishTime"),
        values.get("publish_time"),
        values.get("timestamp"),
        values.get("tradeTime"),
        values.get("cancelTime"),
        values.get("requestTime"),
        values.get("time"),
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

    @staticmethod
    def _with_security_identity(item: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(item)
        security = normalized.get("security")
        if isinstance(security, dict) and security.get("fullCode"):
            return normalized
        values = normalized.get("values")
        values = values if isinstance(values, dict) else {}
        full_code = str(
            normalized.get("fullCode")
            or normalized.get("full_code")
            or values.get("fullCode")
            or values.get("full_code")
            or ""
        ).strip().upper()
        if full_code:
            normalized["security"] = {"fullCode": full_code}
        return normalized

    def collect_classifications(
        self, codes: Sequence[str]
    ) -> tuple[CollectorBatch, CollectorBatch]:
        """Collect stock-to-block and stock-to-industry mappings."""
        batches = []
        for kind, path in (
            ("block", "/api/v2/blocks/security-names"),
            ("industry", "/api/v2/industries/names"),
        ):
            response = self._client.request(path, {"codes": list(codes)})
            received_at = self._clock()
            items = []
            for raw in self._dynamic_items(response.data):
                item = self._with_security_identity(raw)
                item["classificationKind"] = kind
                items.append(item)
            batches.append(self._batch(
                "classification", response, items, received_at=received_at
            ))
        return batches[0], batches[1]

    def collect_rankings(
        self, codes: Sequence[str] = (), *, limit: int = 100
    ) -> CollectorBatch:
        """Collect the plugin ranking feed without treating it as strategy output."""
        response = self._client.request(
            "/api/v2/rankings/query",
            {
                "codes": list(codes),
                "offset": 0,
                "limit": limit,
                "sortFieldValue": 0,
                "sortOrderValue": 0,
            },
        )
        received_at = self._clock()
        items = [
            self._with_security_identity(item)
            for item in self._dynamic_items(response.data)
        ]
        return self._batch("ranking", response, items, received_at=received_at)

    def collect_news(self, keyword: str, *, limit: int = 100) -> CollectorBatch:
        """Collect plugin newsflash rows for one explicit keyword."""
        normalized_keyword = keyword.strip()
        if not normalized_keyword:
            raise ValueError("news keyword cannot be empty")
        response = self._client.request(
            "/api/v2/news/query",
            {
                "businessType": "newsflash",
                "keyword": normalized_keyword,
                "limit": limit,
            },
        )
        received_at = self._clock()
        items = []
        for raw in self._dynamic_items(response.data):
            item = self._with_security_identity(raw)
            item["queryKeyword"] = normalized_keyword
            items.append(item)
        return self._batch("news", response, items, received_at=received_at)

    def collect_candles(
        self, code: str, *, period: int = 7, limit: int = 260
    ) -> CollectorBatch:
        """Collect and flatten one documented plugin candle period."""
        if period not in CANDLE_PERIODS:
            raise ValueError("candle period must be between 2 and 9")
        response = self._client.request(
            "/api/v2/quotes/candle",
            {
                "period": period,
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
                        "period": period,
                        "timestampUtc": point.get("timestampUtc"),
                        "values": point.get("values") or {},
                    })
        return self._batch("candle", response, items, received_at=received_at)

    def collect_daily_candles(self, code: str, *, limit: int = 260) -> CollectorBatch:
        """Compatibility wrapper for the plugin's period=7 daily candles."""
        return self.collect_candles(code, period=7, limit=limit)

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

    def collect_auction(
        self,
        codes: Sequence[str],
        *,
        trade_date: date | str | None = None,
    ) -> CollectorBatch:
        """Collect plugin-exclusive call-auction fields without synthesis."""
        normalized_date = (
            trade_date.isoformat() if isinstance(trade_date, date)
            else str(trade_date or "")
        )
        response = self._client.request(
            "/api/v2/auction/call",
            {
                "market": 1,
                "codes": list(codes),
                "tradeDate": normalized_date,
                "fields": list(AUCTION_FIELDS),
            },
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
            valid_rows = [row for row in rows if isinstance(row, dict)]
            if not valid_rows:
                continue
            row = max(
                valid_rows,
                key=lambda value: _item_timestamp({"values": value})
                or datetime.min.replace(tzinfo=timezone.utc),
            )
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

    def collect_level2(
        self,
        code: str,
        *,
        trade_date: date | str | None = None,
        limit: int = 1_000,
        start: str = "",
        modes: Sequence[Level2Mode] = ("orders", "cancels", "trades"),
    ) -> tuple[CollectorBatch, ...]:
        """Collect real orders, cancellations and trades for one priority symbol."""
        if not 1 <= limit <= 5_000:
            raise ValueError("Level2 limit must be between 1 and 5000")
        selected_modes = tuple(dict.fromkeys(modes))
        if not selected_modes or any(mode not in LEVEL2_PATHS for mode in selected_modes):
            raise ValueError("Level2 modes must contain orders, cancels or trades")
        normalized_date = (
            trade_date.isoformat() if isinstance(trade_date, date)
            else str(trade_date or "")
        )
        batches: list[CollectorBatch] = []
        for mode in selected_modes:
            response = self._client.request(
                LEVEL2_PATHS[mode],
                {
                    "security": {
                        "market": 1,
                        "code": code.split(".", 1)[0],
                        "fullCode": code,
                    },
                    "start": start,
                    "limit": limit,
                    "tradeDate": normalized_date,
                    "fields": list(LEVEL2_FIELDS[mode]),
                },
            )
            received_at = self._clock()
            items: list[dict[str, Any]] = []
            for raw in self._dynamic_items(response.data):
                item = dict(raw)
                security = item.get("security")
                if not isinstance(security, dict):
                    item["security"] = {
                        "market": 1,
                        "code": code.split(".", 1)[0],
                        "fullCode": code,
                    }
                item["level2Kind"] = mode
                item["partial"] = bool(response.data.get("hasMore"))
                items.append(item)
            batches.append(
                self._batch("level2", response, items, received_at=received_at)
            )
        return tuple(batches)

    def create_level2_subscription(
        self,
        codes: Sequence[str],
        *,
        ttl_seconds: int = 1_800,
    ) -> str:
        """Create the plugin's kind=5 Level2 order subscription."""
        normalized_codes = tuple(dict.fromkeys(
            str(code).strip().upper() for code in codes if str(code).strip()
        ))
        if not 1 <= len(normalized_codes) <= 100:
            raise ValueError("Level2 subscription requires 1 to 100 codes")
        if not 1 <= ttl_seconds <= 86_400:
            raise ValueError("Level2 subscription TTL must be between 1 and 86400")
        response = self._client.request(
            "/api/v2/subscriptions/create",
            {
                "kind": 5,
                "market": 1,
                "codes": list(normalized_codes),
                "fields": list(LEVEL2_FIELDS["orders"]),
                "capture": False,
                "ttlSeconds": ttl_seconds,
            },
        )
        subscription_id = str(response.data.get("subscriptionId") or "").strip()
        if not subscription_id or response.data.get("accepted") is False:
            raise RuntimeError("plugin rejected the Level2 subscription")
        return subscription_id

    def poll_level2_subscription(
        self,
        subscription_id: str,
        *,
        max_items: int = 100,
        wait_timeout_ms: int = 15_000,
    ) -> CollectorBatch | None:
        """Long-poll buffered Level2 orders and keep their plugin provenance."""
        if not subscription_id.strip():
            raise ValueError("subscription ID cannot be blank")
        response = self._client.request(
            "/api/v2/subscriptions/poll",
            {
                "subscriptionId": subscription_id,
                "maxItems": max_items,
                "waitTimeoutMs": wait_timeout_ms,
            },
        )
        received_at = self._clock()
        items: list[dict[str, Any]] = []
        for raw in self._dynamic_items(response.data):
            item = dict(raw)
            item["level2Kind"] = "orders"
            item["subscriptionId"] = subscription_id
            items.append(item)
        if not items:
            return None
        return self._batch("level2", response, items, received_at=received_at)

    def cancel_level2_subscription(self, subscription_id: str) -> None:
        if not subscription_id.strip():
            return
        self._client.request(
            "/api/v2/subscriptions/cancel",
            {"subscriptionId": subscription_id},
        )
