from datetime import datetime, timezone

import pytest

from novae_collector.market_data import LEVEL2_FIELDS, MarketDataCollector
from novae_collector.main import collect_market_once
from novae_collector.ths_client import PluginResponse


NOW = datetime(2026, 8, 25, 1, 25, 10, tzinfo=timezone.utc)


class FakePlugin:
    def __init__(self, data: dict) -> None:
        self.data = data
        self.requests: list[tuple[str, dict]] = []

    def request(self, path: str, payload: dict) -> PluginResponse:
        self.requests.append((path, payload))
        return PluginResponse(trace_id="trace-market-1", data=self.data)


def collector(plugin: FakePlugin) -> MarketDataCollector:
    return MarketDataCollector(
        plugin,
        collector_id="novae-windows-1",
        plugin_version="0.2.5",
        clock=lambda: NOW,
    )


def test_snapshot_requests_verified_fields_and_adds_item_provenance() -> None:
    plugin = FakePlugin(
        {
            "items": [
                {
                    "security": {
                        "code": "600000",
                        "fullCode": "600000.SH",
                        "name": "浦发银行",
                    },
                    "timestampUtc": "2026-08-25T01:25:00Z",
                    "values": {"latest": 10.12, "prev_close": 10.0},
                }
            ]
        }
    )

    batch = collector(plugin).collect_snapshot(["600000.SH"])

    path, payload = plugin.requests[0]
    assert path == "/api/v2/quotes/snapshot"
    assert payload["market"] == 1
    assert payload["codes"] == ["600000.SH"]
    assert {"full_code", "latest", "date_time"} <= set(payload["fields"])
    assert "suspended" not in payload["fields"]
    assert batch.dataset == "quote"
    assert batch.items[0]["provenance"] == {
        "sourceTimestamp": "2026-08-25T01:25:00Z",
        "receivedAt": "2026-08-25T01:25:10Z",
        "freshness": "fresh",
        "traceId": "trace-market-1",
        "pluginVersion": "0.2.5",
    }


def test_missing_timezone_is_unknown_and_not_treated_as_trade_time() -> None:
    plugin = FakePlugin(
        {
            "items": [
                {
                    "security": {"fullCode": "600000.SH"},
                    "timestampUtc": "2026-08-25T09:25:00",
                    "values": {"latest": 10.12},
                }
            ]
        }
    )

    batch = collector(plugin).collect_snapshot(["600000.SH"])

    provenance = batch.items[0]["provenance"]
    assert provenance["freshness"] == "unknown"
    assert provenance["sourceTimestamp"] == "2026-08-25T01:25:10Z"


def test_daily_candles_are_flattened_without_losing_security_identity() -> None:
    plugin = FakePlugin(
        {
            "items": [
                {
                    "security": {"fullCode": "000001.SZ", "name": "平安银行"},
                    "points": [
                        {
                            "timestampUtc": "2026-08-24T07:00:00Z",
                            "values": {
                                "open": 10.0,
                                "high": 10.5,
                                "low": 9.9,
                                "close": 10.4,
                                "volume": 1000,
                            },
                        }
                    ],
                }
            ]
        }
    )

    batch = collector(plugin).collect_daily_candles("000001.SZ", limit=30)

    assert plugin.requests[0][0] == "/api/v2/quotes/candle"
    assert plugin.requests[0][1]["period"] == 7
    assert batch.dataset == "candle"
    assert batch.items[0]["security"]["fullCode"] == "000001.SZ"
    assert batch.items[0]["values"]["close"] == 10.4


def test_minute_candles_use_the_plugin_period_2_contract() -> None:
    plugin = FakePlugin({"items": []})

    collector(plugin).collect_candles("000001.SZ", period=2, limit=260)

    path, payload = plugin.requests[0]
    assert path == "/api/v2/quotes/candle"
    assert payload["period"] == 2
    assert payload["limit"] == 260


def test_classification_rankings_and_news_use_dedicated_plugin_endpoints() -> None:
    plugin = FakePlugin({
        "items": [{
            "security": {"fullCode": "600000.SH"},
            "values": {"name": "银行"},
        }]
    })
    instance = collector(plugin)

    classifications = instance.collect_classifications(["600000.SH"])
    ranking = instance.collect_rankings(limit=50)
    news = instance.collect_news("浦发银行", limit=20)

    assert [request[0] for request in plugin.requests] == [
        "/api/v2/blocks/security-names",
        "/api/v2/industries/names",
        "/api/v2/rankings/query",
        "/api/v2/news/query",
    ]
    assert [batch.items[0]["classificationKind"] for batch in classifications] == [
        "block", "industry"
    ]
    assert ranking.dataset == "ranking"
    assert plugin.requests[2][1]["limit"] == 50
    assert news.dataset == "news"
    assert news.items[0]["queryKeyword"] == "浦发银行"


def test_wencai_and_auction_use_dedicated_plugin_endpoints() -> None:
    wencai = FakePlugin({"items": [], "returnedCount": 0, "totalCount": 0})
    auction = FakePlugin({"items": []})

    collector(wencai).collect_wencai("昨日涨停且非ST")
    collector(auction).collect_auction(
        ["600000.SH"], trade_date="2026-08-25"
    )

    assert wencai.requests == [
        ("/api/v2/wencai/query", {"queryText": "昨日涨停且非ST"})
    ]
    path, payload = auction.requests[0]
    assert path == "/api/v2/auction/call"
    assert payload["tradeDate"] == "2026-08-25"
    assert {"indicative_price", "matched_volume", "unmatched_bid_volume"} <= set(
        payload["fields"]
    )
    assert "prev_close" not in payload["fields"]


def test_empty_wencai_result_preserves_query_identity() -> None:
    plugin = FakePlugin({"items": [], "returnedCount": 0, "totalCount": 0})

    batch = collector(plugin).collect_wencai("昨日涨停")

    assert batch.items[0]["queryText"] == "昨日涨停"
    assert batch.items[0]["resultMeta"] == {"empty": True}


def test_malformed_wencai_response_is_not_recorded_as_a_valid_empty_result() -> None:
    plugin = FakePlugin({"items": "not-a-list", "returnedCount": 0, "totalCount": 0})

    with pytest.raises(RuntimeError, match="items must be a list"):
        collector(plugin).collect_wencai("昨日涨停")


def test_partial_wencai_page_is_not_published_as_a_complete_snapshot() -> None:
    plugin = FakePlugin({
        "items": [{"security": {"fullCode": "600000.SH"}}],
        "returnedCount": 1,
        "totalCount": 2,
        "hasMore": True,
    })

    with pytest.raises(RuntimeError, match="partial page"):
        collector(plugin).collect_wencai("昨日涨停")


def test_auction_rows_are_flattened_newest_first() -> None:
    plugin = FakePlugin({"items": [{
        "security": {"fullCode": "600000.SH"},
        "values": {
            "phase": "open",
            "rows": [
                {"date_time": "2026-08-25T01:24:58Z", "indicative_price": 10.1},
                {"date_time": "2026-08-25T01:25:00Z", "indicative_price": 10.2},
            ],
        },
    }]})

    batch = collector(plugin).collect_auction(["600000.SH"])

    assert [item["values"]["indicative_price"] for item in batch.items] == [10.2]
    assert all(item["values"]["phase"] == "open" for item in batch.items)


def test_market_once_collects_and_uploads_explicit_rest_work_without_wencai() -> None:
    class RoutedPlugin(FakePlugin):
        def request(self, path: str, payload: dict) -> PluginResponse:
            self.requests.append((path, payload))
            if path == "/api/v2/quotes/candle":
                data = {"items": []}
            else:
                data = {"items": []}
            return PluginResponse(trace_id="trace-market", data=data)

    class Uploader:
        def __init__(self) -> None:
            self.batches = []

        def send(self, batch) -> bool:
            self.batches.append(batch)
            return True

    class Settings:
        collector_id = "novae-windows-1"
        plugin_version = "0.2.5"

    plugin = RoutedPlugin({})
    uploader = Uploader()

    result = collect_market_once(
        Settings(),
        plugin,
        uploader,
        codes=["600000.SH"],
        include_candles=True,
        include_auction=True,
        clock=lambda: NOW,
    )

    assert [batch.dataset for batch in result.batches] == [
        "quote", "candle", "auction"
    ]
    assert tuple(uploader.batches) == result.batches
    assert len(result.accepted_batch_ids) == 3
    assert result.queued_batch_ids == ()


def test_market_once_validates_work_and_reports_queued_batches() -> None:
    class Uploader:
        def send(self, batch) -> bool:
            return False

    class Settings:
        collector_id = "novae-windows-1"
        plugin_version = "0.2.5"

    plugin = FakePlugin({"items": []})
    result = collect_market_once(
        Settings(), plugin, Uploader(), codes=["600000.sh", "600000.SH"],
        clock=lambda: NOW,
    )

    assert len(result.batches) == 1
    assert result.accepted_batch_ids == ()
    assert result.queued_batch_ids == (result.batches[0].batch_id,)

    with pytest.raises(ValueError, match="full-code"):
        collect_market_once(
            Settings(), plugin, Uploader(), codes=["600000"],
            clock=lambda: NOW,
        )


def test_level2_collects_orders_cancels_and_trades_without_fallback() -> None:
    plugin = FakePlugin({
        "items": [{
            "values": {
                "price": 10.2,
                "volume": 300,
                "date_time": "2026-08-25T01:25:00Z",
            }
        }]
    })

    batches = collector(plugin).collect_level2(
        "600000.SH", trade_date="2026-08-25", limit=500
    )

    assert [request[0] for request in plugin.requests] == [
        "/api/v2/level2/query",
        "/api/v2/level2/cancel-query",
        "/api/v2/level2/trade-query",
    ]
    assert [batch.dataset for batch in batches] == [
        "level2", "level2", "level2"
    ]
    assert [batch.items[0]["level2Kind"] for batch in batches] == [
        "orders", "cancels", "trades"
    ]
    assert all(
        batch.items[0]["security"]["fullCode"] == "600000.SH"
        for batch in batches
    )
    assert all(batch.provenance.fallback_used is False for batch in batches)


def test_level2_modes_can_skip_orders_when_subscription_owns_that_feed() -> None:
    plugin = FakePlugin({"items": []})

    batches = collector(plugin).collect_level2(
        "600000.SH",
        trade_date="2026-08-25",
        modes=("cancels", "trades"),
    )

    assert [request[0] for request in plugin.requests] == [
        "/api/v2/level2/cancel-query",
        "/api/v2/level2/trade-query",
    ]
    assert len(batches) == 2


def test_level2_subscription_create_poll_and_cancel_use_kind_five() -> None:
    class SubscriptionPlugin(FakePlugin):
        def request(self, path: str, payload: dict) -> PluginResponse:
            self.requests.append((path, payload))
            if path.endswith("/create"):
                data = {"subscriptionId": "sub-l2", "accepted": True}
            elif path.endswith("/poll"):
                data = {
                    "items": [{
                        "security": {"fullCode": "600000.SH"},
                        "timestampUtc": "2026-08-25T01:25:00Z",
                        "values": {"orderNo": "1", "price": 10.2},
                    }]
                }
            else:
                data = {"cancelled": True}
            return PluginResponse(trace_id="trace-sub", data=data)

    plugin = SubscriptionPlugin({})
    instance = collector(plugin)

    subscription_id = instance.create_level2_subscription(
        ["600000.SH", "000001.SZ"], ttl_seconds=1_800
    )
    batch = instance.poll_level2_subscription(subscription_id)
    instance.cancel_level2_subscription(subscription_id)

    assert subscription_id == "sub-l2"
    assert plugin.requests[0] == (
        "/api/v2/subscriptions/create",
        {
            "kind": 5,
            "market": 1,
            "codes": ["600000.SH", "000001.SZ"],
            "fields": list(LEVEL2_FIELDS["orders"]),
            "capture": False,
            "ttlSeconds": 1_800,
        },
    )
    assert batch is not None
    assert batch.dataset == "level2"
    assert batch.items[0]["level2Kind"] == "orders"
    assert plugin.requests[-1] == (
        "/api/v2/subscriptions/cancel", {"subscriptionId": "sub-l2"}
    )
