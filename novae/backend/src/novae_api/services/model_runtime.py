import ipaddress
from collections.abc import Callable, Iterable
from typing import Literal

import httpx
from pydantic import AnyHttpUrl, Field, SecretStr, model_validator

from novae_api.models.common import ContractModel
from novae_api.providers.ai.base import AnalysisModel
from novae_api.providers.ai.codex_oauth import CodexOAuthAnalysisModel
from novae_api.providers.ai.openai_compatible import OpenAICompatibleAnalysisModel
from novae_api.services.model_connection import (
    InvalidModelConnectionUrl,
    resolve_host_addresses,
)


class TransientModelConfig(ContractModel):
    kind: Literal["server_codex", "personal_api"]
    provider: str = "openai"
    model: str = Field(min_length=1, max_length=120)
    base_url: AnyHttpUrl | None = None
    api_key: SecretStr | None = None

    @model_validator(mode="after")
    def validate_personal_config(self) -> "TransientModelConfig":
        if self.kind == "personal_api" and (
            self.api_key is None
            or not self.api_key.get_secret_value().strip()
            or self.base_url is None
        ):
            raise ValueError("personal API requires key and base URL")
        if self.provider.strip().lower() != "openai":
            raise ValueError("only OpenAI-compatible personal APIs are supported")
        return self


AddressResolver = Callable[[str], Iterable[str]]
CodexFactory = Callable[[str], AnalysisModel]
PersonalFactory = Callable[[TransientModelConfig], AnalysisModel]


class ModelRuntime:
    def __init__(
        self,
        *,
        allowed_hosts: tuple[str, ...],
        codex_factory: CodexFactory | None = None,
        personal_factory: PersonalFactory | None = None,
        resolver: AddressResolver | None = None,
    ) -> None:
        self._allowed_hosts = frozenset(
            host.strip().lower().rstrip(".")
            for host in allowed_hosts
            if host.strip()
        )
        self._codex_factory = codex_factory or (
            lambda model: CodexOAuthAnalysisModel(model=model)
        )
        self._personal_factory = personal_factory or self._create_personal
        self._resolver = resolver or resolve_host_addresses

    def resolve(self, config: TransientModelConfig) -> AnalysisModel:
        if config.kind == "server_codex":
            return self._codex_factory(config.model)
        self._validate_personal_url(str(config.base_url))
        return self._personal_factory(config)

    @staticmethod
    def _create_personal(config: TransientModelConfig) -> AnalysisModel:
        assert config.api_key is not None
        assert config.base_url is not None
        return OpenAICompatibleAnalysisModel(
            api_key=config.api_key,
            base_url=str(config.base_url),
            model=config.model,
        )

    def _validate_personal_url(self, value: str) -> None:
        try:
            url = httpx.URL(value)
        except (TypeError, ValueError):
            raise InvalidModelConnectionUrl("连接地址不可用") from None
        host = (url.host or "").lower().rstrip(".")
        if (
            url.scheme != "https"
            or not host
            or url.username
            or url.password
            or url.query
            or url.fragment
            or host == "localhost"
            or host.endswith(".localhost")
            or host not in self._allowed_hosts
        ):
            raise InvalidModelConnectionUrl("连接地址不可用")
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            try:
                addresses = tuple(self._resolver(host))
            except (OSError, ValueError):
                raise InvalidModelConnectionUrl("连接地址不可用") from None
            if not addresses or any(
                not self._is_global_ip(address) for address in addresses
            ):
                raise InvalidModelConnectionUrl("连接地址不可用")
            return
        if not literal.is_global:
            raise InvalidModelConnectionUrl("连接地址不可用")

    @staticmethod
    def _is_global_ip(value: str) -> bool:
        try:
            return ipaddress.ip_address(value).is_global
        except ValueError:
            return False
