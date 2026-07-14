from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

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
from novae_api.security.passcode import OwnerPasscodeVerifier
from novae_api.security.sessions import ResolvedSession, SessionManager
from novae_api.services.model_connection import (
    ModelConnectionRejected,
    ModelConnectionValidator,
)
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


class PersonalKeyValidator:
    def validate(
        self,
        credential: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None:
        if credential != "valid-personal-key":
            raise ModelConnectionRejected("连接验证失败")


def build_client(
    tmp_path,
    *,
    verifier=None,
    model_validator=None,
    member_identity_secret: str | None = "persistent-server-secret",
    auth_now=None,
    max_failures: int = 5,
    failure_window: timedelta = timedelta(minutes=10),
) -> tuple[TestClient, Database]:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    app = FastAPI()
    app.include_router(auth_router, prefix="/api/novae/v1")
    app.state.auth_service = AuthService(
        verifier=verifier or FixedVerifier(),
        sessions=SessionManager(
            database,
            ttl=timedelta(hours=24),
            now=lambda: datetime(2026, 7, 15, tzinfo=timezone.utc),
        ),
        cookie_name="novae_session",
        cookie_secure=False,
        model_validator=model_validator or RecordingModelValidator(),
        member_identity_secret=member_identity_secret,
        max_failures=max_failures,
        failure_window=failure_window,
        now=auth_now,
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


def test_disabled_personal_api_failures_share_owner_rate_limit(tmp_path) -> None:
    client, _ = build_client(tmp_path, member_identity_secret=None)

    for attempt in range(5):
        response = client.post(
            "/api/novae/v1/auth/connect",
            json={"credential": f"wrong-credential-{attempt}"},
        )
        assert response.status_code == 503

    blocked = client.post(
        "/api/novae/v1/auth/session",
        json={"credential": "valid-owner-code"},
    )

    assert blocked.status_code == 429


def test_disabled_personal_api_failure_expires_from_shared_window(tmp_path) -> None:
    current = [datetime(2026, 7, 15, 4, 0, tzinfo=timezone.utc)]
    client, _ = build_client(
        tmp_path,
        member_identity_secret=None,
        auth_now=lambda: current[0],
        max_failures=1,
        failure_window=timedelta(minutes=10),
    )

    failed = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "wrong-credential"},
    )
    blocked = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "valid-owner-code"},
    )
    current[0] += timedelta(minutes=11)
    accepted = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "valid-owner-code"},
    )

    assert failed.status_code == 503
    assert blocked.status_code == 429
    assert accepted.status_code == 200


def test_personal_connection_does_not_clear_shared_owner_failures(tmp_path) -> None:
    client, _ = build_client(
        tmp_path,
        model_validator=PersonalKeyValidator(),
        max_failures=2,
    )

    first_failure = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "wrong-owner-code-1"},
    )
    member = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "valid-personal-key"},
    )
    second_failure = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "wrong-owner-code-2"},
    )
    blocked_owner = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "valid-owner-code"},
    )

    assert first_failure.status_code == 401
    assert member.status_code == 200
    assert member.json()["scope"] == "member"
    assert second_failure.status_code == 401
    assert blocked_owner.status_code == 429


def test_connect_uses_real_daily_owner_passcode_verifier(tmp_path) -> None:
    shanghai_now = datetime(2026, 7, 15, 9, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    verifier = OwnerPasscodeVerifier(prefix="mfm", now=lambda: shanghai_now)
    current_client, _ = build_client(tmp_path / "current", verifier=verifier)
    previous_client, _ = build_client(tmp_path / "previous", verifier=verifier)

    current = current_client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "mfm20260715"},
    )
    previous = previous_client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": "mfm20260714"},
    )

    assert current.status_code == 200
    assert current.json()["scope"] == "owner"
    assert previous.status_code == 200
    assert previous.json()["scope"] == "member"


def test_connect_validation_error_does_not_echo_nested_credential(tmp_path) -> None:
    sensitive_value = "unique-sensitive-credential-422"
    client, _ = build_client(tmp_path)

    response = client.post(
        "/api/novae/v1/auth/connect",
        json={"credential": {"nested": sensitive_value}},
    )

    assert response.status_code == 422
    assert sensitive_value not in response.text
