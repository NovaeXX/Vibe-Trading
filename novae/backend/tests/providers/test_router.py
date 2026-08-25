from datetime import datetime, timezone

from novae_api.models.market import Quote
from novae_api.providers.astock.router import AStockRouter
from novae_api.providers.base import ProviderResult, SourceUnavailable


def make_quote() -> Quote:
    return Quote(
        code="600519",
        exchange="SH",
        name="贵州茅台",
        price=1588.88,
        pct=1.85,
    )


class StubQuoteProvider:
    def __init__(self, name, *, data=None, error=None) -> None:
        self.name = name
        self.data = data or {}
        self.error = error
        self.calls = []

    def fetch_quotes(self, symbols):
        self.calls.append([symbol.qualified for symbol in symbols])
        if self.error:
            raise self.error
        requested = {symbol.qualified for symbol in symbols}
        return ProviderResult(
            source=self.name,
            as_of=datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc),
            data={key: value for key, value in self.data.items() if key in requested},
        )


def test_tencent_success_does_not_call_mootdx_or_eastmoney() -> None:
    tencent = StubQuoteProvider("tencent", data={"600519.SH": make_quote()})
    mootdx = StubQuoteProvider("mootdx", data={"600519.SH": make_quote()})
    eastmoney = StubQuoteProvider("eastmoney", data={"600519.SH": make_quote()})
    router = AStockRouter(primary_quote_providers=[tencent, mootdx], eastmoney=eastmoney)

    result = router.fetch_quotes(["600519"])

    assert result.source == "tencent"
    assert list(result.data) == ["600519.SH"]
    assert len(tencent.calls) == 1
    assert mootdx.calls == []
    assert eastmoney.calls == []


def test_mootdx_success_after_tencent_failure_does_not_call_eastmoney() -> None:
    tencent = StubQuoteProvider("tencent", error=SourceUnavailable("tencent down"))
    mootdx = StubQuoteProvider("mootdx", data={"600519.SH": make_quote()})
    eastmoney = StubQuoteProvider("eastmoney", data={"600519.SH": make_quote()})
    router = AStockRouter(primary_quote_providers=[tencent, mootdx], eastmoney=eastmoney)

    result = router.fetch_quotes(["600519"])

    assert result.source == "mootdx"
    assert len(mootdx.calls) == 1
    assert eastmoney.calls == []
    assert any("tencent" in warning for warning in result.warnings)


def test_eastmoney_is_used_only_after_primary_sources_fail() -> None:
    tencent = StubQuoteProvider("tencent", error=SourceUnavailable("tencent down"))
    mootdx = StubQuoteProvider("mootdx", error=SourceUnavailable("mootdx down"))
    eastmoney = StubQuoteProvider("eastmoney", data={"600519.SH": make_quote()})
    router = AStockRouter(primary_quote_providers=[tencent, mootdx], eastmoney=eastmoney)

    result = router.fetch_quotes(["600519"])

    assert result.source == "eastmoney"
    assert len(eastmoney.calls) == 1
    assert len(result.warnings) == 2


def test_plugin_provider_is_not_overwritten_by_existing_sources() -> None:
    plugin_quote = make_quote().model_copy(update={"price": 1600.0})
    plugin = StubQuoteProvider(
        "tonghuasun_plugin", data={"600519.SH": plugin_quote}
    )
    tencent = StubQuoteProvider("tencent", data={"600519.SH": make_quote()})
    router = AStockRouter(
        primary_quote_providers=[plugin, tencent],
        eastmoney=None,
    )

    result = router.fetch_quotes(["600519.SH"])

    assert result.data["600519.SH"].price == 1600.0
    assert tencent.calls == []
