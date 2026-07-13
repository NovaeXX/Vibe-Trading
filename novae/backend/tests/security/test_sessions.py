import hashlib
from datetime import datetime, timedelta, timezone

from novae_api.security.sessions import SessionManager
from novae_api.storage.database import Database


def test_session_token_is_hashed_and_expires(tmp_path) -> None:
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
            "SELECT id_hash, owner_id FROM auth_sessions"
        ).fetchone()
    assert row is not None
    assert row["id_hash"] == hashlib.sha256(created.token.encode()).hexdigest()
    assert row["id_hash"] != created.token
    assert row["owner_id"] == "owner"
    assert sessions.resolve(created.token) is not None

    current[0] += timedelta(hours=2)

    assert sessions.resolve(created.token) is None


def test_revoked_session_cannot_be_reused(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    sessions = SessionManager(database)
    created = sessions.create("owner")

    sessions.revoke(created.token)

    assert sessions.resolve(created.token) is None
