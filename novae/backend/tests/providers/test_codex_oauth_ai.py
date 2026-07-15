import asyncio
from dataclasses import dataclass

import httpx
import pytest

from novae_api.providers.ai.base import AnalysisAuthenticationError
from novae_api.providers.ai.codex_oauth import (
    CODEX_RESPONSES_URL,
    CodexOAuthAnalysisModel,
    validate_codex_url,
)


@dataclass
class Token:
    access: str
    account_id: str


def test_codex_oauth_model_parses_streamed_json() -> None:
    captured: dict[str, str] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers.get("authorization", "")
        captured["account"] = request.headers.get("chatgpt-account-id", "")
        body = "\n\n".join(
            (
                'data: {"type":"response.output_text.delta","delta":"{\\"events\\":["}',
                'data: {"type":"response.output_text.delta","delta":"{\\"id\\":\\"evt-1\\"}]}"}',
                'data: {"type":"response.completed","response":{"status":"completed"}}',
                "data: [DONE]",
            )
        )
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    async def scenario() -> tuple[dict, CodexOAuthAnalysisModel]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = CodexOAuthAnalysisModel(
                model="gpt-5-codex",
                token_loader=lambda: Token("oauth-secret", "account-1"),
                client=client,
            )
            result = await model.generate_json(
                system="只返回 JSON",
                payload={"events": []},
                schema={"type": "object"},
            )
            return result, model

    result, model = asyncio.run(scenario())

    assert result == {"events": [{"id": "evt-1"}]}
    assert captured == {
        "url": CODEX_RESPONSES_URL,
        "authorization": "Bearer oauth-secret",
        "account": "account-1",
    }
    assert "oauth-secret" not in repr(model)


def test_codex_oauth_model_redacts_unauthorized_response() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=request.headers["authorization"])

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = CodexOAuthAnalysisModel(
                model="gpt-5-codex",
                token_loader=lambda: Token("oauth-never-log", "account-1"),
                client=client,
            )
            with pytest.raises(AnalysisAuthenticationError) as caught:
                await model.generate_json(system="system", payload={}, schema={})
            assert "oauth-never-log" not in str(caught.value)

    asyncio.run(scenario())


def test_codex_oauth_tokens_can_only_use_the_fixed_chatgpt_endpoint() -> None:
    assert validate_codex_url(CODEX_RESPONSES_URL) == CODEX_RESPONSES_URL
    with pytest.raises(ValueError):
        validate_codex_url("https://example.com/v1/responses")
