from datetime import date

import httpx

from novae_api.providers.astock.cninfo import CninfoProvider
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.astock.ths import ThsProvider


def test_ths_hot_reason_is_normalized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "zx.10jqka.com.cn"
        return httpx.Response(
            200,
            json={
                "errocode": 0,
                "data": [
                    {
                        "code": "300750",
                        "name": "宁德时代",
                        "reason": "固态电池+储能",
                        "close": "268.50",
                        "zhangfu": "3.20",
                        "huanshou": "1.50",
                        "chengjiaoe": "4500000000",
                        "ddejingliang": "2.3",
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = ThsProvider(client=client).fetch_hot_reasons(date(2026, 7, 10))

    assert result.source == "ths"
    assert result.data[0].code == "300750"
    assert result.data[0].reason == "固态电池+储能"
    assert result.data[0].pct == 3.2


def test_ths_popularity_parser_preserves_rank_heat_and_tags() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "dq.10jqka.com.cn"
        assert request.url.params["stock_type"] == "a"
        assert request.url.params["type"] == "day"
        return httpx.Response(
            200,
            json={
                "status_code": 0,
                "data": {
                    "stock_list": [
                        {
                            "market": 33,
                            "code": "002428",
                            "rate": "3431555",
                            "rise_and_fall": 2.498,
                            "name": "云南锗业",
                            "hot_rank_chg": 3,
                            "tag": {
                                "concept_tag": ["光纤概念", "第三代半导体"],
                                "popularity_tag": "5天4板",
                            },
                            "order": 6,
                        }
                    ]
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = ThsProvider(client=client).fetch_popularity("day")

    assert result.data[0].rank == 6
    assert result.data[0].heat == 3_431_555
    assert result.data[0].rank_change == 3
    assert result.data[0].popularity_tag == "5天4板"
    assert result.data[0].concepts == ["光纤概念", "第三代半导体"]


def test_cninfo_uses_dynamic_org_id_and_returns_timezone() -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={"stockList": [{"code": "600519", "orgId": "gssh0600519"}]},
            )
        return httpx.Response(
            200,
            json={
                "announcements": [
                    {
                        "announcementId": "12345",
                        "announcementTitle": "2026年半年度业绩预告",
                        "announcementTypeName": "业绩预告",
                        "announcementTime": 1783699200000,
                        "adjunctUrl": "finalpage/2026-07-10/12345.PDF",
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = CninfoProvider(client=client).fetch_announcements(
            normalize_symbol("600519"), page_size=3
        )

    assert len(requests) == 2
    assert b"gssh0600519" in requests[1].content
    assert result.source == "cninfo"
    assert result.data[0].title == "2026年半年度业绩预告"
    assert result.data[0].published_at.tzinfo is not None
    assert (
        result.data[0].pdf_url
        == "https://static.cninfo.com.cn/finalpage/2026-07-10/12345.PDF"
    )


def test_cninfo_stock_universe_preserves_market_classification() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "stockList": [
                    {
                        "code": "600519",
                        "orgId": "gssh0600519",
                        "zwjc": "贵州茅台",
                        "listingDate": "2001-08-27",
                    },
                    {"code": "300750", "orgId": "gssz0300750", "zwjc": "宁德时代"},
                    {"code": "832000", "orgId": "gsbj0832000", "zwjc": "北交样本"},
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = CninfoProvider(client=client).fetch_stock_universe()

    assert [security.qualified for security in result.data] == [
        "600519.SH",
        "300750.SZ",
        "832000.BJ",
    ]
    assert [security.board for security in result.data] == ["main", "chinext", "beijing"]
    assert result.data[0].list_date == date(2001, 8, 27)


def test_cninfo_risk_search_batches_market_and_filters_requested_symbols() -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "totalpages": 1,
                "announcements": [
                    {
                        "secCode": "600000",
                        "announcementId": "risk-1",
                        "announcementTitle": "股东减持计划公告",
                        "announcementTypeName": "持股变动",
                        "announcementTime": 1783699200000,
                        "adjunctUrl": "finalpage/2026-07-10/risk-1.PDF",
                    },
                    {
                        "secCode": "000001",
                        "announcementId": "other-1",
                        "announcementTitle": "无关股票减持公告",
                        "announcementTime": 1783699200000,
                        "adjunctUrl": "finalpage/2026-07-10/other-1.PDF",
                    },
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = CninfoProvider(client=client)
        result = provider.fetch_risk_announcements(
            [normalize_symbol("600000")],
            start_date=date(2026, 7, 1),
            end_date=date(2026, 7, 10),
            keywords=("减持",),
        )
        cached = provider.fetch_risk_announcements(
            [normalize_symbol("600000")],
            start_date=date(2026, 7, 1),
            end_date=date(2026, 7, 10),
            keywords=("减持",),
        )

    assert len(requests) == 1
    assert cached is result
    assert set(result.data) == {"600000.SH"}
    assert [row.id for row in result.data["600000.SH"]] == ["risk-1"]
    assert result.data["600000.SH"][0].pdf_url.endswith("risk-1.PDF")
