import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum

from novae_api.storage.database import Database


class SessionScope(str, Enum):
    OWNER = "owner"
    MEMBER = "member"


@dataclass(frozen=True, slots=True)
class CreatedSession:
    token: str
    owner_id: str
    expires_at: datetime
    scope: SessionScope


@dataclass(frozen=True, slots=True)
class ResolvedSession:
    owner_id: str
    expires_at: datetime
    scope: SessionScope


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _storage_time(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone-aware datetime is required")
    return value.astimezone(timezone.utc).isoformat()


class SessionManager:
    def __init__(
        self,
        database: Database,
        *,
        ttl: timedelta = timedelta(hours=24),
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if ttl.total_seconds() <= 0:
            raise ValueError("session ttl must be positive")
        self._database = database
        self._ttl = ttl
        self._now = now or (lambda: datetime.now(timezone.utc))

    def create(
        self,
        owner_id: str,
        *,
        scope: SessionScope = SessionScope.OWNER,
    ) -> CreatedSession:
        normalized_owner = owner_id.strip()
        if not normalized_owner:
            raise ValueError("owner id cannot be empty")
        if not isinstance(scope, SessionScope):
            raise ValueError("invalid session scope")
        now = self._now()
        expires_at = now + self._ttl
        token = secrets.token_urlsafe(32)
        token_hash = _hash_token(token)
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                "DELETE FROM auth_sessions WHERE expires_at <= ?",
                (_storage_time(now),),
            )
            connection.execute(
                """
                INSERT INTO auth_sessions (
                    id_hash, owner_id, expires_at, created_at, last_seen_at, scope
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    token_hash,
                    normalized_owner,
                    _storage_time(expires_at),
                    _storage_time(now),
                    _storage_time(now),
                    scope.value,
                ),
            )
        return CreatedSession(
            token=token,
            owner_id=normalized_owner,
            expires_at=expires_at,
            scope=scope,
        )

    def resolve(self, token: str | None) -> ResolvedSession | None:
        if not token:
            return None
        token_hash = _hash_token(token)
        now = self._now()
        with self._database.transaction(immediate=True) as connection:
            row = connection.execute(
                """
                SELECT owner_id, expires_at, scope
                FROM auth_sessions
                WHERE id_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            try:
                scope = SessionScope(row["scope"])
            except ValueError:
                return None
            expires_at = datetime.fromisoformat(row["expires_at"])
            if expires_at <= now.astimezone(timezone.utc):
                connection.execute(
                    "DELETE FROM auth_sessions WHERE id_hash = ?",
                    (token_hash,),
                )
                return None
            connection.execute(
                "UPDATE auth_sessions SET last_seen_at = ? WHERE id_hash = ?",
                (_storage_time(now), token_hash),
            )
        return ResolvedSession(
            owner_id=row["owner_id"],
            expires_at=expires_at,
            scope=scope,
        )

    def revoke(self, token: str | None) -> None:
        if not token:
            return
        with self._database.transaction(immediate=True) as connection:
            connection.execute(
                "DELETE FROM auth_sessions WHERE id_hash = ?",
                (_hash_token(token),),
            )
