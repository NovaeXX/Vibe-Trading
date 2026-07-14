from collections.abc import Callable

import httpx
import pytest

from novae_api.services.model_connection import (
    InvalidModelConnectionUrl,
    ModelConnectionRejected,
    ModelConnectionValidator,
)


def build_validator(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    allowed_hosts: tuple[str, ...] = ("api.openai.com",),
) -> ModelConnectionValidator:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return ModelConnectionValidator(
        client=client,
        allowed_hosts=allowed_hosts,
        resolver=lambda host: ("93.184.216.34",),
    )


def test_openai_validation_uses_minimal_read_only_model_endpoint() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "gpt-5-mini"})

    validator = build_validator(handler)

    validator.validate(
        "sk-valid",
        provider="openai",
        model="gpt-5-mini",
        base_url="https://api.openai.com/v1",
    )

    assert len(seen) == 1
    assert seen[0].method == "GET"
    assert str(seen[0].url) == "https://api.openai.com/v1/models/gpt-5-mini"
    assert seen[0].headers["authorization"] == "Bearer sk-valid"
    assert "sk-valid" not in str(seen[0].url)


def test_openai_defaults_to_official_base_url_and_models_endpoint() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": []})

    validator = build_validator(handler)

    validator.validate("sk-valid", provider=None, model=None, base_url=None)

    assert str(seen[0].url) == "https://api.openai.com/v1/models"


@pytest.mark.parametrize(
    "base_url",
    [
        "http://api.openai.com/v1",
        "https://localhost/v1",
        "https://127.0.0.1/v1",
        "https://10.0.0.1/v1",
        "https://172.16.0.1/v1",
        "https://192.168.1.1/v1",
        "https://[::1]/v1",
        "https://user:password@api.openai.com/v1",
        "https://example.com/v1",
    ],
)
def test_validation_rejects_unsafe_or_unlisted_urls(base_url: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unsafe request was sent to {request.url}")

    validator = build_validator(handler)

    with pytest.raises(InvalidModelConnectionUrl):
        validator.validate("sk-do-not-send", provider="openai", base_url=base_url)


def test_validation_rejects_unknown_provider_without_sending_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unexpected request was sent to {request.url}")

    validator = build_validator(handler)

    with pytest.raises(ModelConnectionRejected, match="连接验证失败"):
        validator.validate("sk-secret", provider="unknown")


def test_provider_error_does_not_echo_credential() -> None:
    credential = "sk-sensitive-value"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"provider rejected {credential}")

    validator = build_validator(handler)

    with pytest.raises(ModelConnectionRejected) as captured:
        validator.validate(credential, provider="openai")

    assert credential not in str(captured.value)


def test_configured_https_host_can_be_validated() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": []})

    validator = build_validator(handler, allowed_hosts=("models.example.com",))

    validator.validate(
        "personal-key",
        provider="openai",
        base_url="https://models.example.com/openai/v1",
    )

    assert str(seen[0].url) == "https://models.example.com/openai/v1/models"


@pytest.mark.parametrize(
    "resolved_address",
    [
        "127.0.0.1",
        "10.0.0.8",
        "169.254.10.20",
        "192.0.2.10",
        "::1",
        "fc00::1",
        "fe80::1",
    ],
)
def test_allowlisted_domain_rejects_non_global_dns_results(
    resolved_address: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unsafe request was sent to {request.url}")

    validator = ModelConnectionValidator(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        allowed_hosts=("models.example.com",),
        resolver=lambda host: (resolved_address,),
    )

    with pytest.raises(InvalidModelConnectionUrl):
        validator.validate(
            "sk-do-not-send",
            provider="openai",
            base_url="https://models.example.com/v1",
        )


def test_allowlisted_domain_rejects_if_any_dns_result_is_non_global() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unsafe request was sent to {request.url}")

    validator = ModelConnectionValidator(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        allowed_hosts=("models.example.com",),
        resolver=lambda host: ("93.184.216.34", "127.0.0.1"),
    )

    with pytest.raises(InvalidModelConnectionUrl):
        validator.validate(
            "sk-do-not-send",
            provider="openai",
            base_url="https://models.example.com/v1",
        )


def test_allowlisted_domain_rejects_dns_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unexpected request was sent to {request.url}")

    def failed_resolver(host: str) -> tuple[str, ...]:
        raise OSError("dns unavailable")

    validator = ModelConnectionValidator(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        allowed_hosts=("models.example.com",),
        resolver=failed_resolver,
    )

    with pytest.raises(InvalidModelConnectionUrl, match="连接地址不可用"):
        validator.validate(
            "sk-do-not-send",
            provider="openai",
            base_url="https://models.example.com/v1",
        )
