import ipaddress
import socket
from collections.abc import Callable, Iterable
from urllib.parse import quote

import httpx

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
AddressResolver = Callable[[str], Iterable[str]]


def resolve_host_addresses(host: str) -> tuple[str, ...]:
    records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return tuple(record[4][0] for record in records)


class ModelConnectionRejected(ValueError):
    pass


class InvalidModelConnectionUrl(ModelConnectionRejected):
    pass


class ModelConnectionValidator:
    def __init__(
        self,
        *,
        allowed_hosts: tuple[str, ...],
        client: httpx.Client | None = None,
        resolver: AddressResolver | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._allowed_hosts = frozenset(
            host.strip().lower().rstrip(".") for host in allowed_hosts if host.strip()
        )
        self._client = client or httpx.Client(timeout=timeout, follow_redirects=False)
        self._resolver = resolver or resolve_host_addresses

    def validate(
        self,
        credential: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None:
        if not credential.strip():
            raise ModelConnectionRejected("连接验证失败")
        if (provider or "openai").strip().lower() != "openai":
            raise ModelConnectionRejected("连接验证失败")

        validated_base_url = self._validate_base_url(base_url or DEFAULT_OPENAI_BASE_URL)
        endpoint = f"{str(validated_base_url).rstrip('/')}/models"
        normalized_model = (model or "").strip()
        if normalized_model:
            endpoint = f"{endpoint}/{quote(normalized_model, safe='')}"

        try:
            response = self._client.get(
                endpoint,
                headers={
                    "Authorization": f"Bearer {credential}",
                    "Accept": "application/json",
                },
                follow_redirects=False,
            )
            response.raise_for_status()
        except httpx.HTTPError:
            raise ModelConnectionRejected("连接验证失败") from None

    def _validate_base_url(self, value: str) -> httpx.URL:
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
        self._validate_public_destination(host)
        return url

    def _validate_public_destination(self, host: str) -> None:
        try:
            literal_address = ipaddress.ip_address(host)
        except ValueError:
            try:
                resolved_addresses = tuple(self._resolver(host))
            except (OSError, ValueError):
                raise InvalidModelConnectionUrl("连接地址不可用") from None
            if not resolved_addresses or any(
                not self._is_global_ip(address) for address in resolved_addresses
            ):
                raise InvalidModelConnectionUrl("连接地址不可用")
            return
        if not literal_address.is_global:
            raise InvalidModelConnectionUrl("连接地址不可用")

    @staticmethod
    def _is_global_ip(value: str) -> bool:
        try:
            return ipaddress.ip_address(value).is_global
        except ValueError:
            return False
