from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr


class PluginApiError(RuntimeError):
    def __init__(self, code: str, trace_id: str) -> None:
        self.code = code
        self.trace_id = trace_id
        super().__init__(f"Tonghuashun plugin error {code} (trace {trace_id})")


@dataclass(frozen=True, slots=True)
class PluginResponse:
    trace_id: str
    data: dict[str, Any]


class TonghuasunClient:
    def __init__(
        self,
        *,
        base_url: str,
        token: str | SecretStr,
        client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.base_url = base_url
        self._token = token if isinstance(token, SecretStr) else SecretStr(token)
        self._client = client or httpx.Client(
            base_url=base_url,
            timeout=timeout_seconds,
        )

    def __repr__(self) -> str:
        return f"TonghuasunClient(base_url={self.base_url!r})"

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "X-Tonghuasun-Codex-Token": self._token.get_secret_value(),
            "Content-Type": "application/json",
        }

    def request(self, path: str, payload: dict[str, Any]) -> PluginResponse:
        response = self._client.post(path, json=payload, headers=self._headers)
        response.raise_for_status()
        envelope = response.json()
        trace_id = str(envelope.get("traceId") or "")
        if envelope.get("ok") is not True:
            error = envelope.get("error") or {}
            raise PluginApiError(str(error.get("code") or "api_error"), trace_id)
        return PluginResponse(
            trace_id=trace_id,
            data=dict(envelope.get("data") or {}),
        )

    def health(self) -> PluginResponse:
        response = self._client.get("/health", headers=self._headers)
        response.raise_for_status()
        envelope = response.json()
        trace_id = str(envelope.get("traceId") or "")
        if envelope.get("ok") is not True:
            error = envelope.get("error") or {}
            raise PluginApiError(str(error.get("code") or "api_error"), trace_id)
        return PluginResponse(trace_id=trace_id, data=dict(envelope.get("data") or {}))
