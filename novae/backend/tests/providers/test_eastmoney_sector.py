from unittest.mock import Mock

from novae_api.providers.astock import eastmoney
from novae_api.providers.astock.eastmoney import (
    EASTMONEY_SECTOR_URL,
    EastmoneySectorProvider,
)
from novae_api.providers.astock.symbols import normalize_symbol


class StaticClient:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = []

    def get_json(self, url: str, *, params: dict | None = None) -> dict:
        self.calls.append((url, params))
        return self.payload


def test_sector_provider_returns_the_primary_industry_membership() -> None:
    client = StaticClient({
        "data": {
            "diff": {
                "0": {"f12": "BK0458", "f14": "元件"},
                "1": {"f12": "BK1036", "f14": "印制电路板"},
                "2": {"f12": "BK0447", "f14": "电子"},
            }
        }
    })
    provider = EastmoneySectorProvider(client=client)

    result = provider.fetch_primary_sector(normalize_symbol("002463"))

    assert result == "元件"
    assert client.calls[0][0] == EASTMONEY_SECTOR_URL
    assert client.calls[0][1]["secid"] == "0.002463"
    assert client.calls[0][1]["spt"] == "3"


def test_sector_provider_returns_none_when_membership_is_missing() -> None:
    provider = EastmoneySectorProvider(client=StaticClient({"data": {"diff": {}}}))

    assert provider.fetch_primary_sector(normalize_symbol("002463")) is None


def test_sector_provider_bypasses_environment_proxy(monkeypatch) -> None:
    http_client = Mock()
    client_factory = Mock(return_value=http_client)
    monkeypatch.setattr(eastmoney.httpx, "Client", client_factory)

    provider = EastmoneySectorProvider()

    assert client_factory.call_args.kwargs["trust_env"] is False
    provider.close()
    http_client.close.assert_called_once_with()
