from datetime import date, datetime, timezone

import pytest

from novae_api.models.auction import (
    AuctionExecutionEvent,
    AuctionExecutionState,
    AuctionFormalState,
    AuctionScoreBreakdown,
    AuctionSignal,
    FinalAuctionSnapshot,
)
from novae_api.models.common import RiskGate
from novae_api.models.market import KlineBar
from novae_api.providers.base import ProviderResult
from novae_api.services.auction_outcome import AuctionOutcomeService
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.database import Database


def signal() -> AuctionSignal:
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


def bar(day: int, *, open_price: float, close: float, high: float, low: float) -> KlineBar:
    return KlineBar(
        timestamp=datetime(2026, 8, day, 7, tzinfo=timezone.utc),
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume=1_000_000,
    )


class StaticHistory:
    def fetch_daily(self, symbol, *, limit, force_refresh=False):
        bars = [
            bar(3, open_price=10.40, close=10.80, high=10.90, low=10.20),
            bar(4, open_price=10.90, close=11.00, high=11.20, low=10.30),
            bar(5, open_price=11.10, close=11.30, high=11.50, low=10.90),
            bar(6, open_price=11.20, close=11.50, high=11.70, low=11.00),
            bar(7, open_price=11.60, close=11.80, high=12.00, low=11.40),
            bar(10, open_price=11.90, close=12.00, high=12.20, low=11.70),
        ]
        return ProviderResult(source="test-history", as_of=bars[-1].timestamp, data=bars)


def build_store(tmp_path) -> AuctionSignalStore:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionSignalStore(database)
    store.insert_signal_once(signal())
    return store


def test_outcome_does_not_use_bars_after_as_of_date(tmp_path) -> None:
    store = build_store(tmp_path)
    service = AuctionOutcomeService(store=store, history=StaticHistory())

    assert service.backfill(date(2026, 8, 3)) == 0
    assert store.get_outcome("signal-1") is None


def test_outcome_uses_first_allow_price_and_keeps_open_baseline(tmp_path) -> None:
    store = build_store(tmp_path)
    store.append_execution_event(
        AuctionExecutionEvent(
            id="event-1",
            signal_id="signal-1",
            state=AuctionExecutionState.ALLOW,
            source_timestamp=datetime(2026, 8, 3, 1, 31, tzinfo=timezone.utc),
            reference_price=10.50,
            reason="可执行",
            created_at=datetime(2026, 8, 3, 1, 31, tzinfo=timezone.utc),
        )
    )
    service = AuctionOutcomeService(store=store, history=StaticHistory())

    assert service.backfill(date(2026, 8, 10)) == 1
    outcome = store.get_outcome("signal-1")

    assert outcome is not None
    assert outcome.executable is True
    assert outcome.entry_price == 10.50
    assert outcome.exit_price == 11.00
    assert outcome.exit_timestamp == datetime(2026, 8, 4, 7, tzinfo=timezone.utc)
    assert outcome.exit_reason == "T+1 收盘评估"
    assert outcome.return_1d == pytest.approx((11 / 10.5 - 1) * 100)
    assert outcome.baseline_open_price == 10.40
    assert outcome.baseline_return_1d == pytest.approx((11 / 10.4 - 1) * 100)
    assert outcome.return_5d == pytest.approx((12 / 10.5 - 1) * 100)


def test_non_executable_signal_keeps_baseline_for_missed_opportunity(tmp_path) -> None:
    store = build_store(tmp_path)
    store.append_execution_event(
        AuctionExecutionEvent(
            id="event-wait",
            signal_id="signal-1",
            state=AuctionExecutionState.WAIT,
            source_timestamp=datetime(2026, 8, 3, 1, 32, tzinfo=timezone.utc),
            reference_price=10.45,
            reason="价格或成交方向尚未确认",
            created_at=datetime(2026, 8, 3, 1, 32, tzinfo=timezone.utc),
        )
    )
    service = AuctionOutcomeService(store=store, history=StaticHistory())

    service.backfill(date(2026, 8, 10))
    outcome = store.get_outcome("signal-1")

    assert outcome is not None
    assert outcome.executable is False
    assert outcome.exclusion_reason == "价格或成交方向尚未确认"
    assert outcome.baseline_return_1d is not None


def test_missing_execution_trace_is_not_mislabeled_as_strategy_wait(tmp_path) -> None:
    store = build_store(tmp_path)
    service = AuctionOutcomeService(store=store, history=StaticHistory())

    service.backfill(date(2026, 8, 10))

    assert store.get_outcome("signal-1").exclusion_reason == "缺少开盘执行轨迹"
