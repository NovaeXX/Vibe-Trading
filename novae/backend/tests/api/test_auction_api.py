from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
from novae_api.api.routes.auction import router
from novae_api.models.auction import (
    AuctionCandidate,
    AuctionDragonTigerState,
    AuctionObservation,
    AuctionObservationBreakdown,
    AuctionObservationTier,
    AuctionPerformance,
)
from novae_api.models.common import RiskGate
from novae_api.services.auction_runtime import (
    AuctionMarketPhase,
    AuctionRuntime,
    AuctionRuntimeSnapshot,
)

SHANGHAI = ZoneInfo("Asia/Shanghai")


class FakeRuntime:
    def __init__(self) -> None:
        self.external_calls = 0
        self.refresh_calls = 0
        self.value = AuctionRuntimeSnapshot(
            data={
                "strategy_version": "auction-board-v1.1.0",
                "phase": "closed",
                "view_mode": "observation",
                "target_trade_date": "2026-08-05",
                "observation_rows": [],
                "rows": [],
                "warnings": [],
            },
            updated_at=datetime(2026, 8, 3, 1, 30, tzinfo=timezone.utc),
            phase=AuctionMarketPhase.CLOSED,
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


class FakeTradeStore:
    def get_for_signal(self, signal_id):
        return None

    def list_events(self, trade_id):
        return []

    def list_trades(self, strategy_version=None, *, limit=None):
        return []

    def list_open(self, strategy_version=None):
        return []


def observation(
    *,
    code: str = "600001",
    target_trade_date: date = date(2026, 8, 5),
) -> AuctionObservation:
    return AuctionObservation(
        id=f"observation-{code}-{target_trade_date.isoformat()}",
        target_trade_date=target_trade_date,
        source_trade_date=date(2026, 8, 4),
        strategy_version="auction-board-v1.1.0",
        candidate=AuctionCandidate(
            code=code,
            exchange="SH",
            name="Test Stock",
            priority=1,
            sources=["limit_up"],
        ),
        score=76,
        tier=AuctionObservationTier.CORE,
        breakdown=AuctionObservationBreakdown(
            board_acceptance=30,
            sector_theme=20,
            popularity_fund=15,
            market_sentiment=11,
            total=76,
            coverage_pct=100,
        ),
        risk_gate=RiskGate.PASSED,
        dragon_tiger_state=AuctionDragonTigerState.VERIFIED_NOT_LISTED,
        created_at=datetime(2026, 8, 4, 8, tzinfo=timezone.utc),
        updated_at=datetime(2026, 8, 4, 8, tzinfo=timezone.utc),
    )


class FakeObservationStore:
    def __init__(
        self,
        *,
        current: list[AuctionObservation] | None = None,
        latest: AuctionObservation | None = None,
    ) -> None:
        self.current = current or []
        self.latest = latest
        self.current_calls: list[tuple[date, str]] = []
        self.latest_calls: list[tuple[str, str]] = []

    def list_for_date(self, target_trade_date: date, strategy_version: str):
        self.current_calls.append((target_trade_date, strategy_version))
        return self.current

    def find_latest_for_code(self, code: str, strategy_version: str):
        self.latest_calls.append((code, strategy_version))
        return self.latest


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


def build_client(
    *,
    authorized: bool = False,
    observation_store: FakeObservationStore | None = None,
) -> tuple[TestClient, FakeRuntime]:
    application = FastAPI()
    application.include_router(router, prefix="/api/novae/v1")
    runtime = FakeRuntime()
    application.state.auction_runtime = runtime
    application.state.auction_signal_store = FakeStore()
    application.state.auction_observation_store = (
        observation_store or FakeObservationStore()
    )
    application.state.auction_trade_store = FakeTradeStore()
    application.state.auction_performance_service = FakePerformance()
    application.state.job_authorizer = lambda request: authorized
    return TestClient(application), runtime


def build_runtime_client(runtime: AuctionRuntime) -> TestClient:
    application = FastAPI()
    application.include_router(router, prefix="/api/novae/v1")
    application.state.auction_runtime = runtime
    application.state.auction_signal_store = FakeStore()
    application.state.auction_observation_store = FakeObservationStore()
    application.state.auction_trade_store = FakeTradeStore()
    application.state.auction_performance_service = FakePerformance()
    application.state.job_authorizer = lambda request: False
    return TestClient(application)


def test_anonymous_get_returns_stage_snapshot_without_refreshing_provider() -> None:
    client, runtime = build_client()

    response = client.get("/api/novae/v1/radar/auction")

    assert response.status_code == 200
    body = response.json()

    assert body["data"]["view_mode"] == "observation"
    assert body["phase"] == body["data"]["phase"]
    assert body["recommended_poll_ms"] >= 1000
    assert runtime.external_calls == 0
    assert runtime.refresh_calls == 0


def test_initial_snapshot_uses_complete_safe_observation_contract() -> None:
    runtime = AuctionRuntime(
        refresh=lambda: (_ for _ in ()).throw(AssertionError("GET must not refresh")),
    )
    client = build_runtime_client(runtime)

    response = client.get("/api/novae/v1/radar/auction")

    assert response.status_code == 200
    body = response.json()
    assert body["phase"] == "closed"
    assert body["data"] == {
        "strategy_version": "auction-board-v1.6.0",
        "phase": "closed",
        "view_mode": "observation",
        "target_trade_date": None,
        "review_trade_date": None,
        "review_rows": [],
        "trade_rows": [],
        "observation_rows": [],
        "rows": [],
        "warnings": [],
    }


def test_degraded_cross_phase_snapshot_preserves_rows_and_marks_origin() -> None:
    moments = iter(
        (
            datetime(2026, 8, 5, 9, 25, tzinfo=SHANGHAI),
            datetime(2026, 8, 5, 15, 1, tzinfo=SHANGHAI),
        )
    )
    refreshes = iter(
        (
            {
                "strategy_version": "auction-board-v1.1.0",
                "phase": "auction_final",
                "view_mode": "formal",
                "target_trade_date": "2026-08-05",
                "observation_rows": [],
                "rows": [{"signal": {"code": "600001"}}],
                "warnings": [],
            },
            RuntimeError("upstream unavailable"),
        )
    )

    def refresh():
        result = next(refreshes)
        if isinstance(result, Exception):
            raise result
        return result

    runtime = AuctionRuntime(refresh=refresh, now=lambda: next(moments))
    first = runtime.refresh_once()
    failed = runtime.refresh_once()
    client = build_runtime_client(runtime)

    response = client.get("/api/novae/v1/radar/auction")

    assert first.data["view_mode"] == "formal"
    assert failed.data is first.data
    assert response.status_code == 200
    body = response.json()
    assert body["phase"] == "closed"
    assert body["data"]["phase"] == "closed"
    assert body["data"]["view_mode"] == "formal"
    assert body["data"]["target_trade_date"] == "2026-08-05"
    assert body["data"]["observation_rows"] == []
    assert body["data"]["review_rows"] == []
    assert body["data"]["trade_rows"] == []
    assert body["data"]["rows"] == [{"signal": {"code": "600001"}}]
    assert body["data"]["stale_from_phase"] == "auction_final"
    assert body["degraded"] is True
    assert body["updated_at"] == "2026-08-05T09:25:00+08:00"
    assert body["last_error"] == "upstream unavailable"
    assert any("auction_final" in warning for warning in body["data"]["warnings"])
    assert runtime.snapshot().data["rows"] == [{"signal": {"code": "600001"}}]


def test_degraded_same_phase_snapshot_preserves_rows_without_stale_marker() -> None:
    moments = iter(
        (
            datetime(2026, 8, 5, 9, 25, tzinfo=SHANGHAI),
            datetime(2026, 8, 5, 9, 26, tzinfo=SHANGHAI),
        )
    )
    refreshes = iter(
        (
            {
                "strategy_version": "auction-board-v1.1.0",
                "phase": "auction_final",
                "view_mode": "formal",
                "target_trade_date": "2026-08-05",
                "observation_rows": [],
                "rows": [{"signal": {"code": "600001"}}],
                "warnings": [],
            },
            RuntimeError("upstream unavailable"),
        )
    )

    def refresh():
        result = next(refreshes)
        if isinstance(result, Exception):
            raise result
        return result

    runtime = AuctionRuntime(refresh=refresh, now=lambda: next(moments))
    first = runtime.refresh_once()
    runtime.refresh_once()
    client = build_runtime_client(runtime)

    response = client.get("/api/novae/v1/radar/auction")

    assert response.status_code == 200
    body = response.json()
    assert body["phase"] == "auction_final"
    assert body["data"]["phase"] == "auction_final"
    assert body["data"]["rows"] == [{"signal": {"code": "600001"}}]
    assert "stale_from_phase" not in body["data"]
    assert body["updated_at"] == first.updated_at.isoformat()
    assert body["degraded"] is True


def test_degraded_without_cached_snapshot_returns_safe_empty_stage() -> None:
    runtime = AuctionRuntime(
        refresh=lambda: (_ for _ in ()).throw(RuntimeError("upstream unavailable")),
        now=lambda: datetime(2026, 8, 5, 15, 1, tzinfo=SHANGHAI),
    )
    runtime.refresh_once()
    client = build_runtime_client(runtime)

    response = client.get("/api/novae/v1/radar/auction")

    assert response.status_code == 200
    body = response.json()
    assert body["phase"] == "closed"
    assert body["data"]["phase"] == "closed"
    assert body["data"]["rows"] == []
    assert body["data"]["observation_rows"] == []
    assert "stale_from_phase" not in body["data"]
    assert body["updated_at"] is None
    assert body["degraded"] is True


def test_performance_returns_strategy_level_sample_progress() -> None:
    client, _ = build_client()

    response = client.get("/api/novae/v1/radar/auction/performance")

    assert response.status_code == 200
    assert response.json()["strategy_version"] == "auction-board-v1.6.0"
    assert response.json()["ready"] is False
    assert response.json()["open_trade_count"] == len(response.json()["open_trades"])
    assert "symbol" not in response.json()


def test_unknown_auction_detail_returns_404() -> None:
    client, _ = build_client()

    response = client.get("/api/novae/v1/radar/auction/600000")

    assert response.status_code == 404


def test_observation_detail_does_not_impersonate_formal_signal() -> None:
    store = FakeObservationStore(current=[observation()])
    client, _ = build_client(observation_store=store)

    response = client.get("/api/novae/v1/radar/auction/observations/600001")

    assert response.status_code == 200
    body = response.json()
    assert body["observation"]["candidate"]["code"] == "600001"
    assert "signal" not in body
    assert store.current_calls == [(date(2026, 8, 5), "auction-board-v1.1.0")]
    assert store.latest_calls == []


def test_observation_detail_falls_back_to_most_recent_persisted_record() -> None:
    latest = observation(target_trade_date=date(2026, 8, 6))
    store = FakeObservationStore(latest=latest)
    client, _ = build_client(observation_store=store)

    response = client.get("/api/novae/v1/radar/auction/observations/600001")

    assert response.status_code == 200
    assert response.json()["observation"]["target_trade_date"] == "2026-08-06"
    assert store.latest_calls == [("600001", "auction-board-v1.1.0")]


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
