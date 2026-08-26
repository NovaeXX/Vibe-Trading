from datetime import date, datetime, timedelta, timezone

from novae_api.models.market import KlineBar, Quote
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderResult
from novae_api.services.decision_snapshot import DecisionSnapshotService


NOW = datetime(2026, 7, 20, 2, 0, tzinfo=timezone.utc)


def bars(count: int = 260) -> list[KlineBar]:
    start = NOW - timedelta(days=count)
    return [
        KlineBar(
            timestamp=start + timedelta(days=index),
            open=10 + index * 0.02,
            high=10.2 + index * 0.02,
            low=9.8 + index * 0.02,
            close=10.1 + index * 0.02,
            volume=1_000_000 + index * 1_000,
        )
        for index in range(count)
    ]


class StaticQuotes:
    def __init__(self) -> None:
        self.calls = 0

    def fetch_quotes(self, symbols):
        self.calls += 1
        symbol = symbols[0]
        quote = Quote(
            code=symbol.code,
            exchange=symbol.exchange.value,
            name="浦发银行",
            price=15.3,
            pct=1.2,
            amount=900_000_000,
            turnover=2.1,
            volume_ratio=1.3,
            timestamp=NOW,
        )
        return ProviderResult(
            source="tencent",
            as_of=NOW,
            data={symbol.qualified: quote},
        )


class StaticHistory:
    def __init__(self) -> None:
        self.calls = 0

    def fetch_daily(self, symbol, *, limit=260, force_refresh=False):
        self.calls += 1
        rows = bars(limit)
        return ProviderResult(source="mootdx", as_of=rows[-1].timestamp, data=rows)


class StaticCalendar:
    class Moment:
        phase = "after_close"
        trade_date = date(2026, 7, 20)
        previous_trade_date = date(2026, 7, 17)

    def inspect(self, now):
        return self.Moment()


class StaticSector:
    def __init__(self) -> None:
        self.calls = 0

    def fetch_primary_sector(self, symbol):
        self.calls += 1
        return "银行"


class StaticFundFlow:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def fetch(self, symbols):
        if self.fail:
            raise RuntimeError("fund flow unavailable")
        return ProviderResult(
            source="full-market-flow",
            as_of=NOW,
            data={symbols[0].qualified: 82.5},
        )


def test_decision_snapshot_calculates_cached_technical_strategy_for_any_stock() -> None:
    quotes = StaticQuotes()
    history = StaticHistory()
    sector = StaticSector()
    service = DecisionSnapshotService(
        quotes=quotes,
        history=history,
        sector_provider=sector,
        fund_flow=StaticFundFlow(),
        calendar=StaticCalendar(),
        now=lambda: NOW,
    )

    first = service.snapshot("600000")
    cached = service.snapshot(normalize_symbol("600000").qualified)

    assert first.code == "600000"
    assert first.exchange == "SH"
    assert first.name == "浦发银行"
    assert first.sector == "银行"
    assert first.technical is not None
    assert first.technical.rsi14 is not None
    assert first.score is not None
    assert first.dimension_scores["fund_flow"] == 82.5
    assert first.historical.minimum_required == 30
    assert first.confidence >= 60
    assert first.entry_plan is not None
    assert first.quote.price == 15.3
    assert cached == first
    assert quotes.calls == 1
    assert history.calls == 1
    assert sector.calls == 1


def test_decision_snapshot_keeps_working_when_fund_flow_is_unavailable() -> None:
    service = DecisionSnapshotService(
        quotes=StaticQuotes(),
        history=StaticHistory(),
        fund_flow=StaticFundFlow(fail=True),
        calendar=StaticCalendar(),
        now=lambda: NOW,
    )

    result = service.snapshot("600000")

    assert result.score is not None
    assert result.dimension_scores["fund_flow"] is None
    assert result.dimension_statuses["fund_flow"] == "资金流评分暂不可用"
    assert result.dimension_statuses["historical_performance"] == "样本不足"
    assert "资金流评分暂不可用" in result.warnings

def test_batch_keeps_successful_stocks_when_one_symbol_is_invalid() -> None:
    service = DecisionSnapshotService(
        quotes=StaticQuotes(),
        history=StaticHistory(),
        calendar=StaticCalendar(),
        now=lambda: NOW,
    )

    result = service.batch(["600000", "bad-code"])

    assert [item.code for item in result.snapshots] == ["600000"]
    assert "bad-code" in result.errors
