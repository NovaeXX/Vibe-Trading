from collections.abc import Callable
from datetime import date, datetime, timezone
from typing import Any

import httpx

from novae_api.models.fundamentals import FinancialSnapshot
from novae_api.providers.astock.mootdx import _number, _records, tdx_client
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import ProviderResult, SourceTimeout, SourceUnavailable

SINA_FINANCE_URL = (
    "https://quotes.sina.cn/cn/api/openapi.php/"
    "CompanyFinanceService.getFinanceReport2022"
)


def _compact_date(value) -> date | None:
    raw = str(value or "").strip().replace("-", "")
    try:
        return datetime.strptime(raw, "%Y%m%d").date()
    except ValueError:
        return None


def _value(value) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    raw = str(value).strip().replace(",", "").replace("%", "")
    if raw.startswith("(") and raw.endswith(")"):
        raw = f"-{raw[1:-1]}"
    try:
        return float(raw)
    except ValueError:
        return None


def _sum_known(*values: float | None) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) if known else None


class MootdxFinancialProvider:
    name = "mootdx"

    def __init__(self, *, client_factory: Callable[[], object] = tdx_client) -> None:
        self._client_factory = client_factory
        self._client = None

    def _get_client(self):
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    def fetch(self, symbol: AStockSymbol) -> ProviderResult[FinancialSnapshot]:
        try:
            raw = self._get_client().finance(symbol=symbol.code)
        except Exception as error:
            raise SourceUnavailable(f"mootdx financial request failed: {error}") from error
        records = _records(raw)
        row = next(
            (item for item in records if str(item.get("code") or "") == symbol.code),
            records[0] if records else None,
        )
        if row is None:
            raise SourceUnavailable(f"mootdx returned no financial data: {symbol.qualified}")
        current_liabilities = _number(row.get("liudongfuzhai"))
        long_liabilities = _number(row.get("changqifuzhai"))
        snapshot = FinancialSnapshot(
            financial_periods=1,
            revenue=_number(row.get("zhuyingshouru")),
            net_profit=_number(row.get("jinglirun")),
            operating_cash_flow=_number(row.get("jingyingxianjinliu")),
            total_assets=_number(row.get("zongzichan")),
            total_liabilities=_sum_known(current_liabilities, long_liabilities),
            current_assets=_number(row.get("liudongzichan")),
            current_liabilities=current_liabilities,
            equity=_number(row.get("jingzichan")),
            ipo_date=_compact_date(row.get("ipo_date")),
            industry_code=(
                str(row.get("industry")) if row.get("industry") is not None else None
            ),
        )
        if all(
            value is None
            for value in (
                snapshot.revenue,
                snapshot.net_profit,
                snapshot.total_assets,
                snapshot.equity,
            )
        ):
            raise SourceUnavailable(f"mootdx financial data is empty: {symbol.qualified}")
        return ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=snapshot,
        )


class SinaFinancialProvider:
    name = "sina"

    def __init__(self, *, client: httpx.Client | None = None, timeout: float = 15.0) -> None:
        self._client = client or httpx.Client(
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
        )
        self._owns_client = client is None
        self._timeout = timeout

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch(
        self,
        symbol: AStockSymbol,
        *,
        num_periods: int = 8,
    ) -> ProviderResult[FinancialSnapshot]:
        paper_code = f"{symbol.exchange.value.lower()}{symbol.code}"
        reports: dict[str, dict[str, dict[str, Any]]] = {}
        warnings: list[str] = []
        for report_type in ("lrb", "fzb", "llb"):
            try:
                response = self._client.get(
                    SINA_FINANCE_URL,
                    params={
                        "paperCode": paper_code,
                        "source": report_type,
                        "type": "0",
                        "page": "1",
                        "num": str(num_periods),
                    },
                    timeout=self._timeout,
                )
                response.raise_for_status()
                payload = response.json()
                raw_reports = (
                    ((payload.get("result") or {}).get("data") or {}).get("report_list")
                    or {}
                )
                reports[report_type] = self._normalize_reports(raw_reports, num_periods)
            except httpx.TimeoutException:
                warnings.append(f"sina {report_type} request timed out")
            except (httpx.HTTPError, ValueError, TypeError) as error:
                warnings.append(f"sina {report_type} request failed: {error}")

        available = [report for report in reports.values() if report]
        if not available:
            if any("timed out" in warning for warning in warnings):
                raise SourceTimeout("sina financial statements timed out")
            raise SourceUnavailable("sina returned no financial statements")
        periods = sorted({period for report in available for period in report}, reverse=True)
        latest_period = periods[0]
        income = reports.get("lrb", {}).get(latest_period, {})
        balance = reports.get("fzb", {}).get(latest_period, {})
        cashflow = reports.get("llb", {}).get(latest_period, {})

        revenue_item = self._pick(income, "营业收入", "营业总收入")
        profit_item = self._pick(
            income,
            "归属于母公司所有者的净利润",
            "归属于母公司股东的净利润",
            "净利润",
        )
        snapshot = FinancialSnapshot(
            report_period=_compact_date(latest_period),
            financial_periods=max(len(report) for report in available),
            revenue=self._item_value(revenue_item),
            revenue_yoy=self._item_yoy(revenue_item),
            operating_cost=self._item_value(self._pick(income, "营业成本")),
            net_profit=self._item_value(profit_item),
            net_profit_yoy=self._item_yoy(profit_item),
            operating_cash_flow=self._item_value(
                self._pick(cashflow, "经营活动产生的现金流量净额")
            ),
            total_assets=self._item_value(self._pick(balance, "资产总计")),
            total_liabilities=self._item_value(self._pick(balance, "负债合计")),
            current_assets=self._item_value(self._pick(balance, "流动资产合计")),
            current_liabilities=self._item_value(self._pick(balance, "流动负债合计")),
            equity=self._item_value(
                self._pick(
                    balance,
                    "归属于母公司所有者权益合计",
                    "归属于母公司股东权益合计",
                    "所有者权益合计",
                )
            ),
            rd_expense=self._item_value(self._pick(income, "研发费用")),
        )
        return ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=snapshot,
            warnings=tuple(warnings),
        )

    @staticmethod
    def _normalize_reports(raw_reports: dict, limit: int) -> dict[str, dict[str, dict]]:
        normalized: dict[str, dict[str, dict]] = {}
        for period in sorted(raw_reports, reverse=True)[:limit]:
            raw = raw_reports.get(period) or {}
            items = {}
            for item in raw.get("data") or []:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("item_title") or "").strip()
                if title:
                    items[title] = item
            normalized[str(period)] = items
        return normalized

    @staticmethod
    def _pick(items: dict[str, dict], *aliases: str) -> dict | None:
        for alias in aliases:
            if alias in items:
                return items[alias]
        return None

    @staticmethod
    def _item_value(item: dict | None) -> float | None:
        return _value(item.get("item_value")) if item else None

    @staticmethod
    def _item_yoy(item: dict | None) -> float | None:
        return _value(item.get("item_tongbi")) if item else None

