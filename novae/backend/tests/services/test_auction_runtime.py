from datetime import date, datetime, timezone

from novae_api.models.auction import (
    AuctionFormalState,
    AuctionScoreBreakdown,
    AuctionSignal,
    FinalAuctionSnapshot,
    TradePrint,
)
from novae_api.models.common import RiskGate
from novae_api.models.market import Quote
from novae_api.providers.base import ProviderResult

from novae_api.services.auction_runtime import (
    AdaptiveAuctionCadence,
    AuctionExecutionRefresher,
    AuctionMarketPhase,
    AuctionRuntime,
    phase_for,
)
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.database import Database


def test_market_phase_uses_high_frequency_around_auction_and_open() -> None:
    assert phase_for(datetime(2026, 8, 3, 1, 24, tzinfo=timezone.utc)) is AuctionMarketPhase.AUCTION_PREVIEW
    assert phase_for(datetime(2026, 8, 3, 1, 25, 30, tzinfo=timezone.utc)) is AuctionMarketPhase.AUCTION_FINAL
    assert phase_for(datetime(2026, 8, 3, 1, 32, tzinfo=timezone.utc)) is AuctionMarketPhase.OPEN_EXECUTION
    assert phase_for(datetime(2026, 8, 3, 2, 0, tzinfo=timezone.utc)) is AuctionMarketPhase.EARLY_INTRADAY


def test_three_failures_back_off_and_ten_seconds_is_the_ceiling() -> None:
    cadence = AdaptiveAuctionCadence()

    intervals = [cadence.record_failure() for _ in range(6)]

    assert intervals[:3] == [1.0, 1.0, 2.0]
    assert intervals[-2:] == [10.0, 10.0]
    assert cadence.degraded is True


def test_five_successes_recover_one_backoff_level() -> None:
    cadence = AdaptiveAuctionCadence()
    for _ in range(5):
        cadence.record_failure()

    assert cadence.backoff_seconds == 10.0
    for _ in range(5):
        cadence.record_success()

    assert cadence.backoff_seconds == 5.0


def test_runtime_keeps_last_snapshot_when_refresh_fails() -> None:
    calls = 0

    def refresh():
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"rows": ["first"]}
        raise RuntimeError("provider unavailable")

    runtime = AuctionRuntime(refresh=refresh)

    first = runtime.refresh_once()
    second = runtime.refresh_once()

    assert first.data == {"rows": ["first"]}
    assert second.data == first.data
    assert second.degraded is True
    assert second.last_error == "provider unavailable"


def test_runtime_start_and_stop_are_idempotent() -> None:
    runtime = AuctionRuntime(refresh=lambda: {"rows": []})

    runtime.start()
    runtime.start()
    runtime.stop()
    runtime.stop()

    assert runtime.running is False


def frozen_signal() -> AuctionSignal:
    return AuctionSignal(
        id="signal-1",
        trade_date=date(2026, 8, 3),
        code="600000",
        exchange="SH",
        name="浦发银行",
        strategy_version="auction-board-v1.0.0",
        score=76,
        formal_state=AuctionFormalState.TRIGGERED,
        breakdown=AuctionScoreBreakdown(
            market_sentiment=15,
            sector_strength=15,
            previous_board=20,
            final_auction=18,
            popularity_fund=8,
            total=76,
        ),
        final_auction=FinalAuctionSnapshot(
            trade_date=date(2026, 8, 3),
            source_timestamp=datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc),
            price=10.42,
            previous_close=10,
            limit_up=11,
            volume=8_000_000,
            amount=80_000_000,
            source="tencent",
        ),
        risk_gate=RiskGate.PASSED,
        created_at=datetime(2026, 8, 3, 1, 25, 1, tzinfo=timezone.utc),
    )


class StaticQuotes:
    def fetch_quotes(self, symbols):
        now = datetime(2026, 8, 3, 1, 30, 5, tzinfo=timezone.utc)
        return ProviderResult(
            source="test-quotes",
            as_of=now,
            data={
                symbol.qualified: Quote(
                    code=symbol.code,
                    exchange=symbol.exchange.value,
                    name="浦发银行",
                    price=10.48,
                    previous_close=10,
                    open=10.40,
                    high=10.48,
                    low=10.38,
                    limit_up=11,
                    timestamp=now,
                )
                for symbol in symbols
            },
        )


class StaticTransactions:
    calls = 0

    def fetch_transactions(self, symbol, trade_date):
        self.calls += 1
        now = datetime(2026, 8, 3, 1, 30, 5, tzinfo=timezone.utc)
        return ProviderResult(
            source="test-prints",
            as_of=now,
            data=[
                TradePrint(
                    symbol=symbol.qualified,
                    timestamp=now,
                    price=10.48,
                    volume=7_000,
                    direction="buy",
                ),
                TradePrint(
                    symbol=symbol.qualified,
                    timestamp=now,
                    price=10.47,
                    volume=3_000,
                    direction="sell",
                ),
            ],
        )


def test_execution_refresher_persists_only_state_changes(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionSignalStore(database)
    store.insert_signal_once(frozen_signal())
    transactions = StaticTransactions()
    refresher = AuctionExecutionRefresher(
        store=store,
        quote_provider=StaticQuotes(),
        transaction_provider=transactions,
        strategy_version="auction-board-v1.0.0",
        now=lambda: datetime(2026, 8, 3, 1, 30, 5, tzinfo=timezone.utc),
        id_factory=iter(("event-1", "event-2")).__next__,
    )

    first = refresher()
    second = refresher()

    assert first["rows"][0]["execution_state"] == "allow"
    assert second["rows"][0]["execution_state"] == "allow"
    assert len(store.list_execution_events("signal-1")) == 1
    assert transactions.calls == 2
