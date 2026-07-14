from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import AnyHttpUrl, SecretStr

from novae_api.config import get_settings
from novae_api.models.common import ContractModel
from novae_api.security.member_identity import derive_member_id
from novae_api.security.passcode import OwnerPasscodeVerifier
from novae_api.security.sessions import (
    CreatedSession,
    ResolvedSession,
    SessionManager,
    SessionScope,
)
from novae_api.services.model_connection import (
    InvalidModelConnectionUrl,
    ModelConnectionRejected,
    ModelConnectionValidator,
)
from novae_api.storage.database import Database

class RedactedValidationErrorRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        route_handler = super().get_route_handler()

        async def redacted_route_handler(request: Request) -> Response:
            try:
                return await route_handler(request)
            except RequestValidationError:
                return JSONResponse(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    content={"detail": "请求参数无效"},
                )

        return redacted_route_handler


router = APIRouter(tags=["auth"], route_class=RedactedValidationErrorRoute)


class CredentialVerifier(Protocol):
    def verify(self, credential: str) -> bool: ...


class ConnectionValidator(Protocol):
    def validate(
        self,
        credential: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None: ...


class InvalidCredential(ValueError):
    pass


class TooManyAttempts(RuntimeError):
    pass


class PersonalApiUnavailable(RuntimeError):
    pass


class AuthService:
    def __init__(
        self,
        *,
        verifier: CredentialVerifier,
        sessions: SessionManager,
        cookie_name: str,
        cookie_secure: bool,
        model_validator: ConnectionValidator | None = None,
        member_identity_secret: str | None = None,
        max_failures: int = 5,
        failure_window: timedelta = timedelta(minutes=10),
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.verifier = verifier
        self.sessions = sessions
        self.cookie_name = cookie_name
        self.cookie_secure = cookie_secure
        self.model_validator = model_validator
        self._member_identity_secret = member_identity_secret
        self._max_failures = max_failures
        self._failure_window = failure_window
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._failures: dict[str, deque[datetime]] = defaultdict(deque)

    @property
    def personal_api_enabled(self) -> bool:
        return bool(
            self.model_validator is not None
            and self._member_identity_secret
            and self._member_identity_secret.strip()
        )

    def _active_failures(self, client_key: str) -> tuple[datetime, deque[datetime]]:
        now = self._now()
        failures = self._failures[client_key]
        cutoff = now - self._failure_window
        while failures and failures[0] < cutoff:
            failures.popleft()
        if len(failures) >= self._max_failures:
            raise TooManyAttempts
        return now, failures

    def authenticate(self, credential: str, *, client_key: str) -> CreatedSession:
        now, failures = self._active_failures(client_key)
        if not self.verifier.verify(credential):
            failures.append(now)
            raise InvalidCredential
        failures.clear()
        return self.sessions.create("owner", scope=SessionScope.OWNER)

    def connect(
        self,
        credential: str,
        *,
        client_key: str,
        provider: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> CreatedSession:
        now, failures = self._active_failures(client_key)
        if self.verifier.verify(credential):
            failures.clear()
            return self.sessions.create("owner", scope=SessionScope.OWNER)
        if not self.personal_api_enabled:
            failures.append(now)
            raise PersonalApiUnavailable

        assert self.model_validator is not None
        assert self._member_identity_secret is not None
        try:
            self.model_validator.validate(
                credential,
                provider=provider,
                model=model,
                base_url=base_url,
            )
        except ModelConnectionRejected:
            failures.append(now)
            raise
        failures.clear()
        member_id = derive_member_id(
            credential,
            secret=self._member_identity_secret,
        )
        return self.sessions.create(member_id, scope=SessionScope.MEMBER)

    def resolve(self, token: str | None) -> ResolvedSession | None:
        return self.sessions.resolve(token)


class AuthRequest(ContractModel):
    credential: SecretStr


class ConnectRequest(ContractModel):
    credential: SecretStr
    provider: str | None = None
    model: str | None = None
    base_url: AnyHttpUrl | None = None


class AuthStatus(ContractModel):
    authorized: bool
    expires_at: datetime | None = None
    scope: SessionScope | None = None
    personal_api_enabled: bool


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
        model_validator=ModelConnectionValidator(
            allowed_hosts=settings.model_api_allowed_hosts,
        ),
        member_identity_secret=(
            settings.member_identity_secret.get_secret_value()
            if settings.personal_api_enabled and settings.member_identity_secret
            else None
        ),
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
    if session.scope is not SessionScope.OWNER:
        raise HTTPException(status_code=403, detail="需要所有者权限")
    return session.owner_id


def require_connected(
    session: ResolvedSession | None = Depends(resolve_request_session),
) -> ResolvedSession:
    if session is None:
        raise HTTPException(status_code=401, detail="需要有效连接")
    return session


def is_request_authorized(request: Request) -> bool:
    service = get_auth_service(request)
    return service.resolve(request.cookies.get(service.cookie_name)) is not None


def _set_session_cookie(
    response: Response,
    service: AuthService,
    created: CreatedSession,
) -> None:
    response.set_cookie(
        key=service.cookie_name,
        value=created.token,
        expires=created.expires_at,
        httponly=True,
        secure=service.cookie_secure,
        samesite="strict",
        path="/",
    )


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
    _set_session_cookie(response, service, created)
    return AuthStatus(
        authorized=True,
        expires_at=created.expires_at,
        scope=created.scope,
        personal_api_enabled=service.personal_api_enabled,
    )


@router.post("/auth/connect", response_model=AuthStatus)
def connect(
    payload: ConnectRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthStatus:
    client_key = request.client.host if request.client else "unknown"
    try:
        created = service.connect(
            payload.credential.get_secret_value(),
            client_key=client_key,
            provider=payload.provider,
            model=payload.model,
            base_url=str(payload.base_url) if payload.base_url else None,
        )
    except TooManyAttempts as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="尝试次数过多，请稍后再试",
        ) from error
    except PersonalApiUnavailable as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="个人 API 连接能力当前不可用",
        ) from error
    except InvalidModelConnectionUrl as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="连接地址不可用",
        ) from error
    except ModelConnectionRejected as error:
        raise HTTPException(status_code=401, detail="连接验证失败") from error

    _set_session_cookie(response, service, created)
    return AuthStatus(
        authorized=True,
        expires_at=created.expires_at,
        scope=created.scope,
        personal_api_enabled=service.personal_api_enabled,
    )


@router.get("/auth/session", response_model=AuthStatus)
def read_session(
    session: ResolvedSession | None = Depends(resolve_request_session),
    service: AuthService = Depends(get_auth_service),
) -> AuthStatus:
    return AuthStatus(
        authorized=session is not None,
        expires_at=session.expires_at if session else None,
        scope=session.scope if session else None,
        personal_api_enabled=service.personal_api_enabled,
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
