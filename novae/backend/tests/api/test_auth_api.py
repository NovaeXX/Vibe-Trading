from datetime import datetime, timedelta, timezone

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from novae_api.api.routes.auth import (
    AuthService,
    is_request_authorized,
    require_connected,
    require_owner,
    router as auth_router,
)
from novae_api.security.sessions import ResolvedSession, SessionManager
from novae_api.services.model_connection import ModelConnectionValidator
from novae_api.storage.database import Database


class FixedVerifier:
    def verify(self, credential: str) -> bool:
        return credential == "valid-owner-code"


class RecordingModelValidator:
    def __init__(self) -> None:
        self.seen_key: str | None = None
        self.seen_provider: str | None = None
        self.seen_model: str | None = None
        self.seen_base_url: str | None = None

    def validate(
        self,
        credential: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.seen_key = credential
        self.seen_provider = provider
        self.seen_model = model
        self.seen_base_url = base_url


def build_client(
    tmp_path,
    *,
    model_validator=None,
    member_identity_secret: str | None = "persistent-server-secret",
) -> tuple[TestClient, Database]:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    app = FastAPI()
    app.include_router(auth_router, prefix="/api/novae/v1")
    app.state.auth_service = AuthService(
        verifier=FixedVerifier(),
        sessions=SessionManager(
            database,
            ttl=timedelta(hours=24),
            now=lambda: datetime(2026, 7, 15, tzinfo=timezone.utc),
        ),
        cookie_name="novae_session",
        cookie_secure=False,
        model_validator=model_validator or RecordingModelValidator(),
        member_identity_secret=member_identity_secret,
    )

    @app.get("/connected")
    def connected(session: ResolvedSession = Depends(require_connected)) -> dict[str, str]:
        return {"owner_id": session.owner_id, "scope": session.scope.value}

    @app.get("/owner")
    def owner(owner_id: str = Depends(require_owner)) -> dict[str, str]:
        return {"owner_id": owner_id}

    @app.get("/authorized")
    def authorized(request: Request) -> dict[str, bool]:
        return {"authorized": is_request_authorized(request)}

    return TestClient(app), database


def database_dump(database: Database) -> str:
    with database.connection() as connection:
        rows = connection.execute(
            "SELECT id_hash, owner_id, expires_at, created_at, last_seen_at, scope FROM auth_sessions"
        ).fetchall()
    return repr([tuple(row) for row in rows])


def test_personal_connection_creates_member_session_without_storing_key(tmp_path) -> None:
    model_validator = RecordingModelValidator()
    client, database = build_client(tmp_path, model_validator=model_validator)

    response = client.post(
        "/api/novae/v1/auth/connect",
        json={
            "credential": "sk-valid",
            "provider": "openai",
            "model": "gpt-5-mini",
            "base_url": "https://api.openai.com/v1",
        },
    )

    assert response.status_code == 200
    assert response.json()["scope"] == "member"
    assert model_validator.seen_key == "sk-valid"
    assert "sk-valid" not in database_dump(database)
    assert client.get("/connected").json()["scope"] == "member"
    assert client.get("/authorized").json()["authorized"] is True


def test_owner_code_is_checked_before_personal_api_and_creates_owner_session(tmp_path) -> None:
    model_validator = RecordingModelValidator()
    client, _ = build_client(tmp_path, model_validator=model_validator)

    response = client.post(
        "/api/novae/v1/auth/connect",
        json={
            "credential": "valid-owner-code",
            "provider": "unknown",
            "base_url": "https://127.0.0.1/v1",
        },
    )

    assert response.status_code == 200
    assert response.json()["scope"] == "owner"
    assert model_validator.seen_key is None
    assert client.get("/owner").status_code == 200


def test_member_session_cannot_access_owner_only_dependency(tmp_path) -> None:
    client, _ = build_client(tmp_path)
    connected = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "sk-member", "provider": "openai"},
    )

    assert connected.status_code == 200
    assert client.get("/connected").status_code == 200
    assert client.get("/owner").status_code == 403


def test_legacy_owner_session_endpoint_remains_compatible(tmp_path) -> None:
    client, _ = build_client(tmp_path)

    response = client.post(
        "/api/novae/v1/auth/session",
        json={"credential": "valid-owner-code"},
    )

    assert response.status_code == 200
    assert response.json()["authorized"] is True
    assert response.json()["scope"] == "owner"
    assert client.get("/owner").status_code == 200


def test_personal_api_is_unavailable_without_identity_secret_but_owner_still_works(tmp_path) -> None:
    model_validator = RecordingModelValidator()
    client, _ = build_client(
        tmp_path,
        model_validator=model_validator,
        member_identity_secret=None,
    )

    member = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "sk-member", "provider": "openai"},
    )
    owner = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "valid-owner-code"},
    )

    assert member.status_code == 503
    assert "sk-member" not in member.text
    assert model_validator.seen_key is None
    assert owner.status_code == 200
    assert owner.json()["scope"] == "owner"


def test_auth_status_reports_capability_without_exposing_secret(tmp_path) -> None:
    secret = "persistent-server-secret"
    client, _ = build_client(tmp_path, member_identity_secret=secret)

    response = client.get("/api/novae/v1/auth/session")

    assert response.status_code == 200
    assert response.json()["authorized"] is False
    assert response.json()["scope"] is None
    assert response.json()["personal_api_enabled"] is True
    assert secret not in response.text


def test_private_base_url_returns_422_without_echoing_credential(tmp_path) -> None:
    credential = "sk-private-target"

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"private request was sent to {request.url}")

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    validator = ModelConnectionValidator(
        client=http_client,
        allowed_hosts=("api.openai.com",),
    )
    client, _ = build_client(tmp_path, model_validator=validator)

    response = client.post(
        "/api/novae/v1/auth/connect",
        json={
            "credential": credential,
            "provider": "openai",
            "base_url": "https://127.0.0.1/v1",
        },
    )

    assert response.status_code == 422
    assert credential not in response.text
