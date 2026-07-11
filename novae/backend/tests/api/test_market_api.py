from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from novae_api.main import app
from novae_api.models.common import CacheState, DataMeta, MarketPhase
from novae_api.models.market import DataMode, MarketOverview, SectionState


class StubMarketOverviewService:
    def __init__(self, overview: MarketOverview) -> None:
        self.overview = overview
        self.force_refresh_values = []

    def get_overview(self, *, force_refresh: bool = False) -> MarketOverview:
        self.force_refresh_values.append(force_refresh)
        return self.overview


def partial_overview() -> MarketOverview:
    as_of = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)
    return MarketOverview(
        meta=DataMeta(
            source="tencent+eastmoney",
            as_of=as_of,
            trade_date=date(2026, 7, 10),
            market_phase=MarketPhase.AFTER_CLOSE,
            cache_state=CacheState.STALE,
            warnings=["concepts unavailable"],
        ),
        data_mode=DataMode.OFFICIAL_CLOSE,
        indices=[],
        industries=[],
        concepts=[],
        sentiment=None,
        sections={
            "indices": SectionState.FRESH,
            "industries": SectionState.FRESH,
            "concepts": SectionState.UNAVAILABLE,
            "sentiment": SectionState.UNAVAILABLE,
        },
    )


def test_market_overview_api_returns_partial_data_with_http_200() -> None:
    service = StubMarketOverviewService(partial_overview())
    app.state.market_overview_service = service
    try:
        response = TestClient(app).get("/api/novae/v1/market/overview?refresh=true")
    finally:
        del app.state.market_overview_service

    assert response.status_code == 200
    payload = response.json()
    assert payload["data_mode"] == "official_close"
    assert payload["sections"]["concepts"] == "unavailable"
    assert payload["meta"]["warnings"] == ["concepts unavailable"]
    assert service.force_refresh_values == [True]
