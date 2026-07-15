from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace
import time

from fastapi.testclient import TestClient

from novae_api.main import app
from novae_api.api.routes import global_observation as route_module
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
        self.categories = []

    def get_snapshot(self, *, force_refresh: bool = False):
        self.refresh_values.append(force_refresh)
        return snapshot()

    def get_industry(
        self,
        industry_id: str,
        *,
        category: str | None = None,
        force_refresh: bool = False,
    ):
        self.refresh_values.append(force_refresh)
        self.categories.append(category)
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
            "/api/novae/v1/global-observation/industries/cpo?category=高速互联",
        )
        missing = client.get(
            "/api/novae/v1/global-observation/industries/missing",
        )
    finally:
        del app.state.global_observation_service

    assert response.status_code == 200
    assert response.json()["constituents"][0]["name"] == "中际旭创"
    assert missing.status_code == 404
    assert service.categories == ["高速互联", None]


def test_service_is_created_once_when_first_requests_arrive_together(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    instances = []

    def create_service():
        time.sleep(0.05)
        service = object()
        instances.append(service)
        return service

    monkeypatch.setattr(route_module, "create_global_observation_service", create_service)

    with ThreadPoolExecutor(max_workers=2) as executor:
        services = list(
            executor.map(
                lambda _index: route_module.get_global_observation_service(request),
                range(2),
            ),
        )

    assert len(instances) == 1
    assert services[0] is services[1]


def test_service_factory_uses_one_tencent_provider_for_us_jp_and_kr(
    monkeypatch,
    tmp_path,
) -> None:
    global_provider = object()
    a_stock_provider = object()
    macro_provider = object()
    sina_macro_provider = object()
    composite_macro_provider = object()
    monkeypatch.setattr(
        route_module,
        "get_settings",
        lambda: SimpleNamespace(
            database_path=tmp_path / "novae.db",
            global_market_timeout_seconds=9,
            fred_api_key=None,
        ),
    )
    monkeypatch.setattr(route_module, "EastmoneyClient", lambda: object())
    monkeypatch.setattr(route_module, "EastmoneyQuoteProvider", lambda **_kwargs: object())
    monkeypatch.setattr(route_module, "MootdxQuoteProvider", lambda: object())
    monkeypatch.setattr(route_module, "TencentQuoteProvider", lambda: object())
    monkeypatch.setattr(route_module, "AStockRouter", lambda **_kwargs: object())
    monkeypatch.setattr(
        route_module,
        "AStockGlobalQuoteProvider",
        lambda **_kwargs: a_stock_provider,
    )
    monkeypatch.setattr(
        route_module,
        "TencentGlobalQuoteProvider",
        lambda **_kwargs: global_provider,
    )
    monkeypatch.setattr(
        route_module,
        "FredMacroProvider",
        lambda **_kwargs: macro_provider,
    )
    monkeypatch.setattr(
        route_module,
        "SinaMacroProvider",
        lambda **_kwargs: sina_macro_provider,
    )
    monkeypatch.setattr(
        route_module,
        "CompositeMacroProvider",
        lambda **kwargs: (
            composite_macro_provider
            if kwargs == {"fred": macro_provider, "sina": sina_macro_provider}
            else None
        ),
    )

    service = route_module.create_global_observation_service()

    assert service._quote_providers[MarketCode.A] is a_stock_provider
    assert service._quote_providers[MarketCode.US] is global_provider
    assert service._quote_providers[MarketCode.JP] is global_provider
    assert service._quote_providers[MarketCode.KR] is global_provider
    assert service._macro_provider is composite_macro_provider
