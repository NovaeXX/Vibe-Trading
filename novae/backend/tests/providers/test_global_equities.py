from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import SecretStr

from novae_api.models.global_observation import DataAvailability
from novae_api.models.instruments import InstrumentId, MarketCode
from novae_api.models.market import Quote
from novae_api.providers.base import ProviderResult
from novae_api.providers.global_market.base import instrument_key
from novae_api.providers.global_market.equities import (
    AStockGlobalQuoteProvider,
    AlpacaIexQuoteProvider,
    JQuantsDailyQuoteProvider,
    TencentGlobalQuoteProvider,
    UnavailableMarketQuoteProvider,
)


NOW = datetime(2026, 7, 15, 2, 30, tzinfo=timezone.utc)


def test_tencent_global_normalizes_us_jp_and_kr_quotes_without_credentials() -> None:
    nvda = InstrumentId(market=MarketCode.US, symbol="NVDA")
    toyota = InstrumentId(market=MarketCode.JP, symbol="7203")
    samsung = InstrumentId(market=MarketCode.KR, symbol="005930")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/q=usNVDA,jp7203,kr005930"
        body = (
            'v_usNVDA="200~NVIDIA~NVDA~190.50~185.00~188.00~100~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~2026-07-14 16:00:00~0~2.97297";'
            'v_jp7203="100~Toyota~7203~2875.50~2839.00~2840.00~100~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~2026-07-15 11:29:00~0~1.28566";'
            'v_kr005930="100~Samsung~005930~279500~263000~265000~100~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~2026-07-15 11:29:00~0~6.27376";'
        )
        return httpx.Response(200, content=body.encode("gbk"))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = TencentGlobalQuoteProvider(client=client, now=lambda: NOW).quotes(
            [nvda, toyota, samsung],
        )

    assert result[instrument_key(nvda)].value == 190.5
    assert result[instrument_key(nvda)].change_pct == pytest.approx((190.5 / 185 - 1) * 100)
    assert result[instrument_key(nvda)].unit == "USD"
    assert result[instrument_key(nvda)].stamp.availability is DataAvailability.DELAYED
    assert result[instrument_key(toyota)].value == 2875.5
    assert result[instrument_key(toyota)].unit == "JPY"
    assert result[instrument_key(toyota)].stamp.availability is DataAvailability.LIVE
    assert result[instrument_key(samsung)].value == 279500
    assert result[instrument_key(samsung)].unit == "KRW"
    assert result[instrument_key(samsung)].stamp.availability is DataAvailability.LIVE


def test_tencent_global_marks_only_missing_or_malformed_symbols_unavailable() -> None:
    nvda = InstrumentId(market=MarketCode.US, symbol="NVDA")
    amd = InstrumentId(market=MarketCode.US, symbol="AMD")
    toyota = InstrumentId(market=MarketCode.JP, symbol="7203")

    def handler(_request: httpx.Request) -> httpx.Response:
        body = (
            'v_usNVDA="200~NVIDIA~NVDA~190.50~185.00~188.00~100~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~2026-07-14 16:00:00~0~2.97297";'
            'v_usAMD="200~AMD~AMD~not-a-price~180.00";'
        )
        return httpx.Response(200, content=body.encode("gbk"))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = TencentGlobalQuoteProvider(client=client, now=lambda: NOW).quotes(
            [nvda, amd, toyota],
        )

    assert result[instrument_key(nvda)].value == 190.5
    assert result[instrument_key(amd)].stamp.availability is DataAvailability.UNAVAILABLE
    assert result[instrument_key(toyota)].stamp.availability is DataAvailability.UNAVAILABLE


def test_alpaca_iex_normalizes_snapshot_and_marks_partial_feed() -> None:
    instrument = InstrumentId(market=MarketCode.US, symbol="NVDA")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v2/stocks/snapshots"
        assert request.url.params["feed"] == "iex"
        assert request.headers["APCA-API-KEY-ID"] == "alpaca-key"
        assert request.headers["APCA-API-SECRET-KEY"] == "alpaca-secret"
        return httpx.Response(
            200,
            json={
                "NVDA": {
                    "latestTrade": {"p": 190.5, "t": "2026-07-15T02:29:30Z"},
                    "dailyBar": {"c": 190.4, "t": "2026-07-15T00:00:00Z"},
                    "prevDailyBar": {"c": 185.0, "t": "2026-07-14T00:00:00Z"},
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = AlpacaIexQuoteProvider(
            api_key_id=SecretStr("alpaca-key"),
            api_secret_key=SecretStr("alpaca-secret"),
            client=client,
            now=lambda: NOW,
        ).quotes([instrument])

    quote = result[instrument_key(instrument)]
    assert quote.value == 190.5
    assert quote.change_pct == pytest.approx((190.5 / 185.0 - 1) * 100)
    assert quote.stamp.availability is DataAvailability.LIVE
    assert "IEX" in (quote.stamp.message or "")


def test_alpaca_missing_credentials_and_missing_symbol_are_unavailable() -> None:
    nvda = InstrumentId(market=MarketCode.US, symbol="NVDA")

    def missing_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(missing_handler)) as client:
        missing = AlpacaIexQuoteProvider(
            api_key_id=SecretStr("key"),
            api_secret_key=SecretStr("secret"),
            client=client,
            now=lambda: NOW,
        ).quotes([nvda])
    without_key = AlpacaIexQuoteProvider(now=lambda: NOW).quotes([nvda])

    assert missing[instrument_key(nvda)].stamp.availability is DataAvailability.UNAVAILABLE
    assert without_key[instrument_key(nvda)].stamp.availability is DataAvailability.UNAVAILABLE


def test_alpaca_nonfinite_price_is_unavailable() -> None:
    nvda = InstrumentId(market=MarketCode.US, symbol="NVDA")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "NVDA": {
                    "latestTrade": {"p": "Infinity", "t": "2026-07-15T02:29:30Z"},
                    "prevDailyBar": {"c": 185.0},
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = AlpacaIexQuoteProvider(
            api_key_id=SecretStr("key"),
            api_secret_key=SecretStr("secret"),
            client=client,
            now=lambda: NOW,
        ).quotes([nvda])

    assert result[instrument_key(nvda)].stamp.availability is DataAvailability.UNAVAILABLE


def test_alpaca_uses_price_and_timestamp_from_the_same_snapshot_record() -> None:
    nvda = InstrumentId(market=MarketCode.US, symbol="NVDA")
    minute_at = NOW - timedelta(minutes=25)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "NVDA": {
                    "latestTrade": {"p": "invalid", "t": "2026-07-15T02:29:50Z"},
                    "minuteBar": {"c": 190.0, "t": minute_at.isoformat()},
                    "prevDailyBar": {"c": 185.0},
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = AlpacaIexQuoteProvider(
            api_key_id=SecretStr("key"),
            api_secret_key=SecretStr("secret"),
            client=client,
            now=lambda: NOW,
        ).quotes([nvda])

    quote = result[instrument_key(nvda)]
    assert quote.value == 190.0
    assert quote.stamp.as_of == minute_at
    assert quote.stamp.availability is DataAvailability.STALE


def test_alpaca_rejects_boolean_price_and_nonfinite_change() -> None:
    boolean_price = InstrumentId(market=MarketCode.US, symbol="BOOL")
    infinite_change = InstrumentId(market=MarketCode.US, symbol="INF")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "BOOL": {
                    "latestTrade": {"p": True, "t": "2026-07-15T02:29:30Z"},
                    "prevDailyBar": {"c": 1.0},
                },
                "INF": {
                    "latestTrade": {"p": 1e308, "t": "2026-07-15T02:29:30Z"},
                    "prevDailyBar": {"c": 1e-308},
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = AlpacaIexQuoteProvider(
            api_key_id=SecretStr("key"),
            api_secret_key=SecretStr("secret"),
            client=client,
            now=lambda: NOW,
        ).quotes([boolean_price, infinite_change])

    assert result[instrument_key(boolean_price)].stamp.availability is DataAvailability.UNAVAILABLE
    assert result[instrument_key(infinite_change)].stamp.availability is DataAvailability.UNAVAILABLE


def test_alpaca_rejects_future_quotes_and_does_not_follow_secret_bearing_redirects() -> None:
    future = InstrumentId(market=MarketCode.US, symbol="FUTURE")
    redirected = InstrumentId(market=MarketCode.US, symbol="REDIRECT")

    def future_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "FUTURE": {
                    "latestTrade": {
                        "p": 100.0,
                        "t": (NOW + timedelta(minutes=10)).isoformat(),
                    },
                    "prevDailyBar": {"c": 99.0},
                },
            },
        )

    seen: list[httpx.Request] = []

    def redirect_handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(307, headers={"location": "https://redirect.invalid/data"})
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(future_handler)) as client:
        future_result = AlpacaIexQuoteProvider(
            api_key_id=SecretStr("key"),
            api_secret_key=SecretStr("secret"),
            client=client,
            now=lambda: NOW,
        ).quotes([future])
    with httpx.Client(
        transport=httpx.MockTransport(redirect_handler),
        follow_redirects=True,
    ) as client:
        redirect_result = AlpacaIexQuoteProvider(
            api_key_id=SecretStr("key"),
            api_secret_key=SecretStr("secret"),
            client=client,
            now=lambda: NOW,
        ).quotes([redirected])

    assert future_result[instrument_key(future)].stamp.availability is DataAvailability.UNAVAILABLE
    assert redirect_result[instrument_key(redirected)].stamp.availability is DataAvailability.UNAVAILABLE
    assert len(seen) == 1


def test_jquants_batches_all_symbols_by_date_and_marks_daily_quote_delayed() -> None:
    toyota = InstrumentId(market=MarketCode.JP, symbol="7203")
    sony = InstrumentId(market=MarketCode.JP, symbol="6758")
    requested_dates: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v2/equities/bars/daily"
        assert "code" not in request.url.params
        assert request.headers["x-api-key"] == "jquants-key"
        requested_dates.append(request.url.params["date"])
        rows = {
            "20260714": [
                {"Date": "2026-07-14", "Code": "72030", "C": 3030.0, "AdjC": 3030.0},
                {"Date": "2026-07-14", "Code": "67580", "C": 4200.0, "AdjC": 4200.0},
            ],
            "20260713": [
                {"Date": "2026-07-13", "Code": "72030", "C": 3000.0, "AdjC": 3000.0},
                {"Date": "2026-07-13", "Code": "67580", "C": 4100.0, "AdjC": 4100.0},
            ],
        }
        return httpx.Response(
            200,
            json={"data": rows.get(request.url.params["date"], [])},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = JQuantsDailyQuoteProvider(
            api_key=SecretStr("jquants-key"),
            client=client,
            now=lambda: NOW,
        ).quotes([toyota, sony])

    quote = result[instrument_key(toyota)]
    assert quote.value == 3030.0
    assert quote.change_pct == pytest.approx(1.0)
    assert quote.stamp.availability is DataAvailability.DELAYED
    assert result[instrument_key(sony)].change_pct == pytest.approx((4200 / 4100 - 1) * 100)
    assert requested_dates == ["20260714", "20260713"]


def test_jquants_falls_back_to_free_plan_window_with_at_most_five_requests() -> None:
    toyota = InstrumentId(market=MarketCode.JP, symbol="7203")
    requested_dates: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_dates.append(request.url.params["date"])
        rows = {
            "20260421": [
                {"Date": "2026-04-21", "Code": "72030", "C": 2910.0, "AdjC": 2910.0},
            ],
            "20260420": [
                {"Date": "2026-04-20", "Code": "72030", "C": 2900.0, "AdjC": 2900.0},
            ],
        }
        return httpx.Response(
            200,
            json={"data": rows.get(request.url.params["date"], [])},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        stale = JQuantsDailyQuoteProvider(
            api_key=SecretStr("free-key"),
            client=client,
            now=lambda: NOW,
        ).quotes([toyota])
    unavailable = JQuantsDailyQuoteProvider(now=lambda: NOW).quotes([toyota])

    assert stale[instrument_key(toyota)].stamp.availability is DataAvailability.STALE
    assert unavailable[instrument_key(toyota)].stamp.availability is DataAvailability.UNAVAILABLE
    assert requested_dates == ["20260714", "20260713", "20260421", "20260420"]
    assert len(requested_dates) <= 5


def test_a_stock_adapter_reuses_existing_quote_router() -> None:
    instrument = InstrumentId(market=MarketCode.A, symbol="600519")

    class Router:
        def fetch_quotes(self, symbols):
            assert symbols == ["600519"]
            return ProviderResult(
                source="tencent",
                as_of=NOW,
                data={
                    "600519.SH": Quote(
                        code="600519",
                        exchange="SH",
                        name="贵州茅台",
                        price=1510.0,
                        pct=1.2,
                        timestamp=NOW,
                    ),
                },
            )

    result = AStockGlobalQuoteProvider(router=Router(), now=lambda: NOW).quotes([instrument])

    quote = result[instrument_key(instrument)]
    assert quote.value == 1510.0
    assert quote.change_pct == 1.2
    assert quote.stamp.source == "tencent"
    assert quote.stamp.availability is DataAvailability.LIVE


def test_korean_market_without_licensed_provider_is_explicitly_unavailable() -> None:
    samsung = InstrumentId(market=MarketCode.KR, symbol="005930")
    provider = UnavailableMarketQuoteProvider(
        market=MarketCode.KR,
        source="krx",
        message="未配置韩国市场授权数据源",
    )

    result = provider.quotes([samsung])

    assert result[instrument_key(samsung)].value is None
    assert result[instrument_key(samsung)].stamp.availability is DataAvailability.UNAVAILABLE
    assert result[instrument_key(samsung)].stamp.message == "未配置韩国市场授权数据源"
