from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from novae_api.api.routes.reports import router as reports_router
from novae_api.models.common import JobState, JobStatus
from novae_api.models.report import ReportStatus, ReportVersion


NOW = datetime(2026, 7, 13, 8, 30, tzinfo=timezone.utc)


def report() -> ReportVersion:
    return ReportVersion(
        id="report-1",
        owner_id="owner",
        report_type="daily",
        content_hash="hash-1",
        status=ReportStatus.SUCCEEDED,
        content_markdown="# NOVAE A股每日日报\n\n事实正文",
        data_as_of=NOW,
        created_at=NOW,
        metadata={"market_phase": "intraday", "news_count": 12},
    )


def job() -> JobState:
    return JobState(
        id="job-1",
        kind="daily_report",
        status=JobStatus.RUNNING,
        started_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )


class StubReportService:
    def latest(self, owner_id: str):
        return report()

    def history(self, owner_id: str, *, limit: int, query: str | None = None):
        return [report()]

    def get(self, owner_id: str, report_id: str):
        return report() if report_id == "report-1" else None

    def generate(self, owner_id: str):
        return report()


class StubJobs:
    def __init__(self) -> None:
        self.runners = {}

    def register(self, kind, runner) -> None:
        self.runners[kind] = runner

    def trigger(self, kind: str, *, authorized: bool) -> JobState:
        assert authorized is True
        assert kind == "daily_report"
        return job()

    def get_latest_job(self, kind: str) -> JobState:
        return job()


def build_client(*, authorized: bool = True) -> TestClient:
    app = FastAPI()
    app.include_router(reports_router, prefix="/api")
    app.state.daily_report_service = StubReportService()
    app.state.ranking_job_service = StubJobs()
    app.state.job_authorizer = lambda request: authorized
    return TestClient(app)


def test_report_latest_history_detail_and_status_are_readable() -> None:
    client = build_client()

    latest = client.get("/api/reports/daily/latest")
    history = client.get("/api/reports/daily/history?limit=20")
    detail = client.get("/api/reports/report-1")
    status = client.get("/api/reports/daily/status")

    assert latest.status_code == 200
    assert latest.json()["report"]["id"] == "report-1"
    assert history.json()["reports"][0]["content_markdown"] is None
    assert detail.json()["content_markdown"].startswith("# NOVAE")
    assert status.json()["status"] == "running"


def test_generate_requires_authorization_and_unknown_detail_is_404() -> None:
    denied = build_client(authorized=False).post("/api/reports/daily/generate")
    missing = build_client().get("/api/reports/missing")

    assert denied.status_code == 403
    assert missing.status_code == 404


def test_authorized_generate_registers_runner_and_returns_job() -> None:
    client = build_client()

    response = client.post("/api/reports/daily/generate")

    assert response.status_code == 202
    assert response.json()["id"] == "job-1"
