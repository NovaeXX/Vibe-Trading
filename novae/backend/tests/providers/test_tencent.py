import json
from pathlib import Path

import httpx

from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.astock.tencent import TencentQuoteProvider

FIXTURE = Path(__file__).parent / "fixtures" / "tencent_quotes.json"


def fixture_body() -> bytes:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    lines = []
    for record in fixture["records"]:
        values = [""] * 53
        for index, value in record["values_by_index"].items():
            values[int(index)] = value
        lines.append(f'v_{record["symbol"]}="{"~".join(values)}";')
    return "\n".join(lines).encode("gbk")


def test_tencent_quote_is_normalized_without_raw_provider_fields() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "qt.gtimg.cn"
        return httpx.Response(200, content=fixture_body())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = TencentQuoteProvider(client=client)
        result = provider.fetch_quotes([normalize_symbol("600519")])

    quote = result.data["600519.SH"]
    assert result.source == "tencent"
    assert result.as_of.tzinfo is not None
    assert quote.name == "贵州茅台"
    assert quote.price == 1588.88
    assert quote.pct == 1.85
    assert quote.volume == 1_205_700
    assert quote.amount == 1_870_400_000
    assert quote.market_cap == 1_985_030_000_000
    assert quote.pe_ttm == 24.5
    assert quote.pb == 8.12
    assert quote.timestamp is not None
    assert quote.model_dump().get("f43") is None
