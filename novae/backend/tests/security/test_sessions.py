import hashlib
from datetime import datetime, timedelta, timezone

from novae_api.security.sessions import SessionManager
from novae_api.storage.database import Database
from novae_api.storage.schema import MIGRATIONS, SCHEMA_META_STATEMENT


def session_manager(tmp_path) -> SessionManager:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return SessionManager(database)


def test_session_round_trip_keeps_scope(tmp_path) -> None:
    from novae_api.security.sessions import SessionScope

    manager = session_manager(tmp_path)

    created = manager.create("api:abc", scope=SessionScope.MEMBER)
    resolved = manager.resolve(created.token)

    assert resolved is not None
    assert resolved.owner_id == "api:abc"
    assert resolved.scope is SessionScope.MEMBER


def test_session_with_unknown_scope_is_rejected(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    manager = SessionManager(database)
    created = manager.create("api:abc")

    with database.connection() as connection:
        connection.execute(
            "UPDATE auth_sessions SET scope = 'unknown' WHERE id_hash = ?",
            (hashlib.sha256(created.token.encode()).hexdigest(),),
        )

    assert manager.resolve(created.token) is None


def test_version_two_session_migrates_to_owner_scope(tmp_path) -> None:
    current = datetime(2026, 7, 13, 4, 0, tzinfo=timezone.utc)
    token = "legacy-token"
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
            INSERT INTO auth_sessions (
                id_hash, owner_id, expires_at, created_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                hashlib.sha256(token.encode()).hexdigest(),
                "owner",
                (current + timedelta(hours=1)).isoformat(),
                current.isoformat(),
                current.isoformat(),
            ),
        )

    database.initialize()
    resolved = SessionManager(database, now=lambda: current).resolve(token)

    assert resolved is not None
    assert resolved.scope.value == "owner"


def test_session_token_is_hashed_and_expires(tmp_path) -> None:
    from novae_api.security.sessions import SessionScope

    current = [datetime(2026, 7, 13, 4, 0, tzinfo=timezone.utc)]
    database = Database(tmp_path / "novae.db")
    database.initialize()
    sessions = SessionManager(
        database,
        ttl=timedelta(hours=1),
        now=lambda: current[0],
    )

    created = sessions.create("owner")

    with database.connection() as connection:
        row = connection.execute(
            "SELECT id_hash, owner_id, scope FROM auth_sessions"
        ).fetchone()
    assert row is not None
    assert row["id_hash"] == hashlib.sha256(created.token.encode()).hexdigest()
    assert row["id_hash"] != created.token
    assert row["owner_id"] == "owner"
    assert row["scope"] == "owner"
    resolved = sessions.resolve(created.token)
    assert resolved is not None
    assert resolved.scope is SessionScope.OWNER

    current[0] += timedelta(hours=2)

    assert sessions.resolve(created.token) is None


def test_revoked_session_cannot_be_reused(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    sessions = SessionManager(database)
    created = sessions.create("owner")

    sessions.revoke(created.token)

    assert sessions.resolve(created.token) is None
