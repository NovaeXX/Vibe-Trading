from datetime import datetime, timezone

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
    UnavailableMarketQuoteProvider,
)


NOW = datetime(2026, 7, 15, 2, 30, tzinfo=timezone.utc)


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


def test_jquants_uses_v2_api_and_marks_daily_quote_delayed() -> None:
    toyota = InstrumentId(market=MarketCode.JP, symbol="7203")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v2/equities/bars/daily"
        assert request.url.params["code"] == "7203"
        assert request.headers["x-api-key"] == "jquants-key"
        return httpx.Response(
            200,
            json={
                "data": [
                    {"Date": "2026-07-13", "Code": "72030", "C": 3000.0, "AdjC": 3000.0},
                    {"Date": "2026-07-14", "Code": "72030", "C": 3030.0, "AdjC": 3030.0},
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = JQuantsDailyQuoteProvider(
            api_key=SecretStr("jquants-key"),
            client=client,
            now=lambda: NOW,
        ).quotes([toyota])

    quote = result[instrument_key(toyota)]
    assert quote.value == 3030.0
    assert quote.change_pct == pytest.approx(1.0)
    assert quote.stamp.availability is DataAvailability.DELAYED


def test_jquants_old_free_plan_data_is_stale_and_missing_key_is_unavailable() -> None:
    toyota = InstrumentId(market=MarketCode.JP, symbol="7203")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {"Date": "2026-04-20", "Code": "72030", "C": 2900.0, "AdjC": 2900.0},
                    {"Date": "2026-04-21", "Code": "72030", "C": 2910.0, "AdjC": 2910.0},
                ],
            },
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
