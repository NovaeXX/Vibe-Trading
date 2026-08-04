from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from novae_api.api.routes.auction import router
from novae_api.models.auction import AuctionPerformance
from novae_api.services.auction_runtime import (
    AuctionMarketPhase,
    AuctionRuntimeSnapshot,
)


class FakeRuntime:
    def __init__(self) -> None:
        self.external_calls = 0
        self.refresh_calls = 0
        self.value = AuctionRuntimeSnapshot(
            data={
                "strategy_version": "auction-board-v1.0.0",
                "rows": [{"signal": {"code": "600000"}}],
            },
            updated_at=datetime(2026, 8, 3, 1, 30, tzinfo=timezone.utc),
            phase=AuctionMarketPhase.OPEN_EXECUTION,
            next_refresh_seconds=1,
            degraded=False,
            last_error=None,
        )

    def snapshot(self):
        return self.value

    def refresh_once(self):
        self.refresh_calls += 1
        return self.value


class FakeStore:
    def list_signals(self, *, trade_date=None, strategy_version=None):
        return []


class FakePerformance:
    def summarize(self, strategy_version):
        return AuctionPerformance(
            strategy_version=strategy_version,
            formal_signal_count=0,
            triggered_signal_count=0,
            execution_sample_count=0,
            baseline_sample_count=0,
            covered_trade_days=0,
            ready=False,
            cancel_count=0,
            untradeable_count=0,
        )


def build_client(*, authorized: bool = False) -> tuple[TestClient, FakeRuntime]:
    application = FastAPI()
    application.include_router(router, prefix="/api/novae/v1")
    runtime = FakeRuntime()
    application.state.auction_runtime = runtime
    application.state.auction_signal_store = FakeStore()
    application.state.auction_performance_service = FakePerformance()
    application.state.job_authorizer = lambda request: authorized
    return TestClient(application), runtime


def test_read_auction_returns_cached_snapshot_without_provider_call() -> None:
    client, runtime = build_client()

    response = client.get("/api/novae/v1/radar/auction")

    assert response.status_code == 200
    assert response.json()["data"]["strategy_version"] == "auction-board-v1.0.0"
    assert response.json()["recommended_poll_ms"] == 1000
    assert runtime.external_calls == 0
    assert runtime.refresh_calls == 0


def test_performance_returns_strategy_level_sample_progress() -> None:
    client, _ = build_client()

    response = client.get("/api/novae/v1/radar/auction/performance")

    assert response.status_code == 200
    assert response.json()["strategy_version"] == "auction-board-v1.1.0"
    assert response.json()["ready"] is False
    assert "symbol" not in response.json()


def test_unknown_auction_detail_returns_404() -> None:
    client, _ = build_client()

    response = client.get("/api/novae/v1/radar/auction/600000")

    assert response.status_code == 404


def test_manual_refresh_requires_authorization() -> None:
    client, runtime = build_client()

    response = client.post("/api/novae/v1/radar/auction/refresh")

    assert response.status_code == 403
    assert runtime.refresh_calls == 0


def test_authorized_manual_refresh_uses_single_server_runtime() -> None:
    client, runtime = build_client(authorized=True)

    response = client.post("/api/novae/v1/radar/auction/refresh")

    assert response.status_code == 200
    assert runtime.refresh_calls == 1
