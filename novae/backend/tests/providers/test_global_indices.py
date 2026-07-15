from datetime import datetime, timezone

import httpx
import pytest

from novae_api.models.global_observation import DataAvailability
from novae_api.models.instruments import MarketCode
from novae_api.providers.global_market.indices import MarketIndexProvider


NOW = datetime(2026, 7, 15, 15, 40, tzinfo=timezone.utc)


def test_market_index_provider_normalizes_tencent_sina_and_yahoo() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "qt.gtimg.cn":
            body = (
                'v_sh000001="1~上证指数~000001~3510.20~3482.34~3490.00~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~20260715150000~27.86~0.80";'
                'v_usIXIC="200~纳斯达克综合~IXIC~23120.50~23000.00~23010.00~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~2026-07-15 11:39:00~120.50~0.52";'
                'v_hkHSTECH="100~恒生科技指数~HSTECH~4740.49~4679.46~4716.18~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~2026/07/15 16:09:00~61.03~1.30";'
            )
            return httpx.Response(200, content=body.encode("gbk"))
        if request.url.host == "hq.sinajs.cn":
            return httpx.Response(
                200,
                content=(
                    'var hq_str_hf_CHA50CFD="15244.890,,15243.000,15244.000,15264.000,15200.000,23:39:51,15228.000,15227.000,934739,5,5,2026-07-15,富时中国A50期货,51869";\n'
                    'var hq_str_int_nikkei="日经指数,44946.64,-408.35,-0.90";\n'
                ).encode("gbk"),
            )
        if request.url.host == "query1.finance.yahoo.com":
            return httpx.Response(
                200,
                json={
                    "chart": {
                        "result": [{
                            "meta": {
                                "regularMarketPrice": 3215.4,
                                "chartPreviousClose": 3190.0,
                                "regularMarketTime": 1784119200,
                            },
                        }],
                        "error": None,
                    },
                },
            )
        raise AssertionError(f"unexpected request: {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = MarketIndexProvider(client=client, now=lambda: NOW).snapshot(
            [
                "shanghai",
                "hang-seng-tech",
                "nasdaq-composite",
                "ftse-a50",
                "nikkei-225",
                "kospi",
            ],
        )

    assert result["shanghai"].value == pytest.approx(3510.2)
    assert result["shanghai"].change_pct == pytest.approx(0.8)
    assert result["shanghai"].market is MarketCode.A
    assert result["hang-seng-tech"].value == pytest.approx(4740.49)
    assert result["nasdaq-composite"].market is MarketCode.US
    assert result["ftse-a50"].stamp.source == "sina"
    assert result["ftse-a50"].change_pct == pytest.approx((15244.89 / 15228.0 - 1) * 100)
    assert result["nikkei-225"].change_pct == pytest.approx(-0.9)
    assert result["kospi"].market is MarketCode.KR
    assert result["kospi"].change_pct == pytest.approx((3215.4 / 3190.0 - 1) * 100)


def test_market_index_provider_never_invents_values_for_bad_responses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "qt.gtimg.cn":
            return httpx.Response(200, content='v_sh000001="bad";'.encode("gbk"))
        if request.url.host == "hq.sinajs.cn":
            return httpx.Response(200, content=b"")
        return httpx.Response(200, json={"chart": {"result": [], "error": None}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = MarketIndexProvider(client=client, now=lambda: NOW).snapshot(
            ["shanghai", "ftse-a50", "kospi"],
        )

    assert all(item.value is None for item in result.values())
    assert all(item.stamp.availability is DataAvailability.UNAVAILABLE for item in result.values())
