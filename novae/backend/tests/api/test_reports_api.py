from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from novae_api.api.routes.auth import resolve_request_session
from novae_api.api.routes.reports import router as reports_router
from novae_api.models.common import JobState, JobStatus
from novae_api.models.news_report import AnalysisStatus, DailyNewsReportContent
from novae_api.models.report import ReportStatus, ReportVersion
from novae_api.security.sessions import ResolvedSession, SessionScope


NOW = datetime(2026, 7, 13, 8, 30, tzinfo=timezone.utc)


def structured_content() -> DailyNewsReportContent:
    return DailyNewsReportContent(
        generated_at=NOW,
        window_start=NOW - timedelta(hours=17),
        window_end=NOW,
        source_news_count=12,
        retained_event_count=0,
        status=AnalysisStatus.FACTS_ONLY,
        events=[],
        warnings=[],
    )


def report(owner_id: str = "owner") -> ReportVersion:
    return ReportVersion(
        id="report-1",
        owner_id=owner_id,
        report_type="daily",
        content_hash="hash-1",
        status=ReportStatus.SUCCEEDED,
        content_markdown="# NOVAE A股新闻日报\n\n事实正文",
        content=structured_content(),
        data_as_of=NOW,
        created_at=NOW,
        metadata={"analysis_status": "facts_only", "source_news_count": 12},
    )


def job(kind: str = "daily_report:owner") -> JobState:
    return JobState(
        id="job-1",
        kind=kind,
        status=JobStatus.RUNNING,
        started_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )


class StubReportService:
    def __init__(self, *, needs_refresh: bool = True) -> None:
        self.refresh_needed = needs_refresh
        self.generated: list[tuple[str, object]] = []
        self.requested_owners: list[str] = []

    def latest(self, owner_id: str):
        self.requested_owners.append(owner_id)
        return report(owner_id)

    def history(self, owner_id: str, *, limit: int, query: str | None = None):
        self.requested_owners.append(owner_id)
        return [report(owner_id)]

    def get(self, owner_id: str, report_id: str):
        self.requested_owners.append(owner_id)
        return report(owner_id) if report_id == "report-1" else None

    def needs_refresh(self, owner_id: str, *, analysis_expected: bool):
        self.requested_owners.append(owner_id)
        assert analysis_expected is True
        return self.refresh_needed

    def generate(self, owner_id: str, *, model):
        self.generated.append((owner_id, model))
        return report(owner_id)


class StubJobs:
    def __init__(self) -> None:
        self.triggered: list[str] = []

    def trigger(self, kind: str, *, authorized: bool, runner=None) -> JobState:
        assert authorized is True
        self.triggered.append(kind)
        if runner is not None:
            runner()
        return job(kind)

    def get_latest_job(self, kind: str) -> JobState:
        return job(kind)


class StubRuntime:
    def __init__(self) -> None:
        self.configs = []

    def resolve(self, config):
        self.configs.append(config)
        return object()


def build_client(
    *,
    scope: SessionScope = SessionScope.OWNER,
    owner_id: str = "owner",
    needs_refresh: bool = True,
) -> tuple[TestClient, StubReportService, StubJobs, StubRuntime]:
    app = FastAPI()
    app.include_router(reports_router, prefix="/api")
    service = StubReportService(needs_refresh=needs_refresh)
    jobs = StubJobs()
    runtime = StubRuntime()
    app.state.daily_report_service = service
    app.state.ranking_job_service = jobs
    app.state.model_runtime = runtime
    app.dependency_overrides[resolve_request_session] = lambda: ResolvedSession(
        owner_id=owner_id,
        expires_at=NOW + timedelta(hours=1),
        scope=scope,
    )
    return TestClient(app), service, jobs, runtime


def test_report_latest_history_detail_and_status_use_current_owner() -> None:
    client, service, _, _ = build_client(
        scope=SessionScope.MEMBER,
        owner_id="member-1",
    )

    latest = client.get("/api/reports/daily/latest")
    history = client.get("/api/reports/daily/history?limit=20")
    detail = client.get("/api/reports/report-1")
    status = client.get("/api/reports/daily/status")

    assert latest.status_code == 200
    assert latest.json()["report"]["owner_id"] == "member-1"
    assert history.json()["reports"][0]["content_markdown"] is None
    assert history.json()["reports"][0]["content"] is None
    assert detail.json()["content"]["schema_version"] == "news-report-v1"
    assert status.json()["status"] == "running"
    assert set(service.requested_owners) == {"member-1"}


def test_owner_generate_defaults_to_server_codex() -> None:
    client, service, jobs, runtime = build_client()

    response = client.post("/api/reports/daily/generate")

    assert response.status_code == 202
    assert response.json()["id"] == "job-1"
    assert runtime.configs[0].kind == "server_codex"
    assert service.generated[0][0] == "owner"
    assert jobs.triggered == ["daily_report:owner"]


def test_member_generate_requires_and_uses_transient_personal_api() -> None:
    client, service, jobs, runtime = build_client(
        scope=SessionScope.MEMBER,
        owner_id="member-1",
    )

    missing = client.post("/api/reports/daily/generate")
    response = client.post(
        "/api/reports/daily/generate",
        json={
            "analysis": {
                "kind": "personal_api",
                "provider": "openai",
                "model": "gpt-5-mini",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-browser-only",
            }
        },
    )

    assert missing.status_code == 422
    assert response.status_code == 202
    assert "sk-browser-only" not in response.text
    assert runtime.configs[-1].kind == "personal_api"
    assert "sk-browser-only" not in repr(runtime.configs[-1])
    assert service.generated[-1][0] == "member-1"
    assert jobs.triggered[-1] == "daily_report:member-1"


def test_ensure_only_triggers_when_news_changed() -> None:
    client, service, jobs, _ = build_client(needs_refresh=False)

    unchanged = client.post("/api/reports/daily/ensure")
    service.refresh_needed = True
    changed = client.post("/api/reports/daily/ensure")

    assert unchanged.status_code == 200
    assert unchanged.json()["report"]["id"] == "report-1"
    assert changed.status_code == 200
    assert changed.json()["refresh_job"]["id"] == "job-1"
    assert jobs.triggered == ["daily_report:owner"]


def test_unknown_report_is_404() -> None:
    client, _, _, _ = build_client()

    missing = client.get("/api/reports/missing")

    assert missing.status_code == 404
