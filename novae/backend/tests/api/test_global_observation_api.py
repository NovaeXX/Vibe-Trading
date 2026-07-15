from datetime import datetime, timezone

from fastapi.testclient import TestClient

from novae_api.main import app
from novae_api.models.global_observation import (
    AiIndustryCategory,
    DataAvailability,
    DataStamp,
    DataWarning,
    GlobalObservationSnapshot,
    IndustryConstituent,
    IndustryIndexDetail,
    IndustryIndexSummary,
)
from novae_api.models.instruments import InstrumentId, MarketCode


NOW = datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc)


def industry_summary() -> IndustryIndexSummary:
    return IndustryIndexSummary(
        id="cpo",
        name="CPO",
        value=1012.5,
        change_pct=1.25,
        unit="点",
        stamp=DataStamp(
            source="novae_basket:test",
            as_of=NOW,
            availability=DataAvailability.STALE,
            message="部分市场延迟",
        ),
        category="高速互联",
        method="novae_basket",
        markets=[MarketCode.US, MarketCode.A],
        coverage_pct=85,
        missing_markets=[MarketCode.US],
    )


def snapshot() -> GlobalObservationSnapshot:
    summary = industry_summary()
    return GlobalObservationSnapshot(
        generated_at=NOW,
        macro_factors=[],
        global_industries=[summary],
        ai_categories=[
            AiIndustryCategory(id="interconnect", name="高速互联", industries=[summary]),
        ],
        warnings=[
            DataWarning(
                scope="US",
                code="stale_cache_used",
                message="美股使用了上次成功数据",
            ),
        ],
    )


def detail() -> IndustryIndexDetail:
    return IndustryIndexDetail(
        summary=industry_summary(),
        constituents=[
            IndustryConstituent(
                instrument=InstrumentId(market=MarketCode.A, symbol="300308"),
                name="中际旭创",
                role="core",
                price=156.2,
                change_pct=2.1,
                weight=0.15,
                stamp=DataStamp(
                    source="tencent",
                    as_of=NOW,
                    availability=DataAvailability.LIVE,
                ),
            ),
        ],
    )


class StubGlobalObservationService:
    def __init__(self) -> None:
        self.refresh_values = []

    def get_snapshot(self, *, force_refresh: bool = False):
        self.refresh_values.append(force_refresh)
        return snapshot()

    def get_industry(self, industry_id: str, *, force_refresh: bool = False):
        self.refresh_values.append(force_refresh)
        if industry_id == "missing":
            raise KeyError(industry_id)
        return detail()


def test_global_observation_returns_partial_snapshot_with_http_200() -> None:
    service = StubGlobalObservationService()
    app.state.global_observation_service = service
    try:
        response = TestClient(app).get(
            "/api/novae/v1/global-observation?refresh=true",
        )
    finally:
        del app.state.global_observation_service

    assert response.status_code == 200
    payload = response.json()
    assert payload["global_industries"][0]["id"] == "cpo"
    assert payload["warnings"][0]["code"] == "stale_cache_used"
    assert service.refresh_values == [True]


def test_global_observation_industry_detail_and_missing_id() -> None:
    service = StubGlobalObservationService()
    app.state.global_observation_service = service
    try:
        client = TestClient(app)
        response = client.get(
            "/api/novae/v1/global-observation/industries/cpo",
        )
        missing = client.get(
            "/api/novae/v1/global-observation/industries/missing",
        )
    finally:
        del app.state.global_observation_service

    assert response.status_code == 200
    assert response.json()["constituents"][0]["name"] == "中际旭创"
    assert missing.status_code == 404

