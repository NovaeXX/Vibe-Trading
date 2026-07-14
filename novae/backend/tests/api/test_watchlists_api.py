from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from novae_api.api.routes.auth import AuthService, router as auth_router
from novae_api.api.routes.watchlists import router as watchlists_router
from novae_api.security.sessions import SessionManager
from novae_api.storage.database import Database
from novae_api.storage.watchlists import WatchlistStore


class FixedVerifier:
    def verify(self, credential: str) -> bool:
        return credential == "valid-owner-code"


def build_client(tmp_path) -> TestClient:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    clock_now = datetime.now(timezone.utc)
    app = FastAPI()
    app.include_router(auth_router, prefix="/api")
    app.include_router(watchlists_router, prefix="/api")
    app.state.auth_service = AuthService(
        verifier=FixedVerifier(),
        sessions=SessionManager(
            database,
            ttl=timedelta(hours=24),
            now=lambda: clock_now,
        ),
        cookie_name="novae_session",
        cookie_secure=False,
    )
    app.state.watchlist_store = WatchlistStore(database)
    return TestClient(app)


def test_server_watchlist_requires_authorization(tmp_path) -> None:
    client = build_client(tmp_path)

    assert client.get("/api/watchlists").status_code == 401
    assert client.post(
        "/api/watchlists/items",
        json={"code": "600000", "name": "浦发银行"},
    ).status_code == 401


def test_authorized_watchlist_is_idempotent_and_removable(tmp_path) -> None:
    client = build_client(tmp_path)

    login = client.post(
        "/api/auth/session",
        json={"credential": "valid-owner-code"},
    )
    assert login.status_code == 200
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert login.json()["authorized"] is True

    for _ in range(2):
        response = client.post(
            "/api/watchlists/items",
            json={"code": "600000", "name": "浦发银行"},
        )
        assert response.status_code == 200

    watchlist = client.get("/api/watchlists").json()
    assert watchlist["market"] == "A"
    assert watchlist["name"] == "默认自选"
    assert [item["code"] for item in watchlist["items"]] == ["600000"]

    removed = client.delete("/api/watchlists/items/600000")
    assert removed.status_code == 204
    assert client.get("/api/watchlists").json()["items"] == []


def test_login_rejects_invalid_credential_without_echoing_it(tmp_path) -> None:
    client = build_client(tmp_path)

    response = client.post(
        "/api/auth/session",
        json={"credential": "wrong-secret-value"},
    )

    assert response.status_code == 401
    assert "wrong-secret-value" not in response.text


def test_login_rate_limits_repeated_failures(tmp_path) -> None:
    client = build_client(tmp_path)

    for _ in range(5):
        assert client.post(
            "/api/auth/session",
            json={"credential": "wrong-secret-value"},
        ).status_code == 401

    blocked = client.post(
        "/api/auth/session",
        json={"credential": "valid-owner-code"},
    )

    assert blocked.status_code == 429
    assert "valid-owner-code" not in blocked.text
