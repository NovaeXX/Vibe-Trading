from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from novae_api.api.routes.auth import AuthService, router as auth_router
from novae_api.api.routes.watchlists import router as watchlists_router
from novae_api.security.sessions import SessionManager, SessionScope
from novae_api.storage.database import Database
from novae_api.storage.schema import MIGRATIONS, SCHEMA_META_STATEMENT
from novae_api.storage.watchlists import DEFAULT_NAME, WatchlistStore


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
    app.state.session_manager = app.state.auth_service.sessions
    return TestClient(app)


def authorize(client: TestClient, owner_id: str, *, scope: SessionScope) -> None:
    session = client.app.state.session_manager.create(owner_id, scope=scope)
    client.cookies.set("novae_session", session.token)


def database_at_version_two(tmp_path) -> Database:
    database = Database(tmp_path / "novae.db")
    with database.transaction(immediate=True) as connection:
        connection.execute(SCHEMA_META_STATEMENT)
        for version in (1, 2):
            for statement in MIGRATIONS[version]:
                connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', '2')"
        )
        connection.execute(
            """
            INSERT INTO watchlists (id, owner_id, name, market, created_at, updated_at)
            VALUES ('legacy-watchlist', 'legacy-owner', ?, 'A', ?, ?)
            """,
            (
                DEFAULT_NAME,
                "2026-07-12T10:00:00+08:00",
                "2026-07-12T10:00:00+08:00",
            ),
        )
        connection.execute(
            """
            INSERT INTO watchlist_items (watchlist_id, code, name, added_at)
            VALUES ('legacy-watchlist', '600000', 'Pudong Bank', ?)
            """,
            ("2026-07-12T10:00:00+08:00",),
        )
    return database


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
    assert watchlist["items"][0]["market"] == "A"
    assert watchlist["items"][0]["symbol"] == "600000"
    assert watchlist["items"][0]["code"] == "600000"

    removed = client.delete("/api/watchlists/items/600000")
    assert removed.status_code == 204
    assert client.get("/api/watchlists").json()["items"] == []


def test_watchlist_distinguishes_same_symbol_across_markets(tmp_path) -> None:
    client = build_client(tmp_path)
    authorize(client, "owner", scope=SessionScope.OWNER)

    for market in ("US", "JP"):
        response = client.post(
            "/api/watchlists/items",
            json={"market": market, "symbol": "7203", "name": f"Toyota {market}"},
        )
        assert response.status_code == 200

    watchlist = client.get("/api/watchlists").json()

    assert watchlist["market"] == "A"
    assert {(item["market"], item["symbol"]) for item in watchlist["items"]} == {
        ("US", "7203"),
        ("JP", "7203"),
    }
    assert all("code" not in item for item in watchlist["items"])


def test_delete_uses_market_and_symbol_composite_key(tmp_path) -> None:
    client = build_client(tmp_path)
    authorize(client, "owner", scope=SessionScope.OWNER)

    for market in ("US", "JP"):
        assert client.post(
            "/api/watchlists/items",
            json={"market": market, "symbol": "7203", "name": f"Toyota {market}"},
        ).status_code == 200

    assert client.delete("/api/watchlists/items/US/7203").status_code == 204

    items = client.get("/api/watchlists").json()["items"]
    assert [(item["market"], item["symbol"]) for item in items] == [("JP", "7203")]


def test_member_session_can_sync_its_own_watchlist(tmp_path) -> None:
    client = build_client(tmp_path)
    authorize(client, "api:member-one", scope=SessionScope.MEMBER)

    added = client.post(
        "/api/watchlists/items",
        json={"market": "US", "symbol": "brk.b", "name": "Berkshire Hathaway"},
    )

    assert added.status_code == 200
    assert added.json()["market"] == "US"
    assert added.json()["symbol"] == "BRK.B"


def test_watchlists_are_isolated_by_session_owner(tmp_path) -> None:
    first_client = build_client(tmp_path)
    second_client = build_client(tmp_path)
    authorize(first_client, "api:first", scope=SessionScope.MEMBER)
    authorize(second_client, "api:second", scope=SessionScope.MEMBER)

    assert first_client.post(
        "/api/watchlists/items",
        json={"market": "KR", "symbol": "005930", "name": "Samsung Electronics"},
    ).status_code == 200

    assert second_client.get("/api/watchlists").json()["items"] == []

    assert second_client.post(
        "/api/watchlists/items",
        json={"market": "JP", "symbol": "7203", "name": "Toyota"},
    ).status_code == 200
    assert {(item["market"], item["symbol"]) for item in first_client.get("/api/watchlists").json()["items"]} == {
        ("KR", "005930")
    }


def test_watchlist_rejects_invalid_market_symbol_and_blank_name(tmp_path) -> None:
    client = build_client(tmp_path)
    authorize(client, "owner", scope=SessionScope.OWNER)

    invalid_payloads = [
        {"market": "EU", "symbol": "SAP", "name": "SAP"},
        {"market": "A", "symbol": "123456", "name": "Invalid A share"},
        {"market": "US", "symbol": "bad/symbol", "name": "Invalid"},
        {"market": "US", "symbol": "A" * 25, "name": "Too long"},
        {"market": "US", "symbol": "AAPL", "name": "   "},
    ]

    for payload in invalid_payloads:
        assert client.post("/api/watchlists/items", json=payload).status_code == 422


def test_migrated_a_share_item_remains_readable_through_legacy_response(tmp_path) -> None:
    database_at_version_two(tmp_path).initialize()
    client = build_client(tmp_path)
    authorize(client, "legacy-owner", scope=SessionScope.OWNER)

    response = client.get("/api/watchlists")

    assert response.status_code == 200
    assert response.json()["items"][0] == {
        "market": "A",
        "symbol": "600000",
        "code": "600000",
        "name": "Pudong Bank",
        "added_at": "2026-07-12T10:00:00+08:00",
    }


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
