from datetime import date, datetime, timezone

from novae_api.models.market import Quote
from novae_api.providers.astock.auction import AuctionQuoteProvider
from novae_api.providers.astock.mootdx import MootdxQuoteProvider
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderResult


class FakeQuoteProvider:
    name = "fake"

    def __init__(self, quote: Quote) -> None:
        self.quote = quote
        self.calls = 0

    def fetch_quotes(self, symbols):
        self.calls += 1
        return ProviderResult(
            source=self.name,
            as_of=self.quote.timestamp,
            data={symbols[0].qualified: self.quote},
        )


def quote_at(timestamp: datetime) -> Quote:
    return Quote(
        code="600000",
        exchange="SH",
        name="浦发银行",
        price=10.42,
        previous_close=10,
        limit_up=11,
        volume=1_200_000,
        amount=12_500_000,
        timestamp=timestamp,
    )


def test_final_auction_accepts_a_short_source_timestamp_lag() -> None:
    provider = AuctionQuoteProvider(
        quote_providers=[
            FakeQuoteProvider(quote_at(datetime(2026, 8, 3, 1, 24, 30, tzinfo=timezone.utc)))
        ]
    )

    result = provider.fetch_final(
        [normalize_symbol("600000.SH")],
        date(2026, 8, 3),
    )

    assert result.data["600000.SH"].source_timestamp == datetime(
        2026, 8, 3, 1, 24, 30, tzinfo=timezone.utc
    )


def test_final_auction_rejects_quote_before_the_lag_tolerance() -> None:
    provider = AuctionQuoteProvider(
        quote_providers=[
            FakeQuoteProvider(quote_at(datetime(2026, 8, 3, 1, 24, 29, tzinfo=timezone.utc)))
        ]
    )

    result = provider.fetch_final(
        [normalize_symbol("600000.SH")],
        date(2026, 8, 3),
    )

    assert result.data == {}
    assert "outside final auction window" in result.warnings[0]


def test_final_auction_keeps_real_source_timestamp_and_amount() -> None:
    timestamp = datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc)
    provider = AuctionQuoteProvider(
        quote_providers=[FakeQuoteProvider(quote_at(timestamp))]
    )

    result = provider.fetch_final(
        [normalize_symbol("600000.SH")],
        date(2026, 8, 3),
    )

    snapshot = result.data["600000.SH"]
    assert snapshot.source_timestamp == timestamp
    assert snapshot.amount == 12_500_000
    assert snapshot.source == "fake"


def test_final_auction_falls_back_when_primary_has_zero_flow() -> None:
    timestamp = datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc)
    primary = FakeQuoteProvider(
        quote_at(timestamp).model_copy(update={"volume": 0, "amount": 0})
    )
    backup = FakeQuoteProvider(quote_at(timestamp))
    backup.name = "backup"
    provider = AuctionQuoteProvider(quote_providers=[primary, backup])

    result = provider.fetch_final(
        [normalize_symbol("600000.SH")],
        date(2026, 8, 3),
    )

    snapshot = result.data["600000.SH"]
    assert primary.calls == 1
    assert backup.calls == 1
    assert snapshot.volume == 1_200_000
    assert snapshot.amount == 12_500_000
    assert snapshot.source == "backup"


def test_final_auction_marks_zero_flow_as_missing_instead_of_real_zero() -> None:
    timestamp = datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc)
    provider = AuctionQuoteProvider(
        quote_providers=[
            FakeQuoteProvider(
                quote_at(timestamp).model_copy(update={"volume": 0, "amount": 0})
            )
        ]
    )

    result = provider.fetch_final(
        [normalize_symbol("600000.SH")],
        date(2026, 8, 3),
    )

    snapshot = result.data["600000.SH"]
    assert snapshot.volume is None
    assert snapshot.amount is None
    assert any("missing auction flow" in warning for warning in result.warnings)


class FakeMootdxClient:
    def transaction(self, *, symbol: str, date: str):
        assert symbol == "600000"
        assert date == "20260803"
        return [
            {"time": "09:30:02", "price": 10.5, "vol": 300, "buyorsell": 0},
            {"time": "09:30:03", "price": 10.48, "vol": 100, "buyorsell": 1},
        ]


def test_mootdx_transactions_are_labeled_as_trade_prints() -> None:
    provider = MootdxQuoteProvider(client_factory=FakeMootdxClient)

    result = provider.fetch_transactions(
        normalize_symbol("600000.SH"),
        date(2026, 8, 3),
    )

    assert [row.direction for row in result.data] == ["buy", "sell"]
    assert result.data[0].timestamp.isoformat().endswith("+08:00")
    assert result.data[0].volume == 300
