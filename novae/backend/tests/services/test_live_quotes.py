from datetime import date, datetime, timedelta, timezone

from novae_api.models.market import Quote
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderError, ProviderResult
from novae_api.services.live_quotes import LiveQuoteService

NOW = datetime(2026, 7, 13, 2, 0, tzinfo=timezone.utc)


class RecordingQuoteProvider:
    name = "tencent"

    def __init__(self) -> None:
        self.calls = []

    def fetch_quotes(self, symbols):
        self.calls.append([symbol.qualified for symbol in symbols])
        return ProviderResult(
            source=self.name,
            as_of=NOW,
            data={
                symbol.qualified: Quote(
                    code=symbol.code,
                    exchange=symbol.exchange.value,
                    name=f"样本{symbol.code}",
                    price=10,
                    pct=1,
                    timestamp=NOW,
                )
                for symbol in symbols
            },
        )


class FailingAfterPrimeProvider(RecordingQuoteProvider):
    def __init__(self) -> None:
        super().__init__()
        self.fail = False

    def fetch_quotes(self, symbols):
        if self.fail:
            raise ProviderError("upstream unavailable")
        return super().fetch_quotes(symbols)


def test_live_quotes_deduplicate_and_fetch_missing_symbols_in_one_batch() -> None:
    provider = RecordingQuoteProvider()
    service = LiveQuoteService(provider=provider, now=lambda: NOW, ttl_seconds=30)
    symbols = [
        normalize_symbol("600519"),
        normalize_symbol("000001"),
        normalize_symbol("600519"),
    ]

    first = service.get_quotes(symbols)
    second = service.get_quotes(symbols)

    assert provider.calls == [["600519.SH", "000001.SZ"]]
    assert [quote.code for quote in first.quotes] == ["600519", "000001"]
    assert first.meta.cache_state == "fresh"
    assert second.meta.cache_state == "cached"
    assert first.meta.trade_date == date(2026, 7, 13)


def test_live_quotes_refresh_after_ttl() -> None:
    current = NOW
    provider = RecordingQuoteProvider()
    service = LiveQuoteService(
        provider=provider,
        now=lambda: current,
        ttl_seconds=30,
    )
    symbols = [normalize_symbol("600519")]

    service.get_quotes(symbols)
    current += timedelta(seconds=31)
    service.get_quotes(symbols)

    assert len(provider.calls) == 2


def test_live_quotes_marks_symbols_served_from_stale_fallback() -> None:
    current = NOW
    provider = FailingAfterPrimeProvider()
    service = LiveQuoteService(
        provider=provider,
        now=lambda: current,
        ttl_seconds=30,
    )
    symbols = [normalize_symbol("600519")]
    service.get_quotes(symbols)

    current += timedelta(seconds=31)
    provider.fail = True
    result = service.get_quotes(symbols)

    assert [quote.code for quote in result.quotes] == ["600519"]
    assert result.meta.cache_state == "stale"
    assert result.stale_symbols == ["600519.SH"]
