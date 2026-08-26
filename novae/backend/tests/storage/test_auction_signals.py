from datetime import date, datetime, timezone

from novae_api.models.auction import (
    AuctionExecutionEvent,
    AuctionExecutionState,
    AuctionFormalState,
    AuctionOutcome,
    AuctionScoreBreakdown,
    AuctionSignal,
    FinalAuctionSnapshot,
)
from novae_api.models.common import RiskGate
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.database import Database


def signal(*, score: float = 74) -> AuctionSignal:
    breakdown = AuctionScoreBreakdown(
        market_sentiment=15,
        sector_strength=14,
        previous_board=18,
        final_auction=19,
        popularity_fund=score - 66,
        total=score,
        inputs={"auction_change_pct": 4.2},
        missing_reasons={},
    )
    return AuctionSignal(
        id=f"signal-{score}",
        trade_date=date(2026, 8, 3),
        code="600000",
        exchange="SH",
        name="浦发银行",
        strategy_version="auction-board-v1.0.0",
        score=score,
        formal_state=AuctionFormalState.TRIGGERED,
        breakdown=breakdown,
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
        risk_flags=[],
        created_at=datetime(2026, 8, 3, 1, 25, 1, tzinfo=timezone.utc),
    )


def store(tmp_path) -> AuctionSignalStore:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return AuctionSignalStore(database)


def test_insert_signal_once_keeps_first_frozen_snapshot(tmp_path) -> None:
    signals = store(tmp_path)

    first = signals.insert_signal_once(signal(score=74))
    second = signals.insert_signal_once(signal(score=75))

    assert second.id == first.id
    assert second.score == 74
    assert second.breakdown.popularity_fund == 8
    assert signals.list_signals(
        trade_date=date(2026, 8, 3),
        strategy_version="auction-board-v1.0.0",
    ) == [first]


def test_execution_events_and_outcome_round_trip(tmp_path) -> None:
    signals = store(tmp_path)
    frozen = signals.insert_signal_once(signal())
    event = AuctionExecutionEvent(
        id="event-1",
        signal_id=frozen.id,
        state=AuctionExecutionState.ALLOW,
        source_timestamp=datetime(2026, 8, 3, 1, 30, 2, tzinfo=timezone.utc),
        reference_price=10.5,
        reason="开盘成交条件满足",
        payload={"buy_pressure": 0.63},
        created_at=datetime(2026, 8, 3, 1, 30, 2, tzinfo=timezone.utc),
    )
    outcome = AuctionOutcome(
        signal_id=frozen.id,
        executable=True,
        exclusion_reason=None,
        entry_timestamp=event.source_timestamp,
        entry_price=10.5,
        return_1d=3.2,
        return_3d=None,
        return_5d=None,
        max_favorable_1d=5.1,
        max_adverse_1d=-1.2,
        next_day_limit_up=False,
        completed_at=datetime(2026, 8, 4, 7, 1, tzinfo=timezone.utc),
    )

    stored_event = signals.append_execution_event(event)
    stored_outcome = signals.record_outcome(outcome)

    assert signals.list_execution_events(frozen.id) == [stored_event]
    assert signals.get_outcome(frozen.id) == stored_outcome


def test_execution_events_keep_persistence_order_when_quote_time_moves_back(tmp_path) -> None:
    signals = store(tmp_path)
    frozen = signals.insert_signal_once(signal())
    first = AuctionExecutionEvent(
        id="event-wait",
        signal_id=frozen.id,
        state=AuctionExecutionState.WAIT,
        source_timestamp=datetime(2026, 8, 3, 1, 30, 4, tzinfo=timezone.utc),
        reference_price=10.4,
        reason="等待确认",
        created_at=datetime(2026, 8, 3, 1, 30, 5, tzinfo=timezone.utc),
    )
    second = AuctionExecutionEvent(
        id="event-allow",
        signal_id=frozen.id,
        state=AuctionExecutionState.ALLOW,
        source_timestamp=datetime(2026, 8, 3, 1, 30, 3, tzinfo=timezone.utc),
        reference_price=10.5,
        reason="盘中确认",
        created_at=datetime(2026, 8, 3, 1, 30, 6, tzinfo=timezone.utc),
    )

    signals.append_execution_event(first)
    signals.append_execution_event(second)

    assert signals.list_execution_events(frozen.id) == [first, second]
