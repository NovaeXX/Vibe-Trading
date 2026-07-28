from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from novae_api.main import app
from novae_api.api.routes.multibagger import create_multibagger_service
from novae_api.models.common import CacheState, DataMeta, JobState, JobStatus, MarketPhase
from novae_api.models.multibagger import PotentialRanking
from novae_api.services.radar_enrichment import AStockRadarEnrichmentProvider


NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)


def test_multibagger_uses_resilient_market_signal_enrichment() -> None:
    service = create_multibagger_service()

    assert isinstance(service._enrichment, AStockRadarEnrichmentProvider)


def ranking() -> PotentialRanking:
    return PotentialRanking(
        meta=DataMeta(
            source="cninfo+tencent+mootdx+sina",
            as_of=NOW,
            trade_date=date(2026, 7, 10),
            market_phase=MarketPhase.AFTER_CLOSE,
            cache_state=CacheState.FRESH,
        ),
        score_version="potential-v1.0.0",
        method_note="6-24个月研究候选，不构成收益承诺",
        universe_count=5000,
        eligible_count=4100,
        candidate_count=300,
        deep_candidate_count=120,
        blocked_count=4,
        rows=[],
    )


class StubJobs:
    def __init__(self) -> None:
        self.registered = False
        self.triggered = False

    def get_latest_result(self, kind: str):
        assert kind == "potential"
        return ranking().model_dump(mode="json")

    def get_latest_job(self, kind: str):
        return JobState(
            id="potential-job",
            kind=kind,
            status=JobStatus.SUCCEEDED,
            started_at=NOW,
            finished_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )

    def register(self, kind: str, runner) -> None:
        self.registered = kind == "potential"

    def trigger(self, kind: str, *, authorized: bool) -> JobState:
        assert kind == "potential"
        assert authorized is True
        self.triggered = True
        return JobState(
            id="potential-rebuild",
            kind=kind,
            status=JobStatus.QUEUED,
            created_at=NOW,
            updated_at=NOW,
        )


def test_cached_potential_ranking_is_publicly_readable() -> None:
    jobs = StubJobs()
    app.state.ranking_job_service = jobs
    app.state.multibagger_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/potential")
    finally:
        del app.state.ranking_job_service
        del app.state.multibagger_service
        if hasattr(app.state, "potential_runner_jobs"):
            del app.state.potential_runner_jobs

    assert response.status_code == 200
    assert response.json()["data"]["score_version"] == "potential-v1.0.0"
    assert response.json()["data"]["meta"]["cache_state"] == "stale"
    assert "长线策略已升级" in response.json()["data"]["meta"]["warnings"][-1]
    assert jobs.registered is True
    assert jobs.triggered is True


class FailedJobs(StubJobs):
    def get_latest_job(self, kind: str) -> JobState:
        return JobState(
            id="failed-potential",
            kind=kind,
            status=JobStatus.FAILED,
            error="provider unavailable",
            started_at=NOW,
            finished_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )


def test_failed_potential_build_is_retried_after_cooldown() -> None:
    jobs = FailedJobs()
    app.state.ranking_job_service = jobs
    app.state.multibagger_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/potential")
    finally:
        del app.state.ranking_job_service
        del app.state.multibagger_service
        del app.state.potential_runner_jobs

    assert response.status_code == 200
    assert response.json()["refresh_job"]["status"] == "queued"
    assert jobs.triggered is True
