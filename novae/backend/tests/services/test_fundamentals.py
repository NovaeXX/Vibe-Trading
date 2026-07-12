from datetime import date

import httpx

from novae_api.models.market import Quote
from novae_api.providers.astock.fundamentals import (
    MootdxFinancialProvider,
    SinaFinancialProvider,
)
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.services.fundamentals import FundamentalsService


class FakeFinanceClient:
    def finance(self, *, symbol: str):
        return [
            {
                "code": symbol,
                "ipo_date": 20010827,
                "zongzichan": 1000,
                "liudongzichan": 300,
                "liudongfuzhai": 200,
                "changqifuzhai": 100,
                "jingzichan": 700,
                "zhuyingshouru": 500,
                "jinglirun": 80,
                "jingyingxianjinliu": 100,
            }
        ]


def test_mootdx_financial_snapshot_keeps_unavailable_fields_null() -> None:
    provider = MootdxFinancialProvider(client_factory=lambda: FakeFinanceClient())

    result = provider.fetch(normalize_symbol("600519"))

    assert result.data.revenue == 500
    assert result.data.total_liabilities == 300
    assert result.data.operating_cost is None
    assert result.data.revenue_yoy is None
    assert result.data.ipo_date == date(2001, 8, 27)


def sina_payload(report_type: str) -> dict:
    latest = {
        "lrb": [
            {"item_title": "营业收入", "item_value": "200", "item_tongbi": "25%"},
            {"item_title": "营业成本", "item_value": "100"},
            {
                "item_title": "归属于母公司所有者的净利润",
                "item_value": "40",
                "item_tongbi": "30",
            },
            {"item_title": "研发费用", "item_value": "10"},
        ],
        "fzb": [
            {"item_title": "资产总计", "item_value": "1000"},
            {"item_title": "负债合计", "item_value": "400"},
            {"item_title": "流动资产合计", "item_value": "300"},
            {"item_title": "流动负债合计", "item_value": "200"},
            {"item_title": "所有者权益合计", "item_value": "600"},
        ],
        "llb": [
            {"item_title": "经营活动产生的现金流量净额", "item_value": "50"},
        ],
    }[report_type]
    older = [dict(item, item_value="100") for item in latest]
    return {
        "result": {
            "data": {
                "report_list": {
                    "20260331": {"data": latest},
                    "20250331": {"data": older},
                }
            }
        }
    }


def test_sina_three_statements_are_merged_with_yoy_values() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=sina_payload(request.url.params["source"]))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = SinaFinancialProvider(client=client).fetch(normalize_symbol("600519"))

    assert result.data.report_period == date(2026, 3, 31)
    assert result.data.financial_periods == 2
    assert result.data.revenue_yoy == 25
    assert result.data.net_profit_yoy == 30
    assert result.data.operating_cash_flow == 50
    assert result.data.total_liabilities == 400


def test_fundamental_profile_uses_fixed_financial_ratios() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=sina_payload(request.url.params["source"]))

    quick = MootdxFinancialProvider(client_factory=lambda: FakeFinanceClient())
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        service = FundamentalsService(
            quick_provider=quick,
            deep_provider=SinaFinancialProvider(client=client),
        )
        result = service.deep(
            normalize_symbol("600519"),
            Quote(
                code="600519",
                exchange="SH",
                name="贵州茅台",
                price=1200,
                pe_ttm=28,
                pb=4,
                market_cap=1_500_000_000_000,
            ),
        )

    profile = result.data
    assert profile.gross_margin == 50
    assert profile.net_margin == 20
    assert profile.debt_ratio == 40
    assert profile.current_ratio == 1.5
    assert profile.ocf_to_profit == 125
    assert profile.rd_ratio == 5
    assert profile.roe == 26.67

