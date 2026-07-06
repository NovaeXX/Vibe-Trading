from __future__ import annotations

import pandas as pd

from src.market_data import detect_source, fetch_market_data


def _frame(close: float) -> pd.DataFrame:
    return pd.DataFrame(
        [{"open": close - 1, "high": close + 1, "low": close - 2, "close": close, "volume": 1000}],
        index=pd.to_datetime(["2026-07-03"]),
    ).rename_axis("trade_date")


def test_a_share_auto_routes_to_a_stock_data() -> None:
    assert detect_source("600519.SH") == "a_stock_data"
    assert detect_source("000001.SZ") == "a_stock_data"
    assert detect_source("430139.BJ") == "a_stock_data"


def test_a_stock_data_loader_falls_through_unresolved_symbols(monkeypatch) -> None:
    from backtest.loaders import a_stock_data_loader

    calls: list[tuple[str, tuple[str, ...]]] = []

    class EmptyMootdx:
        name = "mootdx"
        markets = {"a_share"}

        def is_available(self) -> bool:
            return True

        def fetch(self, codes, start_date, end_date, *, interval="1D", fields=None):
            calls.append((self.name, tuple(codes)))
            return {}

    class TencentOnly:
        name = "tencent"
        markets = {"a_share"}

        def is_available(self) -> bool:
            return True

        def fetch(self, codes, start_date, end_date, *, interval="1D", fields=None):
            calls.append((self.name, tuple(codes)))
            return {"600519.SH": _frame(1680.0)}

    class EastmoneyFallback:
        name = "eastmoney"
        markets = {"a_share"}

        def is_available(self) -> bool:
            return True

        def fetch(self, codes, start_date, end_date, *, interval="1D", fields=None):
            calls.append((self.name, tuple(codes)))
            return {"430139.BJ": _frame(12.0)}

    monkeypatch.setitem(a_stock_data_loader.LOADER_REGISTRY, "mootdx", EmptyMootdx)
    monkeypatch.setitem(a_stock_data_loader.LOADER_REGISTRY, "tencent", TencentOnly)
    monkeypatch.setitem(a_stock_data_loader.LOADER_REGISTRY, "eastmoney", EastmoneyFallback)

    result = fetch_market_data(
        codes=["600519.SH", "430139.BJ"],
        start_date="2026-07-01",
        end_date="2026-07-05",
        source="a_stock_data",
    )

    assert set(result) == {"600519.SH", "430139.BJ"}
    assert result["600519.SH"][0]["close"] == 1680.0
    assert result["430139.BJ"][0]["close"] == 12.0
    assert calls == [
        ("mootdx", ("600519.SH", "430139.BJ")),
        ("tencent", ("600519.SH", "430139.BJ")),
        ("eastmoney", ("430139.BJ",)),
    ]
