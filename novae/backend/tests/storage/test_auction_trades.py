from datetime import date, datetime, timezone

from novae_api.models.auction import (
    AuctionExecutionEvent,
    AuctionExecutionState,
    AuctionFormalState,
    AuctionScoreBreakdown,
    AuctionSignal,
    AuctionTradeEventKind,
    AuctionTradeState,
    FinalAuctionSnapshot,
)
from novae_api.models.common import RiskGate
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.auction_trades import AuctionTradeStore
from novae_api.storage.database import Database


ENTRY_TIME = datetime(2026, 8, 3, 1, 30, 2, tzinfo=timezone.utc)
EXIT_TIME = datetime(2026, 8, 4, 6, 55, tzinfo=timezone.utc)


def _signal() -> AuctionSignal:
    return AuctionSignal(
        id="signal-1",
        trade_date=date(2026, 8, 3),
        code="600000",
        exchange="SH",
        name="浦发银行",
        strategy_version="auction-board-v1.4.0",
        score=74,
        formal_state=AuctionFormalState.TRIGGERED,
        breakdown=AuctionScoreBreakdown(
            market_sentiment=15,
            sector_strength=14,
            previous_board=18,
            final_auction=19,
            popularity_fund=8,
            total=74,
        ),
        final_auction=FinalAuctionSnapshot(
            trade_date=date(2026, 8, 3),
            source_timestamp=datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc),
            price=10.42,
            previous_close=10.0,
            limit_up=11.0,
            volume=1_200_000,
            amount=12_500_000,
            source="tencent",
        ),
        risk_gate=RiskGate.PASSED,
        created_at=datetime(2026, 8, 3, 1, 25, 1, tzinfo=timezone.utc),
    )


def _allow(*, event_id: str, price: float) -> AuctionExecutionEvent:
    return AuctionExecutionEvent(
        id=event_id,
        signal_id="signal-1",
        state=AuctionExecutionState.ALLOW,
        source_timestamp=ENTRY_TIME,
        reference_price=price,
        reason="开盘条件满足",
        created_at=ENTRY_TIME,
    )


def _store(tmp_path) -> AuctionTradeStore:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    AuctionSignalStore(database).insert_signal_once(_signal())
    return AuctionTradeStore(database)


def test_create_from_allow_is_idempotent_and_entry_is_immutable(tmp_path) -> None:
    store = _store(tmp_path)

    first = store.create_from_allow(_signal(), _allow(event_id="allow-1", price=10.20))
    repeated = store.create_from_allow(_signal(), _allow(event_id="allow-2", price=10.80))

    assert repeated.id == first.id
    assert repeated.entry_price == 10.20
    assert repeated.entry_timestamp == ENTRY_TIME
    assert [event.kind for event in store.list_events(first.id)] == [
        AuctionTradeEventKind.ENTRY
    ]


def test_close_trade_records_one_exit_event(tmp_path) -> None:
    store = _store(tmp_path)
    opened = store.create_from_allow(_signal(), _allow(event_id="allow-1", price=10.20))

    closed = store.close_trade(
        opened.id,
        timestamp=EXIT_TIME,
        price=10.71,
        reason="time_exit",
        evidence={"phase": "t1_close"},
        holding_trade_days=1,
    )
    repeated = store.close_trade(
        opened.id,
        timestamp=EXIT_TIME,
        price=10.99,
        reason="time_exit",
        evidence={"phase": "t1_close"},
        holding_trade_days=1,
    )

    assert closed.state is AuctionTradeState.CLOSED
    assert closed.return_pct == 5.0
    assert repeated.exit_price == 10.71
    assert [event.kind for event in store.list_events(opened.id)].count(
        AuctionTradeEventKind.EXIT
    ) == 1
