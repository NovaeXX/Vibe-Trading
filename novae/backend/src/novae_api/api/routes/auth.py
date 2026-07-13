from collections import defaultdict, deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, SecretStr

from novae_api.config import get_settings
from novae_api.security.passcode import OwnerPasscodeVerifier
from novae_api.security.sessions import CreatedSession, ResolvedSession, SessionManager
from novae_api.storage.database import Database

router = APIRouter(tags=["auth"])


class CredentialVerifier(Protocol):
    def verify(self, credential: str) -> bool: ...


class InvalidCredential(ValueError):
    pass


class TooManyAttempts(RuntimeError):
    pass


class AuthService:
    def __init__(
        self,
        *,
        verifier: CredentialVerifier,
        sessions: SessionManager,
        cookie_name: str,
        cookie_secure: bool,
        max_failures: int = 5,
        failure_window: timedelta = timedelta(minutes=10),
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.verifier = verifier
        self.sessions = sessions
        self.cookie_name = cookie_name
        self.cookie_secure = cookie_secure
        self._max_failures = max_failures
        self._failure_window = failure_window
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._failures: dict[str, deque[datetime]] = defaultdict(deque)

    def authenticate(self, credential: str, *, client_key: str) -> CreatedSession:
        now = self._now()
        failures = self._failures[client_key]
        cutoff = now - self._failure_window
        while failures and failures[0] < cutoff:
            failures.popleft()
        if len(failures) >= self._max_failures:
            raise TooManyAttempts
        if not self.verifier.verify(credential):
            failures.append(now)
            raise InvalidCredential
        failures.clear()
        return self.sessions.create("owner")

    def resolve(self, token: str | None) -> ResolvedSession | None:
        return self.sessions.resolve(token)


class AuthRequest(BaseModel):
    credential: SecretStr


class AuthStatus(BaseModel):
    authorized: bool
    expires_at: datetime | None = None


def create_auth_service() -> AuthService:
    settings = get_settings()
    database = Database(settings.database_path)
    database.initialize()
    return AuthService(
        verifier=OwnerPasscodeVerifier(prefix=settings.owner_passcode_prefix),
        sessions=SessionManager(
            database,
            ttl=timedelta(hours=settings.session_ttl_hours),
        ),
        cookie_name=settings.session_cookie_name,
        cookie_secure=settings.session_cookie_secure,
        max_failures=settings.auth_max_failures,
        failure_window=timedelta(seconds=settings.auth_failure_window_seconds),
    )


def get_auth_service(request: Request) -> AuthService:
    service = getattr(request.app.state, "auth_service", None)
    if service is None:
        service = create_auth_service()
        request.app.state.auth_service = service
    return service


def resolve_request_session(
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> ResolvedSession | None:
    return service.resolve(request.cookies.get(service.cookie_name))


def require_owner(
    session: ResolvedSession | None = Depends(resolve_request_session),
) -> str:
    if session is None:
        raise HTTPException(status_code=401, detail="需要授权后才能同步自选股")
    return session.owner_id


def is_request_authorized(request: Request) -> bool:
    service = get_auth_service(request)
    return service.resolve(request.cookies.get(service.cookie_name)) is not None


@router.post("/auth/session", response_model=AuthStatus)
def create_session(
    payload: AuthRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthStatus:
    client_key = request.client.host if request.client else "unknown"
    try:
        created = service.authenticate(
            payload.credential.get_secret_value(),
            client_key=client_key,
        )
    except TooManyAttempts as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="尝试次数过多，请稍后再试",
        ) from error
    except InvalidCredential as error:
        raise HTTPException(status_code=401, detail="授权失败") from error
    response.set_cookie(
        key=service.cookie_name,
        value=created.token,
        expires=created.expires_at,
        httponly=True,
        secure=service.cookie_secure,
        samesite="strict",
        path="/",
    )
    return AuthStatus(authorized=True, expires_at=created.expires_at)


@router.get("/auth/session", response_model=AuthStatus)
def read_session(
    session: ResolvedSession | None = Depends(resolve_request_session),
) -> AuthStatus:
    return AuthStatus(
        authorized=session is not None,
        expires_at=session.expires_at if session else None,
    )


@router.delete("/auth/session", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> Response:
    service.sessions.revoke(request.cookies.get(service.cookie_name))
    response.delete_cookie(service.cookie_name, path="/", samesite="strict")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
