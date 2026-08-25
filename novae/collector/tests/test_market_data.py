from datetime import datetime, timezone

import pytest

from novae_collector.market_data import MarketDataCollector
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


def test_wencai_and_auction_use_dedicated_plugin_endpoints() -> None:
    wencai = FakePlugin({"items": [], "returnedCount": 0, "totalCount": 0})
    auction = FakePlugin({"items": []})

    collector(wencai).collect_wencai("昨日涨停且非ST")
    collector(auction).collect_auction(["600000.SH"])

    assert wencai.requests == [
        ("/api/v2/wencai/query", {"queryText": "昨日涨停且非ST"})
    ]
    path, payload = auction.requests[0]
    assert path == "/api/v2/auction/call"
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

    assert [item["values"]["indicative_price"] for item in batch.items] == [
        10.2, 10.1
    ]
    assert all(item["values"]["phase"] == "open" for item in batch.items)


def test_market_once_collects_and_uploads_explicit_rest_work() -> None:
    class RoutedPlugin(FakePlugin):
        def request(self, path: str, payload: dict) -> PluginResponse:
            self.requests.append((path, payload))
            if path == "/api/v2/quotes/candle":
                data = {"items": []}
            else:
                data = {"items": []}
            if path == "/api/v2/wencai/query":
                data.update({"returnedCount": 0, "totalCount": 0})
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
        wencai_queries=["昨日涨停"],
        include_candles=True,
        include_auction=True,
        clock=lambda: NOW,
    )

    assert [batch.dataset for batch in result.batches] == [
        "quote", "candle", "wencai", "auction"
    ]
    assert tuple(uploader.batches) == result.batches
    assert len(result.accepted_batch_ids) == 4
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
        wencai_queries=[], clock=lambda: NOW,
    )

    assert len(result.batches) == 1
    assert result.accepted_batch_ids == ()
    assert result.queued_batch_ids == (result.batches[0].batch_id,)

    with pytest.raises(ValueError, match="full-code"):
        collect_market_once(
            Settings(), plugin, Uploader(), codes=["600000"],
            wencai_queries=[], clock=lambda: NOW,
        )
