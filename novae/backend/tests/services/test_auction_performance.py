from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from novae_api.models.auction import (
    AuctionFormalState,
    AuctionOutcome,
    AuctionScoreBreakdown,
    AuctionSignal,
    FinalAuctionSnapshot,
    AuctionSimulatedTrade,
    AuctionTradeState,
)
from novae_api.models.common import RiskGate
from novae_api.services.auction_performance import AuctionPerformanceService


SHANGHAI = ZoneInfo("Asia/Shanghai")
PERFORMANCE_TIME = datetime(2026, 8, 3, 15, 30, tzinfo=SHANGHAI)
FRESH_MARK_TIME = datetime(2026, 8, 3, 14, 55, tzinfo=SHANGHAI)


def make_signal(index: int, *, version: str = "auction-board-v1.0.0") -> AuctionSignal:
    trade_date = date(2026, 6, 1) + timedelta(days=index // 3)
    code = f"{600000 + index:06d}"
    return AuctionSignal(
        id=f"signal-{version}-{index}",
        trade_date=trade_date,
        code=code,
        exchange="SH",
        name=f"样本{index}",
        strategy_version=version,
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
            trade_date=trade_date,
            source_timestamp=datetime.combine(
                trade_date,
                datetime.min.time(),
                tzinfo=timezone.utc,
            ),
            price=10,
            previous_close=9.5,
            limit_up=10.45,
            volume=1,
            amount=1,
            source="test",
        ),
        risk_gate=RiskGate.PASSED,
        created_at=datetime.combine(trade_date, datetime.min.time(), tzinfo=timezone.utc),
    )


def make_outcome(signal_id: str, index: int) -> AuctionOutcome:
    positive = index % 2 == 0
    value = 2.0 if positive else -1.0
    return AuctionOutcome(
        signal_id=signal_id,
        executable=True,
        entry_timestamp=datetime(2026, 6, 1, 1, 31, tzinfo=timezone.utc),
        entry_price=10,
        baseline_open_price=9.9,
        return_1d=value,
        return_3d=value + 0.5,
        return_5d=value + 1,
        baseline_return_1d=value - 0.2,
        baseline_return_3d=value + 0.3,
        baseline_return_5d=value + 0.8,
        max_favorable_1d=3,
        max_adverse_1d=-2,
        next_day_limit_up=positive,
        completed_at=datetime(2026, 7, 1, tzinfo=timezone.utc),
    )


class StaticStore:
    def __init__(self, count: int) -> None:
        self.signals = [make_signal(index) for index in range(count)]
        self.signals.append(make_signal(99, version="auction-board-v2.0.0"))
        self.outcomes = {
            item.id: make_outcome(item.id, index)
            for index, item in enumerate(self.signals)
        }

    def list_signals(self, *, trade_date=None, strategy_version=None):
        return [
            item
            for item in self.signals
            if strategy_version is None or item.strategy_version == strategy_version
        ]

    def get_outcome(self, signal_id):
        return self.outcomes.get(signal_id)

    def list_execution_events(self, signal_id):
        return []


class StaticTradeStore:
    def __init__(self, count: int) -> None:
        self.trades = []
        for index in range(count):
            signal = make_signal(index)
            entry = datetime.combine(
                signal.trade_date,
                datetime.min.time(),
                tzinfo=timezone.utc,
            )
            return_pct = 2.0 if index % 2 == 0 else -1.0
            self.trades.append(
                AuctionSimulatedTrade(
                    id=f"trade-{index}",
                    signal_id=signal.id,
                    strategy_version=signal.strategy_version,
                    code=signal.code,
                    exchange=signal.exchange,
                    name=signal.name,
                    state=AuctionTradeState.CLOSED,
                    entry_timestamp=entry,
                    entry_price=10,
                    highest_price=10.5,
                    exit_timestamp=entry + timedelta(days=1),
                    exit_price=10 * (1 + return_pct / 100),
                    exit_reason="time_exit",
                    return_pct=return_pct,
                    holding_trade_days=1,
                    created_at=entry,
                    updated_at=entry + timedelta(days=1),
                )
            )

    def list_trades(self, strategy_version=None, *, limit=None):
        rows = [
            trade
            for trade in self.trades
            if strategy_version is None or trade.strategy_version == strategy_version
        ]
        return rows[:limit] if limit is not None else rows

    def list_open(self, strategy_version=None):
        return []


class CrossVersionOpenTradeStore(StaticTradeStore):
    def list_open(self, strategy_version=None):
        trade = self.trades[0]
        rows = [
            trade.model_copy(
                update={
                    "strategy_version": "auction-board-v0.9.0",
                    "state": AuctionTradeState.OPEN,
                    "exit_timestamp": None,
                    "exit_price": None,
                    "exit_reason": None,
                    "return_pct": None,
                    "mark_price": 10.5,
                    "mark_return_pct": 5.0,
                    "mark_timestamp": FRESH_MARK_TIME,
                }
            ),
            trade.model_copy(
                update={
                    "id": "trade-current",
                    "signal_id": "signal-current",
                    "strategy_version": "auction-board-v1.0.0",
                    "state": AuctionTradeState.OPEN,
                    "exit_timestamp": None,
                    "exit_price": None,
                    "exit_reason": None,
                    "return_pct": None,
                    "mark_price": 10.2,
                    "mark_return_pct": 2.0,
                    "mark_timestamp": FRESH_MARK_TIME,
                }
            ),
        ]
        return [
            item
            for item in rows
            if strategy_version is None or item.strategy_version == strategy_version
        ]


def test_win_rate_is_visible_as_provisional_before_sample_threshold() -> None:
    result = AuctionPerformanceService(
        StaticStore(29), StaticTradeStore(29)
    ).summarize(
        "auction-board-v1.0.0"
    )

    assert result.execution_sample_count == 29
    assert result.ready is False
    assert result.win_rate_1d == 51.72
    assert result.average_return_1d is not None
    assert result.completed_trade_count == 29
    assert len(result.closed_trades) == 29
    assert all(trade.state is AuctionTradeState.CLOSED for trade in result.closed_trades)
    assert result.trade_win_rate == 51.72


def test_performance_is_strategy_wide_and_version_isolated() -> None:
    result = AuctionPerformanceService(
        StaticStore(30), StaticTradeStore(30)
    ).summarize(
        "auction-board-v1.0.0"
    )

    assert result.strategy_version == "auction-board-v1.0.0"
    assert result.execution_sample_count == 30
    assert result.covered_trade_days == 10
    assert result.ready is True
    assert result.trade_win_rate == 50.0
    assert result.average_trade_return == 0.5
    assert result.win_rate_1d == 50.0
    assert result.daily_equal_weight_win_rate == 50.0
    assert not hasattr(result, "symbol")


def test_open_trade_count_includes_holdings_from_an_older_strategy() -> None:
    result = AuctionPerformanceService(
        StaticStore(1),
        CrossVersionOpenTradeStore(1),
        clock=lambda: PERFORMANCE_TIME,
    ).summarize("auction-board-v1.0.0")

    assert result.open_trade_count == 2
    assert len(result.open_trades) == 2
    assert result.open_trades[0].strategy_version == "auction-board-v0.9.0"
    assert result.open_trade_count == len(result.open_trades)
    assert result.average_open_return == 3.5


def test_average_open_return_is_none_when_any_open_trade_has_no_valid_mark() -> None:
    trade_store = CrossVersionOpenTradeStore(1)
    rows = trade_store.list_open()
    rows[1] = rows[1].model_copy(
        update={
            "mark_price": None,
            "mark_return_pct": None,
            "mark_timestamp": None,
        }
    )
    trade_store.list_open = lambda strategy_version=None: rows

    result = AuctionPerformanceService(
        StaticStore(1), trade_store, clock=lambda: PERFORMANCE_TIME
    ).summarize("auction-board-v1.0.0")

    assert result.average_open_return is None
    assert result.open_trades[0].mark_return_pct == 5.0
    assert result.open_trades[1].mark_return_pct is None


def test_performance_hides_a_persisted_mark_that_is_stale_after_close() -> None:
    trade_store = CrossVersionOpenTradeStore(1)
    rows = [
        trade.model_copy(
            update={"mark_timestamp": datetime(2026, 8, 3, 10, 0, tzinfo=SHANGHAI)}
        )
        for trade in trade_store.list_open()
    ]
    trade_store.list_open = lambda strategy_version=None: rows

    result = AuctionPerformanceService(
        StaticStore(1), trade_store, clock=lambda: PERFORMANCE_TIME
    ).summarize("auction-board-v1.0.0")

    assert result.average_open_return is None
    assert all(trade.mark_price is None for trade in result.open_trades)
    assert all(trade.mark_return_pct is None for trade in result.open_trades)
    assert all(trade.mark_timestamp is None for trade in result.open_trades)
