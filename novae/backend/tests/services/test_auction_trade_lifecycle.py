from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from novae_api.models.auction import (
    AuctionExecutionEvent,
    AuctionExecutionState,
    AuctionFormalState,
    AuctionScoreBreakdown,
    AuctionSignal,
    AuctionTradeState,
    FinalAuctionSnapshot,
)
from novae_api.models.common import RiskGate
from novae_api.models.market import Quote
from novae_api.providers.base import ProviderResult
from novae_api.services.auction_trade_lifecycle import (
    AuctionTradeLifecycle,
    AuctionTradeTechnicalEvidence,
)
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.auction_trades import AuctionTradeStore
from novae_api.storage.database import Database


SHANGHAI = ZoneInfo("Asia/Shanghai")
SIGNAL_TIME = datetime(2026, 8, 3, 9, 25, tzinfo=SHANGHAI)
ENTRY_TIME = datetime(2026, 8, 3, 9, 31, tzinfo=SHANGHAI)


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
            source_timestamp=SIGNAL_TIME,
            price=10.0,
            previous_close=9.8,
            limit_up=10.78,
            volume=1_000_000,
            amount=10_000_000,
            source="test",
        ),
        risk_gate=RiskGate.PASSED,
        created_at=SIGNAL_TIME,
    )


def _database(tmp_path) -> Database:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    signals = AuctionSignalStore(database)
    signals.insert_signal_once(_signal())
    signals.append_execution_event(
        AuctionExecutionEvent(
            id="allow-1",
            signal_id="signal-1",
            state=AuctionExecutionState.ALLOW,
            source_timestamp=ENTRY_TIME,
            reference_price=10.0,
            reason="开盘条件满足",
            created_at=ENTRY_TIME,
        )
    )
    return database


class StaticQuotes:
    def __init__(self, price: float, *, timestamp: datetime | None = None) -> None:
        self.price = price
        self.timestamp = timestamp

    def fetch_quotes(self, symbols):
        moment = (self.timestamp or StaticClock.current).astimezone(timezone.utc)
        return ProviderResult(
            source="test",
            as_of=moment,
            data={
                symbol.qualified: Quote(
                    code=symbol.code,
                    exchange=symbol.exchange.value,
                    name="浦发银行",
                    price=self.price,
                    open=10.1,
                    high=max(10.1, self.price),
                    low=min(10.0, self.price),
                    previous_close=10.0,
                    limit_up=11.0,
                    limit_down=9.0,
                    volume_ratio=1.1,
                    timestamp=moment,
                )
                for symbol in symbols
            },
        )


class StaticClock:
    current = ENTRY_TIME


def _technical(*, weak: bool = False) -> AuctionTradeTechnicalEvidence:
    return AuctionTradeTechnicalEvidence(
        atr_percent=4.0,
        provisional_rsi14=45.0 if weak else 55.0,
        previous_rsi14=55.0,
        provisional_ma5=10.1 if weak else 9.9,
        intraday_vwap=10.05 if weak else 9.9,
        warnings=(),
    )


def _lifecycle(
    database: Database,
    *,
    price: float = 10.0,
    quote_timestamp: datetime | None = None,
    technical_builder=lambda trade, quote, moment: _technical(),
) -> AuctionTradeLifecycle:
    return AuctionTradeLifecycle(
        signal_store=AuctionSignalStore(database),
        trade_store=AuctionTradeStore(database),
        quote_provider=StaticQuotes(price, timestamp=quote_timestamp),
        strategy_version="auction-board-v1.4.0",
        technical_builder=technical_builder,
    )


def test_first_allow_creates_one_trade_and_restart_does_not_duplicate(tmp_path) -> None:
    database = _database(tmp_path)
    StaticClock.current = ENTRY_TIME

    first = _lifecycle(database)
    assert first.refresh(ENTRY_TIME).created_entries == 1
    restarted = _lifecycle(database)
    assert restarted.refresh(ENTRY_TIME).created_entries == 0
    assert len(AuctionTradeStore(database).list_open("auction-board-v1.4.0")) == 1


def test_refresh_marks_open_trade_with_latest_price_and_unrealized_return(tmp_path) -> None:
    database = _database(tmp_path)
    StaticClock.current = ENTRY_TIME

    _lifecycle(database, price=10.5).refresh(ENTRY_TIME)

    [trade] = AuctionTradeStore(database).list_open("auction-board-v1.4.0")
    assert trade.mark_price == 10.5
    assert trade.mark_return_pct == 5.0
    assert trade.mark_timestamp == ENTRY_TIME


def test_refresh_rejects_stale_quote_from_overwriting_open_trade_mark(tmp_path) -> None:
    database = _database(tmp_path)
    fresh_time = ENTRY_TIME
    _lifecycle(database, price=10.5, quote_timestamp=fresh_time).refresh(fresh_time)

    later = datetime(2026, 8, 3, 10, 0, tzinfo=SHANGHAI)
    stale_time = datetime(2026, 8, 3, 9, 40, tzinfo=SHANGHAI)
    _lifecycle(database, price=9.5, quote_timestamp=stale_time).refresh(later)

    [trade] = AuctionTradeStore(database).list_open("auction-board-v1.4.0")
    assert trade.mark_price == 10.5
    assert trade.mark_return_pct == 5.0
    assert trade.mark_timestamp == fresh_time


def test_after_close_rejects_a_morning_quote_from_overwriting_the_mark(tmp_path) -> None:
    database = _database(tmp_path)
    close_time = datetime(2026, 8, 3, 14, 55, tzinfo=SHANGHAI)
    _lifecycle(database, price=10.5, quote_timestamp=close_time).refresh(
        datetime(2026, 8, 3, 15, 5, tzinfo=SHANGHAI)
    )

    morning_time = datetime(2026, 8, 3, 10, 0, tzinfo=SHANGHAI)
    result = _lifecycle(
        database, price=9.5, quote_timestamp=morning_time
    ).refresh(datetime(2026, 8, 3, 18, 0, tzinfo=SHANGHAI))

    [trade] = AuctionTradeStore(database).list_open("auction-board-v1.4.0")
    assert result.updated_trades == 0
    assert any("quote stale" in warning for warning in result.warnings)
    assert trade.mark_price == 10.5
    assert trade.mark_timestamp == close_time


def test_refresh_updates_mark_timestamp_when_price_is_unchanged(tmp_path) -> None:
    database = _database(tmp_path)
    first_time = ENTRY_TIME
    _lifecycle(database, price=10.5, quote_timestamp=first_time).refresh(first_time)

    second_time = datetime(2026, 8, 3, 9, 32, tzinfo=SHANGHAI)
    _lifecycle(database, price=10.5, quote_timestamp=second_time).refresh(second_time)

    [trade] = AuctionTradeStore(database).list_open("auction-board-v1.4.0")
    assert trade.mark_price == 10.5
    assert trade.mark_return_pct == 5.0
    assert trade.mark_timestamp == second_time


def test_one_refresh_creates_trades_for_every_allowed_signal(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    signals = AuctionSignalStore(database)
    first_signal = _signal()
    second_signal = first_signal.model_copy(
        update={
            "id": "signal-2",
            "code": "000001",
            "exchange": "SZ",
            "name": "平安银行",
        }
    )
    for signal, event_id, price in (
        (first_signal, "allow-1", 10.0),
        (second_signal, "allow-2", 12.5),
    ):
        signals.insert_signal_once(signal)
        signals.append_execution_event(
            AuctionExecutionEvent(
                id=event_id,
                signal_id=signal.id,
                state=AuctionExecutionState.ALLOW,
                source_timestamp=ENTRY_TIME,
                reference_price=price,
                reason="开盘条件满足",
                created_at=ENTRY_TIME,
            )
        )
    StaticClock.current = ENTRY_TIME

    result = _lifecycle(database).refresh(ENTRY_TIME)

    trades = AuctionTradeStore(database).list_open("auction-board-v1.4.0")
    assert result.created_entries == 2
    assert {(trade.code, trade.entry_price) for trade in trades} == {
        ("600000", 10.0),
        ("000001", 12.5),
    }


def test_pending_auction_order_does_not_create_a_trade_before_open_confirmation(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    signals = AuctionSignalStore(database)
    signals.insert_signal_once(_signal())
    signals.append_execution_event(
        AuctionExecutionEvent(
            id="pending-1",
            signal_id="signal-1",
            state=AuctionExecutionState.PENDING_ORDER,
            source_timestamp=SIGNAL_TIME,
            reference_price=10.0,
            reason="09:25 模拟挂单",
            created_at=SIGNAL_TIME,
        )
    )
    StaticClock.current = SIGNAL_TIME

    result = _lifecycle(database).refresh(SIGNAL_TIME)

    assert result.created_entries == 0
    assert AuctionTradeStore(database).list_open("auction-board-v1.4.0") == []


def test_signal_day_never_sells_and_t1_weakness_closes_after_two_cycles(tmp_path) -> None:
    database = _database(tmp_path)
    service = _lifecycle(
        database,
        price=9.95,
        technical_builder=lambda trade, quote, moment: _technical(weak=True),
    )
    StaticClock.current = ENTRY_TIME
    service.refresh(ENTRY_TIME)

    signal_day = datetime(2026, 8, 3, 14, 30, tzinfo=SHANGHAI)
    StaticClock.current = signal_day
    assert service.refresh(signal_day).closed_trades == 0
    t1_first = datetime(2026, 8, 4, 10, 0, tzinfo=SHANGHAI)
    StaticClock.current = t1_first
    assert service.refresh(t1_first).closed_trades == 0
    t1_second = datetime(2026, 8, 4, 10, 1, tzinfo=SHANGHAI)
    StaticClock.current = t1_second
    assert service.refresh(t1_second).closed_trades == 1
    assert AuctionTradeStore(database).list_trades()[0].state is AuctionTradeState.CLOSED


def test_strategy_upgrade_keeps_monitoring_an_older_open_trade(tmp_path) -> None:
    database = _database(tmp_path)
    StaticClock.current = ENTRY_TIME
    _lifecycle(database).refresh(ENTRY_TIME)
    upgraded = AuctionTradeLifecycle(
        signal_store=AuctionSignalStore(database),
        trade_store=AuctionTradeStore(database),
        quote_provider=StaticQuotes(9.95),
        strategy_version="auction-board-v1.5.0",
        technical_builder=lambda trade, quote, moment: _technical(weak=True),
    )

    first = datetime(2026, 8, 4, 10, 0, tzinfo=SHANGHAI)
    StaticClock.current = first
    assert upgraded.refresh(first).closed_trades == 0
    second = datetime(2026, 8, 4, 10, 1, tzinfo=SHANGHAI)
    StaticClock.current = second
    assert upgraded.refresh(second).closed_trades == 1
    assert AuctionTradeStore(database).list_open() == []


def test_missing_technical_data_keeps_hard_stop_available(tmp_path) -> None:
    database = _database(tmp_path)
    StaticClock.current = ENTRY_TIME
    service = _lifecycle(
        database,
        price=9.5,
        technical_builder=lambda trade, quote, moment: AuctionTradeTechnicalEvidence(
            atr_percent=None,
            provisional_rsi14=None,
            previous_rsi14=None,
            provisional_ma5=None,
            intraday_vwap=None,
            warnings=("minute_vwap_missing",),
        ),
    )
    service.refresh(ENTRY_TIME)

    t1 = datetime(2026, 8, 4, 10, 0, tzinfo=SHANGHAI)
    StaticClock.current = t1
    result = service.refresh(t1)

    assert result.closed_trades == 1
    assert "minute_vwap_missing" in result.warnings
