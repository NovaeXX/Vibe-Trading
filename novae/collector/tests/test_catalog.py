from datetime import datetime, timezone

from novae_collector.catalog import CatalogCollector
from novae_collector.main import collect_catalog_once
from novae_collector.ths_client import PluginResponse


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)


def item(full_code: str, *, host_market: str = "USHA", name: str = "示例") -> dict:
    code = full_code.split(".")[0]
    return {
        "id": full_code,
        "title": name,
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


def page(items: list[dict], *, has_more: bool = False, next_cursor: str = "") -> dict:
    return {
        "totalCount": len(items),
        "returnedCount": len(items),
        "hasMore": has_more,
        "nextCursor": next_cursor,
        "items": items,
    }


class FakePlugin:
    def __init__(self, pages: list[dict]) -> None:
        self.pages = iter(pages)
        self.requests = []

    def request(self, path, payload) -> PluginResponse:
        self.requests.append((path, payload))
        return PluginResponse(trace_id=f"trace-{len(self.requests)}", data=next(self.pages))


def test_catalog_stops_on_repeated_page_even_when_has_more_is_false() -> None:
    repeated = [item("600000.SH")]
    plugin = FakePlugin([page(repeated, has_more=False), page(repeated, has_more=False)])

    result = CatalogCollector(plugin, page_size=2, max_pages=50).collect_partition(
        "USHA"
    )

    assert result.complete is False
    assert "repeated_page" in result.errors
    assert [request[1]["offset"] for request in plugin.requests] == [0, 2]


def test_short_page_requires_empty_verification_page() -> None:
    plugin = FakePlugin(
        [page([item("600000.SH")], has_more=False), page([], has_more=False)]
    )

    result = CatalogCollector(plugin, page_size=2).collect_partition("USHA")

    assert result.complete is True
    assert [record["security"]["fullCode"] for record in result.records] == [
        "600000.SH"
    ]


def test_short_tail_accepts_plugin_offset_wrap_to_first_page() -> None:
    first_page = [item("600000.SH"), item("600001.SH")]
    plugin = FakePlugin(
        [
            page(first_page),
            page([item("600002.SH")]),
            page(first_page),
        ]
    )

    result = CatalogCollector(plugin, page_size=2).collect_partition("USHA")

    assert result.complete is True
    assert [record["security"]["fullCode"] for record in result.records] == [
        "600000.SH",
        "600001.SH",
        "600002.SH",
    ]
    assert [request[1]["offset"] for request in plugin.requests] == [0, 2, 4]


def test_catalog_enriches_missing_names_from_quote_snapshot() -> None:
    unnamed = item("600000.SH", name="")
    named = item("600000.SH", name="浦发银行")
    plugin = FakePlugin(
        [
            page([unnamed]),
            page([]),
            page(
                [
                    {
                        **named,
                        "values": {
                            "full_code": "600000.SH",
                            "security_name": "浦发银行",
                        },
                    }
                ]
            ),
        ]
    )

    result = CatalogCollector(plugin, page_size=2).collect_partition("USHA")

    assert result.complete is True
    assert result.records[0]["security"]["name"] == "浦发银行"
    assert [request[0] for request in plugin.requests] == [
        "/api/v2/markets/catalog",
        "/api/v2/markets/catalog",
        "/api/v2/quotes/snapshot",
    ]


def test_catalog_rejects_investable_partition_when_name_stays_missing() -> None:
    plugin = FakePlugin(
        [
            page([item("600000.SH", name="")]),
            page([]),
            page([]),
        ]
    )

    result = CatalogCollector(plugin, page_size=2).collect_partition("USHA")

    assert result.complete is False
    assert result.errors == ("missing_security_name",)


def test_catalog_excludes_non_investable_usta_records() -> None:
    plugin = FakePlugin(
        [
            page([item("430037.BJ", host_market="USTA", name="")]),
            page([]),
        ]
    )

    result = CatalogCollector(plugin, page_size=2).collect_partition("USTA")

    assert result.complete is True
    assert result.records == []
    assert [request[0] for request in plugin.requests] == [
        "/api/v2/markets/catalog",
        "/api/v2/markets/catalog",
    ]


def test_verification_page_with_new_record_marks_partition_incomplete() -> None:
    plugin = FakePlugin(
        [
            page([item("600000.SH")], has_more=False),
            page([item("600001.SH")], has_more=False),
        ]
    )

    result = CatalogCollector(plugin, page_size=2).collect_partition("USHA")

    assert result.complete is False
    assert "verification_returned_new_records" in result.errors


def test_full_page_then_empty_is_not_treated_as_a_verified_terminal_page() -> None:
    plugin = FakePlugin(
        [
            page([item("600000.SH"), item("600001.SH")]),
            page([]),
        ]
    )

    result = CatalogCollector(plugin, page_size=2).collect_partition("USHA")

    assert result.complete is False
    assert "empty_page_before_terminal" in result.errors


def test_complete_partitions_build_one_hashed_group_with_bounded_parts() -> None:
    pages = {
        "USHA": [page([item("600000.SH"), item("600001.SH")]), page([])],
        "USZA": [
            page([item("000001.SZ", host_market="USZA")]),
            page([]),
        ],
        "USTA": [page([item("688001.SH", host_market="USTA")]), page([])],
        "USTM": [page([item("300001.SZ", host_market="USTM")]), page([])],
    }

    class PartitionPlugin:
        def request(self, path, payload):
            return PluginResponse(
                trace_id=f"trace-{payload['hostMarketCode']}",
                data=pages[payload["hostMarketCode"]].pop(0),
            )

    collector = CatalogCollector(PartitionPlugin(), page_size=3)
    result = collector.collect_all()
    batches = collector.build_batches(
        result,
        collector_id="novae-windows-1",
        plugin_version="0.2.5",
        captured_at=NOW,
        max_batch_items=2,
    )

    assert result.complete is True
    assert len(batches) == 4
    assert {batch.group_id for batch in batches} == {batches[0].group_id}
    assert {batch.content_sha256 for batch in batches} == {
        batches[0].content_sha256
    }
    assert [batch.part_index for batch in batches] == [0, 1, 2, 3]
    assert all(batch.part_count == 4 for batch in batches)
    assert all(len(batch.items) <= 2 for batch in batches)


def test_once_command_collects_and_sends_every_complete_catalog_part() -> None:
    pages = {
        partition: [
            page([item(f"{index + 600000:06d}.SH", host_market=partition)]),
            page([]),
        ]
        for index, partition in enumerate(("USHA", "USZA", "USTA", "USTM"))
    }

    class Plugin:
        def request(self, path, payload):
            return PluginResponse(
                trace_id="trace",
                data=pages[payload["hostMarketCode"]].pop(0),
            )

    class Uploader:
        def __init__(self):
            self.batches = []

        def send(self, batch):
            self.batches.append(batch)
            return True

    class Settings:
        collector_id = "novae-windows-1"
        plugin_version = "0.2.5"
        max_batch_items = 500

    uploader = Uploader()

    result = collect_catalog_once(
        Settings(), Plugin(), uploader, captured_at=NOW, page_size=2
    )

    assert result.complete is True
    assert len(uploader.batches) == 4


def test_once_command_never_sends_an_incomplete_catalog() -> None:
    repeated = page([item("600000.SH")])

    class Plugin:
        def request(self, path, payload):
            return PluginResponse(trace_id="trace", data=repeated)

    class Uploader:
        batches = []

        def send(self, batch):
            self.batches.append(batch)

    class Settings:
        collector_id = "novae-windows-1"
        plugin_version = "0.2.5"
        max_batch_items = 500

    uploader = Uploader()
    result = collect_catalog_once(
        Settings(), Plugin(), uploader, captured_at=NOW, page_size=2
    )

    assert result.complete is False
    assert uploader.batches == []
