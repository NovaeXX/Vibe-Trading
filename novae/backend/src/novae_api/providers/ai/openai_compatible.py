import json
from typing import Any

import httpx
from pydantic import SecretStr

from novae_api.providers.ai.base import (
    AnalysisAuthenticationError,
    AnalysisResponseError,
    AnalysisUnavailableError,
)


def _decode_json_content(value: Any) -> dict[str, Any]:
    if not isinstance(value, str):
        raise AnalysisResponseError("分析服务返回了无法解析的结构")
    content = value.strip()
    if content.startswith("```"):
        lines = content.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            content = "\n".join(lines[1:-1])
            if content.lstrip().startswith("json"):
                content = content.lstrip()[4:].lstrip()
    try:
        decoded = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        raise AnalysisResponseError("分析服务未返回有效 JSON") from None
    if not isinstance(decoded, dict):
        raise AnalysisResponseError("分析服务返回的 JSON 顶层必须是对象")
    return decoded


class OpenAICompatibleAnalysisModel:
    def __init__(
        self,
        *,
        api_key: str | SecretStr,
        base_url: str,
        model: str,
        client: httpx.AsyncClient | None = None,
        timeout: float = 120.0,
    ) -> None:
        self._api_key = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        self._base_url = base_url.rstrip("/")
        self._model = model.strip()
        self._client = client
        self._timeout = timeout

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}(base_url={self._base_url!r}, "
            f"model={self._model!r})"
        )

    async def generate_json(
        self,
        *,
        system: str,
        payload: dict[str, Any],
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        prompt = json.dumps(
            {"payload": payload, "required_json_schema": schema},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        body = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        response = await self._post(body)
        try:
            raw = response.json()
            content = raw["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise AnalysisResponseError("分析服务响应缺少 JSON 正文") from None
        return _decode_json_content(content)

    async def _post(self, body: dict[str, Any]) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        endpoint = f"{self._base_url}/chat/completions"
        try:
            if self._client is not None:
                response = await self._client.post(
                    endpoint,
                    headers=headers,
                    json=body,
                    timeout=self._timeout,
                )
            else:
                async with httpx.AsyncClient(
                    timeout=self._timeout,
                    follow_redirects=False,
                ) as client:
                    response = await client.post(endpoint, headers=headers, json=body)
        except httpx.TimeoutException:
            raise AnalysisUnavailableError("分析服务响应超时") from None
        except httpx.HTTPError:
            raise AnalysisUnavailableError("分析服务暂时不可用") from None
        if response.status_code in {401, 403}:
            raise AnalysisAuthenticationError("个人 API 认证失败")
        if response.is_error:
            raise AnalysisUnavailableError(
                f"分析服务暂时不可用（HTTP {response.status_code}）"
            )
        return response
