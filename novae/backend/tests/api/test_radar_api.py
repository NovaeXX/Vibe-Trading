from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from novae_api.main import app
from novae_api.models.common import CacheState, DataMeta, JobState, JobStatus, MarketPhase
from novae_api.models.radar import (
    DimensionQuality,
    RadarDataQuality,
    RadarRanking,
)
from novae_api.services.ranking_jobs import JobAuthorizationRequired
from novae_api.api.routes.radar import create_radar_service
from novae_api.services.radar_enrichment import (
    AStockRadarEnrichmentProvider,
    AStockRadarRiskEnrichmentProvider,
)
from novae_api.services.radar_service import ThsRadarEnrichmentProvider


NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)


def ranking() -> RadarRanking:
    return RadarRanking(
        meta=DataMeta(
            source="cninfo+tencent+mootdx",
            as_of=NOW,
            trade_date=date(2026, 7, 10),
            market_phase=MarketPhase.AFTER_CLOSE,
            cache_state=CacheState.FRESH,
        ),
        score_version="radar-v1.1.0",
        universe_count=5000,
        eligible_count=4100,
        candidate_count=300,
        blocked_count=5,
        data_quality=RadarDataQuality(
            dimensions={
                "fund_flow": DimensionQuality(
                    available_count=96,
                    total_count=100,
                    coverage_pct=96,
                    source="eastmoney-push2",
                    as_of=NOW,
                    degraded=True,
                    reason="4 只股票缺少该维度",
                )
            },
            missing_dimensions=["fund_flow"],
        ),
        rows=[],
    )


class StubJobs:
    def __init__(self) -> None:
        self.triggered = False

    def get_latest_result(self, kind: str):
        assert kind == "radar"
        return ranking().model_dump(mode="json")

    def get_latest_job(self, kind: str):
        return JobState(
            id="radar-job",
            kind=kind,
            status=JobStatus.SUCCEEDED,
            started_at=NOW,
            finished_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )

    def register(self, kind: str, runner) -> None:
        assert kind == "radar"

    def trigger(self, kind: str, *, authorized: bool) -> JobState:
        assert kind == "radar"
        assert authorized is True
        self.triggered = True
        return JobState(
            id="radar-rebuild",
            kind=kind,
            status=JobStatus.QUEUED,
            created_at=NOW,
            updated_at=NOW,
        )


def test_cached_radar_is_publicly_readable() -> None:
    jobs = StubJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        if hasattr(app.state, "radar_runner_jobs"):
            del app.state.radar_runner_jobs

    assert response.status_code == 200
    payload = response.json()
    assert payload["data"]["score_version"] == "radar-v1.1.0"
    assert payload["data"]["data_quality"]["dimensions"]["fund_flow"]["coverage_pct"] == 96
    assert payload["refresh_job"]["status"] == "queued"
    assert jobs.triggered is True


class EmptyJobs:
    def __init__(self) -> None:
        self.registered = False
        self.triggered = False

    def get_latest_result(self, kind: str):
        return None

    def get_latest_job(self, kind: str):
        return None

    def register(self, kind: str, runner) -> None:
        self.registered = kind == "radar"

    def trigger(self, kind: str, *, authorized: bool) -> JobState:
        assert kind == "radar"
        assert authorized is True
        self.triggered = True
        return JobState(
            id="initial-radar-build",
            kind=kind,
            status=JobStatus.QUEUED,
            created_at=NOW,
            updated_at=NOW,
        )


def test_empty_radar_returns_explicit_loading_state_instead_of_fake_rows() -> None:
    jobs = EmptyJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        del app.state.radar_runner_jobs

    assert response.status_code == 200
    payload = response.json()
    _legacy_response = {
        "data": None,
        "refresh_job": None,
        "message": "实时雷达尚未生成",
    }
    assert payload["data"] is None
    assert payload["refresh_job"]["status"] == "queued"
    assert payload["message"]
    assert jobs.registered is True
    assert jobs.triggered is True


class RefreshJobs(EmptyJobs):
    def __init__(self) -> None:
        self.registered = False

    def register(self, kind: str, runner) -> None:
        self.registered = kind == "radar"

    def trigger(self, kind: str, *, authorized: bool):
        if not authorized:
            raise JobAuthorizationRequired()
        raise AssertionError("unauthorized test must not start a job")


class FailedJobs(EmptyJobs):
    def get_latest_job(self, kind: str) -> JobState:
        return JobState(
            id="failed-radar",
            kind=kind,
            status=JobStatus.FAILED,
            error="provider unavailable",
            started_at=NOW,
            finished_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )


def test_failed_radar_build_is_retried_after_cooldown() -> None:
    jobs = FailedJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        del app.state.radar_runner_jobs

    assert response.status_code == 200
    assert response.json()["refresh_job"]["status"] == "queued"
    assert jobs.triggered is True


def test_public_radar_refresh_is_denied() -> None:
    jobs = RefreshJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).post("/api/novae/v1/radar/refresh")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        del app.state.radar_runner_jobs

    assert response.status_code == 403
    assert jobs.registered is True


def test_radar_factory_wires_batch_signal_and_combined_risk_providers() -> None:
    service = create_radar_service(announcement_service=object())

    assert isinstance(service._enrichment, ThsRadarEnrichmentProvider)
    assert isinstance(service._risk_enrichment, AStockRadarRiskEnrichmentProvider)
    assert isinstance(
        service._risk_enrichment._signals,
        AStockRadarEnrichmentProvider,
    )


class IncompatibleJobs:
    def __init__(self) -> None:
        self.registered = False
        self.triggered = False

    def get_latest_result(self, kind: str):
        assert kind == "radar"
        return {"legacy_score_version": "radar-v0"}

    def get_latest_job(self, kind: str):
        return JobState(
            id="legacy-job",
            kind=kind,
            status=JobStatus.SUCCEEDED,
            started_at=NOW,
            finished_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )

    def register(self, kind: str, runner) -> None:
        self.registered = kind == "radar"

    def trigger(self, kind: str, *, authorized: bool) -> JobState:
        assert kind == "radar"
        assert authorized is True
        self.triggered = True
        return JobState(
            id="rebuild-job",
            kind=kind,
            status=JobStatus.QUEUED,
            created_at=NOW,
            updated_at=NOW,
        )


def test_incompatible_radar_cache_starts_one_internal_rebuild() -> None:
    jobs = IncompatibleJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        del app.state.radar_runner_jobs

    assert response.status_code == 200
    assert response.json()["data"] is None
    assert response.json()["refresh_job"]["status"] == "queued"
    assert "正在重建" in response.json()["message"]
    assert jobs.registered is True
    assert jobs.triggered is True
