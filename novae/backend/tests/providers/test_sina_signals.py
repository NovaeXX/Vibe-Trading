import json
from datetime import datetime, timezone

import httpx

from novae_api.providers.astock.router import AStockSignalRouter
from novae_api.providers.astock.sina_signals import SinaSignalSnapshotProvider
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import SourceUnavailable


NOW = datetime(2026, 7, 14, 1, 0, tzinfo=timezone.utc)


def _board_body() -> bytes:
    payload = {
        "hangye_ZC39": (
            "hangye_ZC39,计算机、通信和其他电子设备制造业,2,31.20,0.80,2.56,"
            "861510431,9051418210,sz002156,3.68,73.56,2.61,通富微电"
        ),
        "hangye_ZJ66": (
            "hangye_ZJ66,货币金融服务,1,9.19,0.13,1.44,"
            "75761962,693325381,sh600000,1.44,9.19,0.13,浦发银行"
        ),
    }
    return (
        "var S_Finance_bankuai_industry = "
        f"{json.dumps(payload, ensure_ascii=False)};"
    ).encode("gbk")


def test_sina_signal_snapshot_fetches_market_flow_and_maps_industry() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("MoneyFlow.ssl_bkzj_ssggzj"):
            assert request.url.params["num"] == "10000"
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "sz002156",
                        "name": "通富微电",
                        "trade": "73.5600",
                        "changeratio": "0.0367865",
                        "r0_net": "1587850230.23",
                        "r0_ratio": "0.10090283",
                    },
                    {
                        "symbol": "sh600000",
                        "name": "浦发银行",
                        "trade": "9.1900",
                        "changeratio": "0.01435",
                        "r0_net": "-32000000",
                        "r0_ratio": "-0.012",
                    },
                ],
            )
        if request.url.path.endswith("newFLJK.php"):
            return httpx.Response(200, content=_board_body())
        if request.url.path.endswith("Market_Center.getHQNodeData"):
            node = request.url.params["node"]
            rows = (
                [{"symbol": "sz002156", "code": "002156", "name": "通富微电"}]
                if node == "hangye_ZC39"
                else [{"symbol": "sh600000", "code": "600000", "name": "浦发银行"}]
            )
            return httpx.Response(200, json=rows)
        raise AssertionError(f"unexpected request: {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = SinaSignalSnapshotProvider(
            client=client,
            now=lambda: NOW,
            sleep=lambda _: None,
        )
        result = provider.fetch(
            [normalize_symbol("002156"), normalize_symbol("600000")]
        )
        cached = provider.fetch([normalize_symbol("002156")])

    row = result.data["002156.SZ"]
    assert row.industry == "计算机、通信和其他电子设备制造业"
    assert row.price == 73.56
    assert row.pct == 3.67865
    assert row.main_net_inflow == 1_587_850_230.23
    assert row.main_net_ratio == 10.090283
    assert result.data["600000.SH"].industry == "货币金融服务"
    assert result.source == "sina-moneyflow"
    assert cached.data["002156.SZ"].industry == row.industry
    assert calls.count("/quotes_service/api/json_v2.php/MoneyFlow.ssl_bkzj_ssggzj") == 1
    assert calls.count("/q/view/newFLJK.php") == 1


def test_sina_industry_mapping_reads_later_member_pages() -> None:
    board_payload = {
        "hangye_ZC39": (
            "hangye_ZC39,电子设备制造业,101,31.20,0.80,2.56,"
            "861510431,9051418210,sz002156,3.68,73.56,2.61,通富微电"
        )
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("MoneyFlow.ssl_bkzj_ssggzj"):
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "sz002156",
                        "name": "通富微电",
                        "trade": "73.56",
                        "changeratio": "0.036",
                        "r0_net": "100",
                        "r0_ratio": "0.01",
                    }
                ],
            )
        if request.url.path.endswith("newFLJK.php"):
            source = (
                "var S_Finance_bankuai_industry = "
                f"{json.dumps(board_payload, ensure_ascii=False)};"
            )
            return httpx.Response(200, content=source.encode("gbk"))
        if request.url.path.endswith("Market_Center.getHQNodeData"):
            page = request.url.params["page"]
            rows = (
                [
                    {"symbol": "sh600000", "code": "600000", "name": "样本"}
                    for _ in range(80)
                ]
                if page == "1"
                else [{"symbol": "sz002156", "code": "002156", "name": "通富微电"}]
            )
            return httpx.Response(200, json=rows)
        raise AssertionError(f"unexpected request: {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = SinaSignalSnapshotProvider(
            client=client,
            now=lambda: NOW,
            sleep=lambda _: None,
        ).fetch([normalize_symbol("002156")])

    assert result.data["002156.SZ"].industry == "电子设备制造业"


def test_signal_router_uses_sina_when_eastmoney_is_unavailable() -> None:
    class BrokenEastmoney:
        name = "eastmoney-push2"

        def fetch(self, symbols):
            raise SourceUnavailable("transport failed")

    class StaticSina:
        name = "sina-moneyflow"

        def fetch(self, symbols):
            from novae_api.models.signals import SignalSnapshot
            from novae_api.providers.base import ProviderResult

            symbol = symbols[0]
            return ProviderResult(
                source=self.name,
                as_of=NOW,
                data={
                    symbol.qualified: SignalSnapshot(
                        code=symbol.code,
                        exchange=symbol.exchange.value,
                        name="通富微电",
                        industry="电子设备制造业",
                        price=73.56,
                        pct=3.68,
                        main_net_inflow=1_500_000_000,
                        main_net_ratio=10,
                    )
                },
            )

    router = AStockSignalRouter(providers=[BrokenEastmoney(), StaticSina()])
    result = router.fetch([normalize_symbol("002156")])

    assert result.source == "sina-moneyflow"
    assert result.data["002156.SZ"].main_net_ratio == 10
    assert result.warnings == ("eastmoney-push2: transport failed",)
