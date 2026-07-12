from datetime import date, datetime, timezone

from novae_api.models.market import Quote
from novae_api.models.universe import LiquidityBasis, LiquidityMetric, StockMaster
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderResult
from novae_api.services.eligibility import EligibilityPolicy, ExclusionReason
from novae_api.services.quote_cache import QuoteSnapshotCache
from novae_api.services.universe import UniverseService


NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)


class StaticMasterProvider:
    def fetch_stock_universe(self) -> ProviderResult[list[StockMaster]]:
        return ProviderResult(
            source="cninfo",
            as_of=NOW,
            data=[
                StockMaster(
                    code="600519",
                    exchange="SH",
                    name="贵州茅台",
                    board="main",
                    kind="equity",
                    list_date=date(2001, 8, 27),
                ),
                StockMaster(
                    code="000001",
                    exchange="SZ",
                    name="平安银行",
                    board="main",
                    kind="equity",
                    list_date=None,
                ),
                StockMaster(
                    code="832000",
                    exchange="BJ",
                    name="北交样本",
                    board="beijing",
                    kind="equity",
                    list_date=date(2020, 1, 1),
                ),
            ],
        )


class StaticQuoteCache:
    def get(self, symbols, *, force_refresh: bool = False):
        assert {symbol.qualified for symbol in symbols} == {"600519.SH", "000001.SZ"}
        return ProviderResult(
            source="tencent",
            as_of=NOW,
            data={
                "600519.SH": Quote(
                    code="600519",
                    exchange="SH",
                    name="贵州茅台",
                    price=1500,
                    amount=2_000_000_000,
                    timestamp=NOW,
                )
            },
            warnings=("tencent missing quotes: 000001.SZ",),
        )


def test_universe_keeps_missing_quote_unknown_and_counts_exclusions() -> None:
    service = UniverseService(
        master_provider=StaticMasterProvider(),
        quote_cache=StaticQuoteCache(),
        policy=EligibilityPolicy(),
        liquidity_provider=lambda masters, quotes: {
            "600519.SH": LiquidityMetric(
                amount=300_000_000,
                basis=LiquidityBasis.AVERAGE_20D,
            ),
            "000001.SZ": LiquidityMetric(
                amount=250_000_000,
                basis=LiquidityBasis.AVERAGE_20D,
            ),
        },
        now=lambda: NOW,
    )

    snapshot = service.get_snapshot()

    assert snapshot.total_count == 3
    assert snapshot.eligible_count == 1
    assert snapshot.members[0].quote.price == 1500
    missing = next(member for member in snapshot.members if member.security.code == "000001")
    assert missing.quote is None
    assert ExclusionReason.MISSING_QUOTE.value in missing.exclusion_reasons
    assert missing.liquidity.basis is LiquidityBasis.AVERAGE_20D
    assert snapshot.exclusion_counts[ExclusionReason.MISSING_QUOTE.value] == 1
    unsupported = next(member for member in snapshot.members if member.security.code == "832000")
    assert unsupported.quote is None
    assert unsupported.exclusion_reasons == [ExclusionReason.UNSUPPORTED_BOARD.value]
    assert any("上市日期" in warning for warning in snapshot.warnings)
    assert snapshot.source == "cninfo+tencent"


def test_default_liquidity_uses_current_session_label_instead_of_fake_average() -> None:
    service = UniverseService(
        master_provider=StaticMasterProvider(),
        quote_cache=StaticQuoteCache(),
        policy=EligibilityPolicy(),
        now=lambda: NOW,
    )

    snapshot = service.get_snapshot()
    member = next(item for item in snapshot.members if item.security.code == "600519")

    assert member.liquidity.amount == 2_000_000_000
    assert member.liquidity.basis is LiquidityBasis.CURRENT_SESSION
    assert "average_amount_20d" not in member.model_dump()


class RecordingQuoteProvider:
    name = "tencent"

    def __init__(self) -> None:
        self.batch_sizes: list[int] = []

    def fetch_quotes(self, symbols):
        self.batch_sizes.append(len(symbols))
        quotes = {
            symbol.qualified: Quote(
                code=symbol.code,
                exchange=symbol.exchange.value,
                name=f"股票{symbol.code}",
                price=10,
                timestamp=NOW,
            )
            for symbol in symbols
        }
        return ProviderResult(source=self.name, as_of=NOW, data=quotes)


def test_quote_cache_batches_large_requests_without_losing_rows() -> None:
    provider = RecordingQuoteProvider()
    cache = QuoteSnapshotCache(
        provider=provider,
        batch_size=200,
        ttl_seconds=30,
        now=lambda: NOW,
    )
    symbols = [normalize_symbol(f"{600000 + index:06d}") for index in range(501)]

    result = cache.get(symbols)
    cached = cache.get(symbols)

    assert provider.batch_sizes == [200, 200, 101]
    assert len(result.data) == 501
    assert len(cached.data) == 501
