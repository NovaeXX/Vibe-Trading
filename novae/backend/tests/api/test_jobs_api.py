from datetime import datetime, timezone

from fastapi.testclient import TestClient

from novae_api.main import app
from novae_api.models.common import JobState, JobStatus
from novae_api.services.ranking_jobs import JobAuthorizationRequired


NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)


def job_state() -> JobState:
    return JobState(
        id="job-1",
        kind="radar",
        status=JobStatus.RUNNING,
        started_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )


class StubRankingJobService:
    def __init__(self) -> None:
        self.authorized_values: list[bool] = []

    def trigger(self, kind: str, *, authorized: bool) -> JobState:
        self.authorized_values.append(authorized)
        if not authorized:
            raise JobAuthorizationRequired()
        return job_state()

    def get_latest_job(self, kind: str) -> JobState:
        return job_state()

    def get_latest_result(self, kind: str):
        return {"rows": [{"code": "600519"}]}


def test_job_results_are_public_but_refresh_is_denied_by_default() -> None:
    service = StubRankingJobService()
    app.state.ranking_job_service = service
    try:
        with TestClient(app) as client:
            denied = client.post("/api/novae/v1/jobs/radar")
            readable = client.get("/api/novae/v1/jobs/radar/result")
    finally:
        del app.state.ranking_job_service

    assert denied.status_code == 403
    assert readable.status_code == 200
    assert readable.json()["rows"][0]["code"] == "600519"
    assert service.authorized_values == [False]


def test_authorized_refresh_is_accepted() -> None:
    service = StubRankingJobService()
    app.state.ranking_job_service = service
    app.state.job_authorizer = lambda request: True
    try:
        response = TestClient(app).post("/api/novae/v1/jobs/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.job_authorizer

    assert response.status_code == 202
    assert response.json()["status"] == "running"
    assert service.authorized_values == [True]
