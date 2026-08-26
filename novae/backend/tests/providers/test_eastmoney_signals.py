from collections.abc import Mapping
from datetime import date, datetime, timezone

from novae_api.providers.astock.eastmoney_signals import (
    EastmoneyRiskSnapshotProvider,
    EastmoneySignalSnapshotProvider,
)
from novae_api.providers.astock.symbols import normalize_symbol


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


class StubBatchSignalClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def get_json(self, url: str, *, params: dict | None = None) -> dict:
        assert params is not None
        self.calls.append({"url": url, "params": dict(params)})
        rows = []
        for secid in str(params["secids"]).split(","):
            code = secid.split(".", 1)[1]
            rows.append(raw_signal(code, code))
        return {"data": {"diff": rows}}


def test_signal_snapshot_batches_only_requested_candidates_and_caches_key() -> None:
    client = StubBatchSignalClient()
    provider = EastmoneySignalSnapshotProvider(
        client=client,
        batch_size=2,
        ttl_seconds=60,
    )
    symbols = [
        normalize_symbol("600000"),
        normalize_symbol("000001"),
        normalize_symbol("300750"),
    ]

    first = provider.fetch(symbols)
    second = provider.fetch(symbols)

    assert set(first.data) == {"600000.SH", "000001.SZ", "300750.SZ"}
    assert second is first
    assert len(client.calls) == 2
    assert client.calls[0]["params"]["secids"] == "1.600000,0.000001"
    assert client.calls[1]["params"]["secids"] == "0.300750"


class StubDatacenterClient:
    def __init__(self, payloads: Mapping[tuple[str, int], dict]) -> None:
        self._payloads = dict(payloads)
        self.calls: list[dict] = []

    def get_json(self, url: str, *, params: dict | None = None) -> dict:
        assert params is not None
        self.calls.append({"url": url, "params": dict(params)})
        key = (str(params["reportName"]), int(params["pageNumber"]))
        return self._payloads[key]


def datacenter_page(*rows: dict, pages: int = 1) -> dict:
    return {"result": {"pages": pages, "data": list(rows)}}


def dragon_row(
    code: str,
    trading_date: str,
    *,
    net_buy: float,
    turnover: float,
    reason: str,
) -> dict:
    return {
        "SECURITY_CODE": code,
        "SECURITY_NAME_ABBR": code,
        "TRADE_DATE": f"{trading_date} 00:00:00",
        "BILLBOARD_NET_AMT": net_buy,
        "TURNOVERRATE": turnover,
        "EXPLANATION": reason,
    }


def test_dragon_tiger_snapshot_groups_dates_and_detects_repeated_net_selling() -> None:
    client = StubDatacenterClient(
        {
            ("RPT_DAILYBILLBOARD_DETAILSNEW", 1): datacenter_page(
                dragon_row(
                    "600000",
                    "2026-07-10",
                    net_buy=-50_000_000,
                    turnover=12,
                    reason="日涨幅偏离值达7%",
                ),
                dragon_row(
                    "600000",
                    "2026-07-10",
                    net_buy=-50_000_000,
                    turnover=12,
                    reason="日换手率达20%",
                ),
                pages=2,
            ),
            ("RPT_DAILYBILLBOARD_DETAILSNEW", 2): datacenter_page(
                dragon_row(
                    "600000",
                    "2026-07-08",
                    net_buy=-20_000_000,
                    turnover=10,
                    reason="连续三个交易日偏离值累计达20%",
                ),
                dragon_row(
                    "600000",
                    "2026-07-06",
                    net_buy=-10_000_000,
                    turnover=8,
                    reason="日振幅值达15%",
                ),
                pages=2,
            ),
        }
    )
    provider = EastmoneyRiskSnapshotProvider(
        client=client,
        page_size=2,
        now=lambda: datetime(2026, 7, 10, 8, tzinfo=timezone.utc),
    )

    result = provider.fetch_dragon_tiger(
        date(2026, 6, 12),
        date(2026, 7, 10),
    )

    summary = result.data["600000.SH"]
    assert summary.appearances_20d == 3
    assert summary.latest_date == date(2026, 7, 10)
    assert summary.net_buy == -80_000_000
    assert summary.turnover == 12
    assert summary.anomaly is True
    assert len(summary.reasons) == 4
    assert len(client.calls) == 2


def test_targeted_dragon_tiger_enriches_latest_institutional_seats() -> None:
    client = StubDatacenterClient(
        {
            ("RPT_DAILYBILLBOARD_DETAILSNEW", 1): datacenter_page(
                dragon_row(
                    "600000",
                    "2026-07-10",
                    net_buy=30_000_000,
                    turnover=12,
                    reason="日涨幅偏离值达7%",
                )
            ),
            ("RPT_BILLBOARD_DAILYDETAILSBUY", 1): datacenter_page(
                {"OPERATEDEPT_CODE": "0", "BUY": 20_000_000, "SELL": 0}
            ),
            ("RPT_BILLBOARD_DAILYDETAILSSELL", 1): datacenter_page(
                {"OPERATEDEPT_CODE": "0", "BUY": 0, "SELL": 5_000_000}
            ),
        }
    )
    provider = EastmoneyRiskSnapshotProvider(client=client)

    result = provider.fetch_dragon_tiger_for(
        date(2026, 6, 12),
        date(2026, 7, 10),
        [normalize_symbol("600000")],
    )

    assert result.data["600000.SH"].institutional_net == 15_000_000
    assert [call["params"]["reportName"] for call in client.calls] == [
        "RPT_DAILYBILLBOARD_DETAILSNEW",
        "RPT_BILLBOARD_DAILYDETAILSBUY",
        "RPT_BILLBOARD_DAILYDETAILSSELL",
    ]


def test_unlock_snapshot_uses_highest_upcoming_ratio_and_reuses_daily_cache() -> None:
    client = StubDatacenterClient(
        {
            ("RPT_LIFT_STAGE", 1): datacenter_page(
                {
                    "SECURITY_CODE": "600000",
                    "FREE_DATE": "2026-07-20 00:00:00",
                    "FREE_RATIO": 6,
                    "FREE_SHARES_NUM": 10_000_000,
                    "LIMITED_STOCK_TYPE": "股权激励限售股份",
                },
                {
                    "SECURITY_CODE": "600000",
                    "FREE_DATE": "2026-08-01 00:00:00",
                    "FREE_RATIO": 22,
                    "ABLE_FREE_SHARES": 3_000,
                    "FREE_SHARES_TYPE": "首发原股东限售股份",
                },
            )
        }
    )
    provider = EastmoneyRiskSnapshotProvider(client=client)

    first = provider.fetch_unlocks(date(2026, 7, 10))
    second = provider.fetch_unlocks(date(2026, 7, 10))

    summary = first.data["600000.SH"]
    assert summary.next_date == date(2026, 7, 20)
    assert summary.ratio == 22
    assert summary.max_ratio_date == date(2026, 8, 1)
    assert summary.shares == 3_000
    assert summary.stock_type == "首发原股东限售股份"
    assert second is first
    assert len(client.calls) == 1


def test_risk_snapshot_ignores_out_of_scope_beijing_rows_without_warning() -> None:
    client = StubDatacenterClient(
        {
            ("RPT_DAILYBILLBOARD_DETAILSNEW", 1): datacenter_page(
                dragon_row(
                    "920001",
                    "2026-07-10",
                    net_buy=10_000_000,
                    turnover=8,
                    reason="北交所样本",
                )
            )
        }
    )

    result = EastmoneyRiskSnapshotProvider(client=client).fetch_dragon_tiger(
        date(2026, 7, 10),
        date(2026, 7, 10),
    )

    assert result.data == {}
    assert result.warnings == ()
