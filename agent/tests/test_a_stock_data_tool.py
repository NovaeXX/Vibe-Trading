from __future__ import annotations

import json


def test_a_stock_data_tool_market_data_uses_primary_source(monkeypatch) -> None:
    from src.tools import a_stock_data_tool

    captured = {}

    def fake_fetch_market_data_json(**kwargs):
        captured.update(kwargs)
        return json.dumps({"600519.SH": [{"close": 1680.0}]}, ensure_ascii=False)

    monkeypatch.setattr(a_stock_data_tool, "fetch_market_data_json", fake_fetch_market_data_json)

    tool = a_stock_data_tool.AStockDataTool()
    result = json.loads(
        tool.execute(
            endpoint="market_data",
            code="600519.SH",
            start_date="2026-07-01",
            end_date="2026-07-05",
            limit=20,
        )
    )

    assert result["ok"] is True
    assert result["endpoint"] == "market_data"
    assert result["source"] == "a_stock_data"
    assert captured["source"] == "a_stock_data"
    assert captured["codes"] == ["600519.SH"]
    assert captured["max_rows"] == 20


def test_a_stock_data_tool_rejects_unknown_endpoint() -> None:
    from src.tools.a_stock_data_tool import AStockDataTool

    result = json.loads(AStockDataTool().execute(endpoint="unknown"))

    assert result["ok"] is False
    assert "endpoint" in result["error"]


def test_a_stock_data_tool_is_available_to_swarm_registry() -> None:
    from src.tools import build_filtered_registry

    registry = build_filtered_registry(["a_stock_data"], include_shell_tools=True)

    assert registry.get("a_stock_data") is not None


def test_a_stock_data_tool_maps_days_to_lockup_horizon(monkeypatch) -> None:
    from src.tools import a_stock_data_tool

    captured = {}

    class FakeLockupExpiryTool:
        def execute(self, **kwargs):
            captured.update(kwargs)
            return json.dumps({"ok": True, "data": {"horizon_days": kwargs["horizon_days"]}})

    monkeypatch.setattr(a_stock_data_tool, "LockupExpiryTool", FakeLockupExpiryTool)

    result = json.loads(
        a_stock_data_tool.AStockDataTool().execute(
            endpoint="lockup_expiry",
            code="600519.SH",
            days=45,
        )
    )

    assert result["ok"] is True
    assert result["endpoint"] == "lockup_expiry"
    assert captured["code"] == "600519.SH"
    assert captured["horizon_days"] == 45
