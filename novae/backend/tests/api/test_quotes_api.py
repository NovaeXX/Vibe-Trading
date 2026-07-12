from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from novae_api.main import app
from novae_api.models.common import CacheState, DataMeta, MarketPhase
from novae_api.models.market import LiveQuoteBatch

SHANGHAI = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 7, 13, 10, 0, tzinfo=SHANGHAI)


class StubQuoteService:
    def __init__(self) -> None:
        self.calls = []

    def get_quotes(self, symbols, *, force_refresh: bool = False):
        self.calls.append([symbol.qualified for symbol in symbols])
        return LiveQuoteBatch(
            meta=DataMeta(
                source="tencent",
                as_of=NOW,
                trade_date=date(2026, 7, 13),
                market_phase=MarketPhase.INTRADAY,
                cache_state=CacheState.FRESH,
            ),
            requested_count=len(symbols),
            quotes=[],
            missing_symbols=[symbol.qualified for symbol in symbols],
        )


def test_quotes_api_normalizes_and_deduplicates_symbols() -> None:
    service = StubQuoteService()
    app.state.live_quote_service = service
    try:
        response = TestClient(app).get(
            "/api/novae/v1/quotes?symbols=600519,000001,600519"
        )
    finally:
        del app.state.live_quote_service

    assert response.status_code == 200
    assert service.calls == [["600519.SH", "000001.SZ"]]
    assert response.json()["requested_count"] == 2


def test_quotes_api_rejects_invalid_or_excessive_symbols() -> None:
    service = StubQuoteService()
    app.state.live_quote_service = service
    client = TestClient(app)
    try:
        invalid = client.get("/api/novae/v1/quotes?symbols=not-a-stock")
        excessive = client.get(
            "/api/novae/v1/quotes?symbols="
            + ",".join(f"600{index:03d}" for index in range(101))
        )
    finally:
        del app.state.live_quote_service

    assert invalid.status_code == 422
    assert excessive.status_code == 422
    assert service.calls == []
