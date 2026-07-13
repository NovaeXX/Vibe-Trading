from collections.abc import Mapping

from novae_api.providers.astock.eastmoney_signals import (
    EastmoneySignalSnapshotProvider,
)


def raw_signal(
    code: str,
    name: str,
    *,
    industry: str | None = "银行",
    main_net_inflow: float | str | None = 120_000_000,
    main_net_ratio: float | str | None = 6.2,
) -> dict:
    return {
        "f2": 10.52,
        "f3": 1.25,
        "f12": code,
        "f14": name,
        "f62": main_net_inflow,
        "f100": industry,
        "f184": main_net_ratio,
    }


class StubEastmoneyClient:
    def __init__(self, pages: Mapping[int, dict]) -> None:
        self._pages = dict(pages)
        self.calls: list[dict] = []

    def get_json(self, url: str, *, params: dict | None = None) -> dict:
        assert params is not None
        self.calls.append({"url": url, "params": dict(params)})
        return self._pages[int(params["pn"])]


def page(*rows: dict, total: int) -> dict:
    return {"data": {"total": total, "diff": list(rows)}}


def test_signal_snapshot_fetches_all_pages_and_maps_real_fields() -> None:
    client = StubEastmoneyClient(
        {
            1: page(
                raw_signal("600000", "浦发银行"),
                raw_signal("000001", "平安银行", main_net_inflow=30_000_000),
                total=3,
            ),
            2: page(
                raw_signal("300750", "宁德时代", industry="电池"),
                total=3,
            ),
        }
    )

    result = EastmoneySignalSnapshotProvider(
        client=client,
        page_size=2,
    ).fetch()

    assert set(result.data) == {"600000.SH", "000001.SZ", "300750.SZ"}
    row = result.data["600000.SH"]
    assert row.name == "浦发银行"
    assert row.industry == "银行"
    assert row.main_net_inflow == 120_000_000
    assert row.main_net_ratio == 6.2
    assert row.price == 10.52
    assert row.pct == 1.25
    assert [call["params"]["pn"] for call in client.calls] == ["1", "2"]


def test_signal_snapshot_keeps_missing_values_null() -> None:
    client = StubEastmoneyClient(
        {
            1: page(
                raw_signal(
                    "600000",
                    "浦发银行",
                    industry="-",
                    main_net_inflow="-",
                    main_net_ratio=None,
                ),
                total=1,
            )
        }
    )

    row = EastmoneySignalSnapshotProvider(client=client).fetch().data["600000.SH"]

    assert row.industry is None
    assert row.main_net_inflow is None
    assert row.main_net_ratio is None


def test_signal_snapshot_reuses_fresh_cache() -> None:
    client = StubEastmoneyClient(
        {1: page(raw_signal("600000", "浦发银行"), total=1)}
    )
    provider = EastmoneySignalSnapshotProvider(client=client, ttl_seconds=60)

    first = provider.fetch()
    second = provider.fetch()

    assert second is first
    assert len(client.calls) == 1
