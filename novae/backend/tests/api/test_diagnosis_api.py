from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from novae_api.api.routes.auth import AuthService, router as auth_router
from novae_api.api.routes.diagnosis import router as diagnosis_router
from novae_api.models.diagnosis import StockDiagnosis
from novae_api.models.radar import EntryPlan, EntryState
from novae_api.security.sessions import SessionManager, SessionScope
from novae_api.storage.database import Database


NOW = datetime(2026, 7, 19, 2, 0, tzinfo=timezone.utc)


class FixedVerifier:
    def verify(self, credential: str) -> bool:
        return credential == "valid-owner-code"


class StaticDiagnosisService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bool]] = []

    def diagnose(self, code: str, *, force_refresh: bool = False) -> StockDiagnosis:
        self.calls.append((code, force_refresh))
        return StockDiagnosis(
            code=code.split(".")[0],
            exchange="SH",
            name="浦发银行",
            current_price=12,
            generated_at=NOW,
            data_as_of=NOW,
            overall_score=None,
            conclusion="可用数据不足，暂不形成综合判断。",
            dimensions=[],
            entry_plan=EntryPlan(
                state=EntryState.NOT_PARTICIPATING,
                trigger="等待下一次有效行情确认",
                rationale="日线指标不完整。",
            ),
        )


def build_client(tmp_path) -> TestClient:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    app = FastAPI()
    app.include_router(auth_router, prefix="/api")
    app.include_router(diagnosis_router, prefix="/api")
    app.state.auth_service = AuthService(
        verifier=FixedVerifier(),
        sessions=SessionManager(
            database,
            ttl=timedelta(hours=24),
            now=lambda: NOW,
        ),
        cookie_name="novae_session",
        cookie_secure=False,
    )
    app.state.session_manager = app.state.auth_service.sessions
    app.state.diagnosis_service = StaticDiagnosisService()
    return TestClient(app)


def authorize(client: TestClient) -> None:
    session = client.app.state.session_manager.create(
        "owner-a",
        scope=SessionScope.OWNER,
    )
    client.cookies.set("novae_session", session.token)


def test_diagnosis_requires_authorization(tmp_path) -> None:
    client = build_client(tmp_path)

    assert client.post("/api/stocks/600000/diagnosis").status_code == 401


def test_diagnosis_runs_only_on_explicit_post(tmp_path) -> None:
    client = build_client(tmp_path)
    authorize(client)

    response = client.post("/api/stocks/600000/diagnosis?force_refresh=true")

    assert response.status_code == 200
    assert response.json()["code"] == "600000"
    assert client.app.state.diagnosis_service.calls == [("600000.SH", True)]


def test_diagnosis_rejects_non_equity_code(tmp_path) -> None:
    client = build_client(tmp_path)
    authorize(client)

    response = client.post("/api/stocks/000001.SH/diagnosis")

    assert response.status_code == 422
