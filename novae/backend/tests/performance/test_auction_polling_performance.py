from datetime import datetime, timezone
from time import perf_counter

from fastapi import FastAPI
from fastapi.testclient import TestClient

from novae_api.api.routes.auction import router
from novae_api.services.auction_runtime import (
    AuctionMarketPhase,
    AuctionRuntimeSnapshot,
)


class CachedRuntime:
    def __init__(self) -> None:
        self.refresh_calls = 0
        self.external_calls = 0
        self.value = AuctionRuntimeSnapshot(
            data={
                "strategy_version": "auction-board-v1.0.0",
                "phase": "closed",
                "rows": [],
                "warnings": [],
            },
            updated_at=datetime(2026, 8, 3, 8, 0, tzinfo=timezone.utc),
            phase=AuctionMarketPhase.CLOSED,
            next_refresh_seconds=300,
            degraded=False,
            last_error=None,
        )

    def snapshot(self) -> AuctionRuntimeSnapshot:
        return self.value

    def refresh_once(self) -> AuctionRuntimeSnapshot:
        self.refresh_calls += 1
        return self.value


def test_repeated_browser_polling_only_reads_cached_snapshot() -> None:
    application = FastAPI()
    application.include_router(router, prefix="/api/novae/v1")
    runtime = CachedRuntime()
    application.state.auction_runtime = runtime
    client = TestClient(application)

    started = perf_counter()
    responses = [
        client.get("/api/novae/v1/radar/auction")
        for _ in range(100)
    ]
    elapsed = perf_counter() - started

    assert all(response.status_code == 200 for response in responses)
    assert all(response.json()["phase"] == "closed" for response in responses)
    assert runtime.refresh_calls == 0
    assert runtime.external_calls == 0
    assert elapsed < 1.5
