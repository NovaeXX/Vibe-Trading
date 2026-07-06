"""Unified A-share data router inspired by simonlin1212/a-stock-data.

The upstream a-stock-data project is a self-contained skill that documents a
practical source priority for China A-share research. This tool turns that idea
into a single production tool entry point while delegating actual requests to
the repository's existing throttled, normalized tools.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from src.agent.tools import BaseTool
from src.market_data import DEFAULT_MAX_ROWS, fetch_market_data_json
from src.tools.block_trades_tool import BlockTradesTool
from src.tools.dragon_tiger_tool import DragonTigerTool
from src.tools.financial_statements_tool import FinancialStatementsTool
from src.tools.fund_flow_tool import FundFlowTool
from src.tools.lockup_expiry_tool import LockupExpiryTool
from src.tools.margin_trading_tool import MarginTradingTool
from src.tools.market_screener_tool import MarketScreenerTool
from src.tools.research_reports_tool import ResearchReportsTool
from src.tools.sector_tool import SectorInfoTool
from src.tools.shareholder_count_tool import ShareholderCountTool
from src.tools.stock_news_tool import StockNewsTool

_ENDPOINTS = (
    "market_data",
    "research_reports",
    "stock_news",
    "sector",
    "fund_flow",
    "financial_statements",
    "dragon_tiger",
    "market_screener",
    "margin_trading",
    "shareholder_count",
    "lockup_expiry",
    "block_trades",
)


def _error(message: str) -> str:
    return json.dumps({"ok": False, "error": message}, ensure_ascii=False)


def _json_loads(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _wrap(endpoint: str, source: str, payload: str) -> str:
    decoded = _json_loads(payload)
    ok = bool(decoded.get("ok", True)) if isinstance(decoded, dict) else True
    envelope: dict[str, Any] = {
        "ok": ok,
        "endpoint": endpoint,
        "source": source,
        "data": decoded,
    }
    if isinstance(decoded, dict) and decoded.get("error"):
        envelope["error"] = decoded["error"]
    return json.dumps(envelope, ensure_ascii=False)


class AStockDataTool(BaseTool):
    """One-stop read-only A-share data access for agent research workflows."""

    name = "a_stock_data"
    description = (
        "Primary China A-share data router based on the a-stock-data source "
        "priority. Use this first for A-share research. Endpoints include: "
        "market_data, research_reports, stock_news, sector, fund_flow, "
        "financial_statements, dragon_tiger, market_screener, margin_trading, "
        "shareholder_count, lockup_expiry, block_trades. Read-only; market data "
        "uses source='a_stock_data' which prefers mootdx/Tencent before "
        "Eastmoney and other fallbacks."
    )
    parameters = {
        "type": "object",
        "properties": {
            "endpoint": {
                "type": "string",
                "enum": list(_ENDPOINTS),
                "description": "A-share data endpoint to call.",
            },
            "code": {
                "type": "string",
                "description": "A-share symbol such as 600519.SH, 000001.SZ, or 430139.BJ.",
            },
            "codes": {
                "type": "array",
                "items": {"type": "string"},
                "description": "A-share symbols for market_data or fund_flow.",
            },
            "start_date": {"type": "string", "description": "Start date for market_data, YYYY-MM-DD."},
            "end_date": {"type": "string", "description": "End date for market_data, YYYY-MM-DD."},
            "interval": {"type": "string", "description": "Market-data interval, e.g. 1D, 1H, 5m.", "default": "1D"},
            "limit": {"type": "integer", "description": "Generic row/report cap for endpoints that support it."},
            "days": {"type": "integer", "description": "Lookback days for flow, margin, or block-trade endpoints."},
            "period": {
                "type": "string",
                "description": "fund_flow period (daily|min) or financial reporting period (annual|quarter).",
            },
            "statement": {
                "type": "string",
                "description": "financial_statements statement: balance, income, cashflow, or indicators.",
            },
            "date": {"type": "string", "description": "Trade date for dragon_tiger, YYYY-MM-DD."},
            "mode": {"type": "string", "description": "sector mode: membership or ranking."},
            "sort_by": {"type": "string", "description": "market_screener ranking metric."},
        },
        "required": ["endpoint"],
    }

    def execute(self, **kwargs: Any) -> str:
        endpoint = str(kwargs.get("endpoint") or "").strip()
        if endpoint not in _ENDPOINTS:
            return _error(f"endpoint must be one of {list(_ENDPOINTS)}")

        if endpoint == "market_data":
            return self._market_data(kwargs)

        dispatch: dict[str, tuple[str, Callable[..., str], dict[str, Any]]] = {
            "research_reports": ("eastmoney+ths", ResearchReportsTool().execute, _pick(kwargs, "code", "limit")),
            "stock_news": ("eastmoney", StockNewsTool().execute, _stock_news_args(kwargs)),
            "sector": ("eastmoney", SectorInfoTool().execute, _pick(kwargs, "code", "mode", "limit")),
            "fund_flow": ("eastmoney", FundFlowTool().execute, _fund_flow_args(kwargs)),
            "financial_statements": (
                "eastmoney",
                FinancialStatementsTool().execute,
                _pick(kwargs, "code", "statement", "period"),
            ),
            "dragon_tiger": ("eastmoney", DragonTigerTool().execute, _pick(kwargs, "date", "code")),
            "market_screener": ("eastmoney", MarketScreenerTool().execute, _market_screener_args(kwargs)),
            "margin_trading": ("eastmoney", MarginTradingTool().execute, _pick(kwargs, "code", "days")),
            "shareholder_count": (
                "eastmoney",
                ShareholderCountTool().execute,
                _shareholder_args(kwargs),
            ),
            "lockup_expiry": ("eastmoney", LockupExpiryTool().execute, _lockup_expiry_args(kwargs)),
            "block_trades": ("eastmoney", BlockTradesTool().execute, _pick(kwargs, "code", "days")),
        }
        source, func, args = dispatch[endpoint]
        return _wrap(endpoint, source, func(**args))

    def _market_data(self, kwargs: dict[str, Any]) -> str:
        codes = kwargs.get("codes")
        code = kwargs.get("code")
        if not isinstance(codes, list):
            codes = [code] if isinstance(code, str) and code.strip() else []
        codes = [str(item).strip().upper() for item in codes if str(item).strip()]
        if not codes:
            return _error("market_data requires code or codes")
        start_date = kwargs.get("start_date")
        end_date = kwargs.get("end_date")
        if not isinstance(start_date, str) or not start_date.strip():
            return _error("market_data requires start_date")
        if not isinstance(end_date, str) or not end_date.strip():
            return _error("market_data requires end_date")
        payload = fetch_market_data_json(
            codes=codes,
            start_date=start_date.strip(),
            end_date=end_date.strip(),
            source="a_stock_data",
            interval=str(kwargs.get("interval") or "1D"),
            max_rows=_int(kwargs.get("max_rows", kwargs.get("limit")), DEFAULT_MAX_ROWS),
        )
        return _wrap("market_data", "a_stock_data", payload)


def _pick(kwargs: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: kwargs[key] for key in keys if key in kwargs and kwargs[key] is not None}


def _int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _stock_news_args(kwargs: dict[str, Any]) -> dict[str, Any]:
    args = _pick(kwargs, "code", "limit")
    args.setdefault("scope", "stock" if args.get("code") else "global")
    return args


def _fund_flow_args(kwargs: dict[str, Any]) -> dict[str, Any]:
    args = _pick(kwargs, "codes", "period", "days")
    if "codes" not in args and isinstance(kwargs.get("code"), str):
        args["codes"] = [kwargs["code"]]
    return args


def _market_screener_args(kwargs: dict[str, Any]) -> dict[str, Any]:
    args = _pick(kwargs, "sort_by")
    args["market"] = "a"
    if "limit" in kwargs:
        args["top_n"] = kwargs["limit"]
    return args


def _shareholder_args(kwargs: dict[str, Any]) -> dict[str, Any]:
    args = _pick(kwargs, "code")
    if "limit" in kwargs:
        args["max_periods"] = kwargs["limit"]
    return args


def _lockup_expiry_args(kwargs: dict[str, Any]) -> dict[str, Any]:
    args = _pick(kwargs, "code", "horizon_days")
    if "horizon_days" not in args and "days" in kwargs:
        args["horizon_days"] = kwargs["days"]
    return args
