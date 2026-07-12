from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from novae_api.providers.astock.history import BaiduKlineProvider, MootdxKlineProvider
from novae_api.providers.astock.mootdx import tdx_client
from novae_api.providers.astock.symbols import normalize_symbol


SHANGHAI = ZoneInfo("Asia/Shanghai")


def raw_bar(day: int, close: float = 10.0) -> dict:
    return {
        "open": close - 0.1,
        "close": close,
        "high": close + 0.2,
        "low": close - 0.2,
        "vol": 1000,
        "amount": 100_000,
        "datetime": f"2026-07-{day:02d} 15:00",
    }


class FakeTdxClient:
    def __init__(self, rows) -> None:
        self.rows = rows
        self.calls = []

    def bars(self, **kwargs):
        self.calls.append(kwargs)
        return self.rows


def test_tdx_client_skips_tcp_reachable_server_that_returns_empty_market_data() -> None:
    clients = {
        ("empty", 7709): FakeTdxClient([]),
        ("healthy", 7709): FakeTdxClient([raw_bar(10)]),
    }

    selected = tdx_client(
        factory=lambda *, market, server: clients[server],
        probe=lambda ip, port: True,
        servers=(("empty", 7709), ("healthy", 7709)),
        allow_factory_fallback=False,
    )

    assert selected is clients[("healthy", 7709)]


def test_mootdx_daily_kline_is_normalized_with_timezone() -> None:
    client = FakeTdxClient([raw_bar(9, 10), raw_bar(10, 10.5)])
    provider = MootdxKlineProvider(client_factory=lambda: client)

    result = provider.fetch_daily(normalize_symbol("600519"), limit=120)

    assert result.source == "mootdx"
    assert len(result.data) == 2
    assert result.data[-1].close == 10.5
    assert result.data[-1].timestamp.tzinfo is not None
    assert client.calls[0]["frequency"] == 9


def test_baidu_daily_kline_parser_keeps_real_missing_values() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "ResultCode": "0",
                "Result": {
                    "newMarketData": {
                        "keys": [
                            "timestamp",
                            "time",
                            "open",
                            "close",
                            "volume",
                            "high",
                            "low",
                            "amount",
                        ],
                        "marketData": (
                            "1783526400,2026-07-09,10.0,10.5,1000,10.8,9.9,100000;"
                            "1783612800,2026-07-10,10.5,10.7,1200,10.9,10.4,"
                        ),
                    }
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = BaiduKlineProvider(client=client).fetch_daily(
            normalize_symbol("600519"),
            limit=120,
        )

    assert len(result.data) == 2
    assert result.data[-1].amount is None
    assert result.data[-1].timestamp == datetime(2026, 7, 10, 15, 0, tzinfo=SHANGHAI)

