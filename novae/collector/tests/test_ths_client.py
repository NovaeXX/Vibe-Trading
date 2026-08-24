import json

import httpx
import pytest

from novae_collector.ths_client import PluginApiError, TonghuasunClient


def test_request_adds_local_token_and_parses_standard_envelope() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["token"] = request.headers.get("X-Tonghuasun-Codex-Token")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"ok": True, "traceId": "trace-1", "data": {"items": [1]}},
        )

    transport = httpx.MockTransport(handler)
    client = TonghuasunClient(
        base_url="http://127.0.0.1:17180",
        token="plugin-token",
        client=httpx.Client(
            base_url="http://127.0.0.1:17180", transport=transport
        ),
    )

    response = client.request("/api/v2/quotes/snapshot", {"codes": ["600000"]})

    assert response.trace_id == "trace-1"
    assert response.data == {"items": [1]}
    assert seen == {"token": "plugin-token", "body": {"codes": ["600000"]}}
    assert "plugin-token" not in repr(client)


def test_plugin_error_exposes_code_and_trace_but_not_local_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "ok": False,
                "traceId": "trace-failed",
                "error": {"code": "HOST_OFFLINE", "message": "ignored"},
            },
        )

    client = TonghuasunClient(
        base_url="http://127.0.0.1:17180",
        token="plugin-token",
        client=httpx.Client(
            base_url="http://127.0.0.1:17180",
            transport=httpx.MockTransport(handler),
        ),
    )

    with pytest.raises(PluginApiError) as captured:
        client.request("/api/v2/markets/catalog", {"market": 1})

    assert captured.value.code == "HOST_OFFLINE"
    assert captured.value.trace_id == "trace-failed"
    assert "plugin-token" not in str(captured.value)


def test_health_uses_actual_plugin_health_route() -> None:
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(
            200,
            json={"ok": True, "traceId": "health-trace", "data": {"status": "ok"}},
        )

    client = TonghuasunClient(
        base_url="http://127.0.0.1:17180",
        token="plugin-token",
        client=httpx.Client(
            base_url="http://127.0.0.1:17180",
            transport=httpx.MockTransport(handler),
        ),
    )

    assert client.health().data == {"status": "ok"}
    assert paths == ["/health"]
