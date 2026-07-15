import asyncio
import json

import httpx
import pytest

from novae_api.providers.ai.base import (
    AnalysisAuthenticationError,
    AnalysisResponseError,
)
from novae_api.providers.ai.openai_compatible import OpenAICompatibleAnalysisModel


def test_openai_compatible_model_returns_valid_json_without_leaking_key() -> None:
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["authorization"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"events":[{"id":"evt-1"}]}'}}
                ]
            },
        )

    key = "sk-test-secret-value"
    async def scenario() -> tuple[dict, OpenAICompatibleAnalysisModel]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = OpenAICompatibleAnalysisModel(
                api_key=key,
                base_url="https://api.openai.com/v1",
                model="gpt-5-mini",
                client=client,
            )
            result = await model.generate_json(
                system="只返回 JSON",
                payload={"events": [{"id": "evt-1"}]},
                schema={"type": "object"},
            )
            return result, model

    result, model = asyncio.run(scenario())

    assert result == {"events": [{"id": "evt-1"}]}
    assert captured["authorization"] == f"Bearer {key}"
    assert captured["body"]["response_format"]["type"] == "json_object"
    assert key not in repr(model)


def test_openai_compatible_model_redacts_authentication_failures() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"invalid {request.headers['authorization']}")

    key = "sk-never-log-this"
    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = OpenAICompatibleAnalysisModel(
                api_key=key,
                base_url="https://api.openai.com/v1",
                model="gpt-5-mini",
                client=client,
            )
            with pytest.raises(AnalysisAuthenticationError) as caught:
                await model.generate_json(system="system", payload={}, schema={})
            assert key not in str(caught.value)

    asyncio.run(scenario())


def test_openai_compatible_model_rejects_non_json_content() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not-json"}}]},
        )

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = OpenAICompatibleAnalysisModel(
                api_key="sk-test",
                base_url="https://api.openai.com/v1",
                model="gpt-5-mini",
                client=client,
            )
            with pytest.raises(AnalysisResponseError):
                await model.generate_json(system="system", payload={}, schema={})

    asyncio.run(scenario())
