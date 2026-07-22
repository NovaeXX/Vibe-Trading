from datetime import datetime, timezone

from novae_api.models.signals import SignalSnapshot
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderResult, SourceUnavailable
from novae_api.services.fund_flow_score import FundFlowScoreService


NOW = datetime(2026, 7, 20, 2, 0, tzinfo=timezone.utc)


def snapshot(code: str, amount: float, ratio: float) -> SignalSnapshot:
    symbol = normalize_symbol(code)
    return SignalSnapshot(
        code=code,
        exchange=symbol.exchange.value,
        name=code,
        main_net_inflow=amount,
        main_net_ratio=ratio,
    )


class StaticProvider:
    def __init__(self, rows=None, error: Exception | None = None) -> None:
        self.rows = rows or {}
        self.error = error
        self.calls = 0

    def fetch(self, symbols=None, *, force_refresh=False):
        self.calls += 1
        if self.error:
            raise self.error
        return ProviderResult(source="static", as_of=NOW, data=self.rows)


def test_fund_flow_score_uses_full_market_percentiles_and_cache() -> None:
    provider = StaticProvider(
        {
            "600000.SH": snapshot("600000", 100, 1),
            "000001.SZ": snapshot("000001", 200, 2),
            "600519.SH": snapshot("600519", 300, 3),
        }
    )
    service = FundFlowScoreService([provider], ttl_seconds=60)

    first = service.fetch([normalize_symbol("600519")])
    second = service.fetch([normalize_symbol("600000")])

    assert first.data == {"600519.SH": 100.0}
    assert second.data == {"600000.SH": 0.0}
    assert provider.calls == 1


def test_fund_flow_score_falls_back_to_next_full_market_provider() -> None:
    failed = StaticProvider(error=SourceUnavailable("primary failed"))
    fallback = StaticProvider(
        {
            "600000.SH": snapshot("600000", 100, 1),
            "000001.SZ": snapshot("000001", 200, 2),
        }
    )
    service = FundFlowScoreService([failed, fallback])

    result = service.fetch([normalize_symbol("000001")])

    assert result.data["000001.SZ"] == 100.0
    assert any("primary failed" in warning for warning in result.warnings)