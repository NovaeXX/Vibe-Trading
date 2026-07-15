import json
from collections.abc import Callable
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

from novae_api.providers.ai.base import (
    AnalysisAuthenticationError,
    AnalysisResponseError,
    AnalysisUnavailableError,
)
from novae_api.providers.ai.openai_compatible import _decode_json_content


CODEX_RESPONSES_URL = "https://chatgpt.com/backend-api/codex/responses"


class OAuthToken(Protocol):
    access: str
    account_id: str


TokenLoader = Callable[[], OAuthToken]


def validate_codex_url(value: str) -> str:
    normalized = value.strip().rstrip("/")
    parsed = urlparse(normalized)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "chatgpt.com"
        or parsed.path != "/backend-api/codex/responses"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "Codex OAuth 仅允许访问 chatgpt.com 的固定 Responses 地址"
        )
    return normalized


def _load_oauth_token() -> OAuthToken:
    try:
        from oauth_cli_kit import get_token
    except ImportError:
        raise AnalysisAuthenticationError("服务器 Codex 登录组件未安装") from None
    try:
        token = get_token()
    except Exception:
        raise AnalysisAuthenticationError("服务器 Codex 尚未登录或登录已过期") from None
    if not (
        token
        and getattr(token, "access", None)
        and getattr(token, "account_id", None)
    ):
        raise AnalysisAuthenticationError("服务器 Codex 尚未登录或登录已过期")
    return token


def _streamed_text(raw: str) -> str:
    chunks: list[str] = []
    for line in raw.splitlines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            continue
        event_type = event.get("type")
        if event_type == "response.output_text.delta":
            delta = event.get("delta")
            if isinstance(delta, str):
                chunks.append(delta)
        elif event_type in {"error", "response.failed"}:
            raise AnalysisUnavailableError("服务器 Codex 分析失败")
    if not chunks:
        raise AnalysisResponseError("服务器 Codex 未返回分析正文")
    return "".join(chunks)


class CodexOAuthAnalysisModel:
    def __init__(
        self,
        *,
        model: str,
        token_loader: TokenLoader | None = None,
        client: httpx.AsyncClient | None = None,
        timeout: float = 180.0,
        endpoint: str = CODEX_RESPONSES_URL,
    ) -> None:
        self._model = model.strip()
        self._token_loader = token_loader or _load_oauth_token
        self._client = client
        self._timeout = timeout
        self._endpoint = validate_codex_url(endpoint)

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(model={self._model!r})"

    async def generate_json(
        self,
        *,
        system: str,
        payload: dict[str, Any],
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        token = self._token()
        prompt = json.dumps(
            {"payload": payload, "required_json_schema": schema},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        body = {
            "model": self._model,
            "store": False,
            "stream": True,
            "instructions": system,
            "input": [
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": prompt}],
                }
            ],
            "text": {"verbosity": "low"},
            "include": ["reasoning.encrypted_content"],
        }
        headers = {
            "Authorization": f"Bearer {token.access}",
            "chatgpt-account-id": str(token.account_id),
            "OpenAI-Beta": "responses=experimental",
            "originator": "novae",
            "User-Agent": "novae-api (python)",
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
        }
        response = await self._post(headers=headers, body=body)
        return _decode_json_content(_streamed_text(response.text))

    def _token(self) -> OAuthToken:
        try:
            token = self._token_loader()
        except AnalysisAuthenticationError:
            raise
        except Exception:
            raise AnalysisAuthenticationError(
                "服务器 Codex 尚未登录或登录已过期"
            ) from None
        if not (
            getattr(token, "access", None)
            and getattr(token, "account_id", None)
        ):
            raise AnalysisAuthenticationError(
                "服务器 Codex 尚未登录或登录已过期"
            )
        return token

    async def _post(
        self,
        *,
        headers: dict[str, str],
        body: dict[str, Any],
    ) -> httpx.Response:
        try:
            if self._client is not None:
                response = await self._client.post(
                    self._endpoint,
                    headers=headers,
                    json=body,
                    timeout=self._timeout,
                )
            else:
                async with httpx.AsyncClient(
                    timeout=self._timeout,
                    follow_redirects=False,
                ) as client:
                    response = await client.post(
                        self._endpoint,
                        headers=headers,
                        json=body,
                    )
        except httpx.TimeoutException:
            raise AnalysisUnavailableError("服务器 Codex 响应超时") from None
        except httpx.HTTPError:
            raise AnalysisUnavailableError("服务器 Codex 暂时不可用") from None
        if response.status_code in {401, 403}:
            raise AnalysisAuthenticationError("服务器 Codex 登录已过期")
        if response.is_error:
            raise AnalysisUnavailableError(
                f"服务器 Codex 暂时不可用（HTTP {response.status_code}）"
            )
        return response
