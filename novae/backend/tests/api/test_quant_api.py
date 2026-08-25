from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient

from novae_api.api.routes.quant import QuantDashboardService, router
from novae_api.services.quant_runtime import RuntimeResult
from novae_api.storage.database import Database


def build_client(tmp_path, *, authorized=False, runtime=None):
    database = Database(tmp_path / "quant-api.db")
    database.initialize()
    application = FastAPI()
    application.include_router(router, prefix="/api/novae/v1")
    application.state.quant_dashboard_service = QuantDashboardService(
        database, strategy_version="a-stock-enhanced-v1.0.0"
    )
    application.state.job_authorizer = lambda request: authorized
    if runtime is not None:
        application.state.quant_runtime = runtime
    return TestClient(application)


def test_quant_dashboard_is_persisted_simulation_state(tmp_path):
    response = build_client(tmp_path).get("/api/novae/v1/quant")
    assert response.status_code == 200
    body = response.json()
    assert body["simulation"] is True
    assert len(body["accounts"]) == 3
    assert body["buyIntents"] == []
    assert body["pendingExits"] == []
    assert body["trades"] == []
    assert body["sourceHealth"]["state"] == "unavailable"


def test_unknown_strategy_version_returns_404(tmp_path):
    response = build_client(tmp_path).get(
        "/api/novae/v1/quant?strategy_version=missing"
    )
    assert response.status_code == 404


def test_manual_phase_run_requires_owner_authorization(tmp_path):
    response = build_client(tmp_path).post(
        "/api/novae/v1/quant/run/close", json={"tradeDate": "2026-08-25"}
    )
    assert response.status_code == 403


def test_authorized_phase_uses_existing_runtime_and_is_camel_case(tmp_path):
    class Runtime:
        def run_close(self, trade_date):
            return RuntimeResult(
                strategy_version="a-stock-enhanced-v1.0.0", phase="close",
                trade_date=trade_date, result_hash="a" * 64,
            )

    response = build_client(
        tmp_path, authorized=True, runtime=Runtime()
    ).post(
        "/api/novae/v1/quant/run/close", json={"tradeDate": "2026-08-25"}
    )
    assert response.status_code == 200
    assert response.json()["tradeDate"] == "2026-08-25"
    assert response.json()["strategyVersion"] == "a-stock-enhanced-v1.0.0"


def test_runtime_disabled_returns_409_after_authorization(tmp_path):
    response = build_client(tmp_path, authorized=True).post(
        "/api/novae/v1/quant/run/open", json={"tradeDate": date(2026, 8, 25).isoformat()}
    )
    assert response.status_code == 409
