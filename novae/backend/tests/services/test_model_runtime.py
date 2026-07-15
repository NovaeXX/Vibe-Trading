from dataclasses import dataclass

import pytest
from pydantic import SecretStr, ValidationError

from novae_api.services.model_connection import InvalidModelConnectionUrl
from novae_api.services.model_runtime import ModelRuntime, TransientModelConfig


@dataclass
class FakeModel:
    name: str


def test_owner_runtime_selects_server_codex_without_personal_key() -> None:
    runtime = ModelRuntime(
        allowed_hosts=("api.openai.com",),
        codex_factory=lambda model: FakeModel(model),
        personal_factory=lambda config: FakeModel(config.model),
        resolver=lambda host: ("93.184.216.34",),
    )

    model = runtime.resolve(
        TransientModelConfig(kind="server_codex", model="gpt-5-codex")
    )

    assert model == FakeModel("gpt-5-codex")


def test_personal_runtime_requires_key_and_public_allowlisted_https_url() -> None:
    with pytest.raises(ValidationError):
        TransientModelConfig(
            kind="personal_api",
            model="gpt-5-mini",
            base_url="https://api.openai.com/v1",
        )

    runtime = ModelRuntime(
        allowed_hosts=("api.openai.com",),
        codex_factory=lambda model: FakeModel(model),
        personal_factory=lambda config: FakeModel(config.model),
        resolver=lambda host: ("93.184.216.34",),
    )
    config = TransientModelConfig(
        kind="personal_api",
        model="gpt-5-mini",
        base_url="https://api.openai.com/v1",
        api_key=SecretStr("sk-local-only"),
    )

    assert runtime.resolve(config) == FakeModel("gpt-5-mini")
    assert "sk-local-only" not in repr(config)

    with pytest.raises(InvalidModelConnectionUrl):
        runtime.resolve(
            TransientModelConfig(
                kind="personal_api",
                model="gpt-5-mini",
                base_url="https://localhost/v1",
                api_key=SecretStr("sk-local-only"),
            )
        )
