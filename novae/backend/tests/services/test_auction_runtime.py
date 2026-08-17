from datetime import date, datetime, timezone
from threading import Event, Thread
from zoneinfo import ZoneInfo

import pytest

from novae_api.models.auction import (
    AuctionCandidate,
    AuctionDragonTigerState,
    AuctionFormalState,
    AuctionObservation,
    AuctionObservationBreakdown,
    AuctionObservationTier,
    AuctionScoreBreakdown,
    AuctionSignal,
    AuctionSimulatedTrade,
    AuctionTradeState,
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
    AuctionViewMode,
    phase_for,
    view_mode_for,
)
from novae_api.services.auction_trade_lifecycle import AuctionTradeLifecycle
from novae_api.services.trading_calendar import (
    ChinaTradingCalendar,
    resolve_auction_session_dates,
)
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.auction_trades import AuctionTradeStore
from novae_api.storage.database import Database


SHANGHAI = ZoneInfo("Asia/Shanghai")


def test_market_phase_uses_high_frequency_around_auction_and_open() -> None:
    assert phase_for(datetime(2026, 8, 3, 1, 24, tzinfo=timezone.utc)) is AuctionMarketPhase.AUCTION_PREVIEW
    assert phase_for(datetime(2026, 8, 3, 1, 25, 30, tzinfo=timezone.utc)) is AuctionMarketPhase.AUCTION_FINAL
    assert phase_for(datetime(2026, 8, 3, 1, 32, tzinfo=timezone.utc)) is AuctionMarketPhase.OPEN_EXECUTION
    assert phase_for(datetime(2026, 8, 3, 2, 0, tzinfo=timezone.utc)) is AuctionMarketPhase.EARLY_INTRADAY


def test_view_mode_uses_session_time_instead_of_polling_cadence() -> None:
    calendar = ChinaTradingCalendar()
    cases = [
        (datetime(2026, 8, 5, 9, 14, 59, tzinfo=SHANGHAI), AuctionViewMode.OBSERVATION),
        (datetime(2026, 8, 5, 9, 24, 59, tzinfo=SHANGHAI), AuctionViewMode.PREVIEW),
        (datetime(2026, 8, 5, 9, 25, tzinfo=SHANGHAI), AuctionViewMode.FORMAL),
        (datetime(2026, 8, 5, 9, 30, tzinfo=SHANGHAI), AuctionViewMode.FORMAL),
        (datetime(2026, 8, 5, 12, 0, tzinfo=SHANGHAI), AuctionViewMode.FORMAL),
        (datetime(2026, 8, 5, 15, 0, tzinfo=SHANGHAI), AuctionViewMode.OBSERVATION),
        (datetime(2026, 8, 5, 15, 1, tzinfo=SHANGHAI), AuctionViewMode.OBSERVATION),
        (datetime(2026, 8, 8, 10, 0, tzinfo=SHANGHAI), AuctionViewMode.OBSERVATION),
    ]

    for moment, expected in cases:
        assert view_mode_for(
            moment,
            resolve_auction_session_dates(calendar, moment),
        ) is expected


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


def test_runtime_serializes_background_and_manual_refreshes() -> None:
    entered = Event()
    release = Event()
    calls = 0
    active = 0
    maximum_active = 0

    def refresh():
        nonlocal calls, active, maximum_active
        calls += 1
        active += 1
        maximum_active = max(maximum_active, active)
        if calls == 1:
            entered.set()
            assert release.wait(timeout=2)
        active -= 1
        return {"rows": [calls]}

    runtime = AuctionRuntime(refresh=refresh)
    first = Thread(target=runtime.refresh_once)
    second = Thread(target=runtime.refresh_once)

    first.start()
    assert entered.wait(timeout=2)
    second.start()
    release.set()
    first.join(timeout=2)
    second.join(timeout=2)

    assert maximum_active == 1
    assert calls == 2


def test_runtime_uses_exchange_calendar_for_outer_phase_and_closed_cadence() -> None:
    calendar = ChinaTradingCalendar()
    runtime = AuctionRuntime(
        refresh=lambda: {"phase": AuctionMarketPhase.CLOSED.value, "rows": []},
        calendar=calendar,
        now=lambda: datetime(2026, 2, 17, 10, 0, tzinfo=SHANGHAI),
    )

    snapshot = runtime.refresh_once()

    assert snapshot.data["phase"] == AuctionMarketPhase.CLOSED.value
    assert snapshot.phase is AuctionMarketPhase.CLOSED
    assert snapshot.next_refresh_seconds == 300.0


def test_runtime_start_and_stop_are_idempotent() -> None:
    runtime = AuctionRuntime(refresh=lambda: {"rows": []})

    runtime.start()
    runtime.start()
    runtime.stop()
    runtime.stop()

    assert runtime.running is False


def test_execution_refresher_invokes_trade_lifecycle_during_closed_phase(tmp_path) -> None:
    class Lifecycle:
        calls = 0

        def refresh(self, moment):
            self.calls += 1
            return type("Result", (), {"warnings": ("trade lifecycle warning",)})()

    database = Database(tmp_path / "novae.db")
    database.initialize()
    lifecycle = Lifecycle()
    refresher = AuctionExecutionRefresher(
        store=AuctionSignalStore(database),
        quote_provider=StaticQuotes(),
        transaction_provider=StaticTransactions(),
        strategy_version="auction-board-v1.4.0",
        now=lambda: datetime(2026, 8, 3, 15, 5, tzinfo=SHANGHAI),
        id_factory=lambda: "unused",
        trade_lifecycle=lifecycle,
    )

    snapshot = refresher()

    assert lifecycle.calls == 1
    assert "trade lifecycle warning" in snapshot["warnings"]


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


def test_execution_refresher_never_fetches_transactions_outside_execution_window(tmp_path) -> None:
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
        now=lambda: datetime(2026, 8, 3, 1, 40, tzinfo=timezone.utc),
        id_factory=lambda: "unused-event",
    )

    snapshot = refresher()

    assert snapshot["phase"] == AuctionMarketPhase.EARLY_INTRADAY.value
    assert transactions.calls == 0


@pytest.mark.parametrize(
    "moment",
    (
        datetime(2026, 8, 3, 1, 40, tzinfo=timezone.utc),
        datetime(2026, 8, 3, 3, 0, tzinfo=timezone.utc),
    ),
)
def test_intraday_refresher_promotes_confirmed_weak_signal_once(
    tmp_path,
    moment,
) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionSignalStore(database)
    late_session = moment.hour >= 3
    weak = frozen_signal().model_copy(
        update={
            "score": 63 if late_session else 40,
            "formal_state": AuctionFormalState.WEAK,
            "breakdown": frozen_signal().breakdown.model_copy(
                update={
                    "market_sentiment": 17 if late_session else 13.5,
                    "sector_strength": 15 if late_session else 7,
                    "previous_board": 20 if late_session else 12.5,
                    "final_auction": 3,
                    "popularity_fund": 8 if late_session else 4,
                    "total": 63 if late_session else 40,
                    "inputs": {
                        "candidate": {"previous_limit_days": 0},
                    },
                }
            ),
        }
    )
    store.insert_signal_once(weak)

    class PromotionQuotes:
        def fetch_quotes(self, symbols):
            return ProviderResult(
                source="promotion-quotes",
                as_of=moment,
                data={
                    symbols[0].qualified: Quote(
                        code=weak.code,
                        exchange=weak.exchange,
                        name=weak.name,
                        price=10.85 if late_session else 10.68,
                        pct=8.5 if late_session else 6.8,
                        previous_close=10,
                        open=10.3,
                        high=10.90 if late_session else 10.72,
                        low=10.25,
                        limit_up=11,
                        turnover=3.2,
                        volume_ratio=1.6,
                        timestamp=moment,
                    )
                },
            )

    transactions = StaticTransactions()
    ids = iter(("promotion-event-1", "promotion-event-2"))
    refresher = AuctionExecutionRefresher(
        store=store,
        quote_provider=PromotionQuotes(),
        transaction_provider=transactions,
        strategy_version="auction-board-v1.0.0",
        now=lambda: moment,
        id_factory=ids.__next__,
    )

    first = refresher()
    second = refresher()

    assert first["rows"][0]["execution_state"] == "allow"
    assert second["rows"][0]["execution_state"] == "allow"
    events = store.list_execution_events(weak.id)
    assert len(events) == 1
    assert events[0].payload["trigger_path"] == "intraday_promotion"
    assert transactions.calls == 0


def test_intraday_promotion_creates_simulated_trade_in_same_refresh(tmp_path) -> None:
    moment = datetime(2026, 8, 3, 1, 40, tzinfo=timezone.utc)
    database = Database(tmp_path / "novae.db")
    database.initialize()
    signal_store = AuctionSignalStore(database)
    trade_store = AuctionTradeStore(database)
    weak = frozen_signal().model_copy(
        update={
            "score": 40,
            "formal_state": AuctionFormalState.WEAK,
            "breakdown": frozen_signal().breakdown.model_copy(
                update={
                    "market_sentiment": 13.5,
                    "sector_strength": 7,
                    "previous_board": 12.5,
                    "final_auction": 3,
                    "popularity_fund": 4,
                    "total": 40,
                }
            ),
        }
    )
    signal_store.insert_signal_once(weak)

    class PromotionQuotes:
        def fetch_quotes(self, symbols):
            return ProviderResult(
                source="promotion-quotes",
                as_of=moment,
                data={
                    symbols[0].qualified: Quote(
                        code=weak.code,
                        exchange=weak.exchange,
                        name=weak.name,
                        price=10.68,
                        pct=6.8,
                        previous_close=10,
                        open=10.3,
                        high=10.72,
                        low=10.25,
                        limit_up=11,
                        turnover=3.2,
                        volume_ratio=1.6,
                        timestamp=moment,
                    )
                },
            )

    quotes = PromotionQuotes()
    lifecycle = AuctionTradeLifecycle(
        signal_store=signal_store,
        trade_store=trade_store,
        quote_provider=quotes,
        strategy_version=weak.strategy_version,
    )
    refresher = AuctionExecutionRefresher(
        store=signal_store,
        quote_provider=quotes,
        transaction_provider=StaticTransactions(),
        strategy_version=weak.strategy_version,
        now=lambda: moment,
        id_factory=iter(("promotion-event", "unused-event")).__next__,
        trade_store=trade_store,
        trade_lifecycle=lifecycle,
    )

    first = refresher()
    second = refresher()

    assert first["rows"][0]["execution_state"] == "allow"
    assert first["rows"][0]["trade"]["state"] == "open"
    assert first["rows"][0]["trade"]["entry_price"] == 10.68
    assert second["rows"][0]["trade"]["state"] == "open"
    assert second["rows"][0]["trade"]["entry_price"] == 10.68


def test_intraday_refresher_stops_new_entries_after_1430(tmp_path) -> None:
    moment = datetime(2026, 8, 3, 6, 31, tzinfo=timezone.utc)
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionSignalStore(database)
    store.insert_signal_once(frozen_signal())
    refresher = AuctionExecutionRefresher(
        store=store,
        quote_provider=StaticQuotes(),
        transaction_provider=StaticTransactions(),
        strategy_version="auction-board-v1.0.0",
        now=lambda: moment,
        id_factory=lambda: "cutoff-event",
    )

    snapshot = refresher()

    assert snapshot["phase"] == AuctionMarketPhase.INTRADAY.value
    assert snapshot["rows"][0]["execution_state"] == "wait"
    assert snapshot["rows"][0]["execution_reason"] == "已超过14:30新开仓窗口"


def test_closed_refresher_backfills_strategy_outcomes_once_per_day(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionSignalStore(database)

    class Outcomes:
        def __init__(self) -> None:
            self.dates = []

        def backfill(self, as_of_date):
            self.dates.append(as_of_date)
            return 0

    outcomes = Outcomes()
    refresher = AuctionExecutionRefresher(
        store=store,
        quote_provider=StaticQuotes(),
        transaction_provider=StaticTransactions(),
        outcome_service=outcomes,
        strategy_version="auction-board-v1.0.0",
        now=lambda: datetime(2026, 8, 3, 8, 30, tzinfo=timezone.utc),
        id_factory=lambda: "unused-event",
    )

    refresher()
    refresher()

    assert outcomes.dates == [date(2026, 8, 3)]


def observation(target_trade_date=date(2026, 8, 5)) -> AuctionObservation:
    candidate = AuctionCandidate(
        code="600000",
        exchange="SH",
        name="Test Stock",
        priority=1,
        sources=["limit_up"],
        industry="Banking",
    )
    return AuctionObservation(
        id="observation-1",
        target_trade_date=target_trade_date,
        source_trade_date=date(2026, 8, 4),
        strategy_version="auction-board-v1.1.0",
        candidate=candidate,
        score=76,
        tier=AuctionObservationTier.CORE,
        breakdown=AuctionObservationBreakdown(
            board_acceptance=30,
            sector_theme=20,
            popularity_fund=15,
            market_sentiment=11,
            total=76,
            coverage_pct=100,
        ),
        risk_gate=RiskGate.PASSED,
        dragon_tiger_state=AuctionDragonTigerState.VERIFIED_NOT_LISTED,
        created_at=datetime(2026, 8, 4, 8, tzinfo=timezone.utc),
        updated_at=datetime(2026, 8, 4, 8, tzinfo=timezone.utc),
    )


class PersistedObservationStore:
    def __init__(self, rows, target_trade_date=date(2026, 8, 5)) -> None:
        self.rows = rows
        self.calls = 0
        self.target_trade_date = target_trade_date

    def list_for_date(self, target_trade_date, strategy_version):
        self.calls += 1
        assert target_trade_date == self.target_trade_date
        assert strategy_version == "auction-board-v1.1.0"
        return self.rows


class ObservationServiceMustNotBuild:
    def ensure(self, target_trade_date, source_trade_date):
        raise AssertionError("persisted observations must be restored before rebuild")


class CompatibleObservationStore:
    def __init__(self, row: AuctionObservation) -> None:
        self.row = row
        self.saved: list[AuctionObservation] = []
        self.calls: list[tuple[date, str]] = []

    def list_for_date(self, target_trade_date, strategy_version):
        self.calls.append((target_trade_date, strategy_version))
        if strategy_version == "auction-board-v1.4.0":
            return [self.row]
        return list(self.saved)

    def upsert_many(self, rows):
        self.saved = list(rows)
        return self.saved


class EmptySignals:
    def __init__(self) -> None:
        self.rows = []
        self.events = {}

    def list_signals(self, *, trade_date, strategy_version):
        return self.rows

    def list_execution_events(self, signal_id):
        return self.events.get(signal_id, [])

    def append_execution_event(self, event):
        self.events.setdefault(event.signal_id, []).append(event)
        return event


class PreviewQuotes(StaticQuotes):
    calls = 0

    def fetch_quotes(self, symbols):
        self.calls += 1
        return super().fetch_quotes(symbols)


def stage_refresher(
    moment,
    *,
    signals=None,
    freeze_calls=None,
    target_trade_date=date(2026, 8, 5),
    trade_store=None,
    observations=None,
):
    signal_store = EmptySignals()
    signal_store.rows = list(signals or [])
    quotes = PreviewQuotes()
    persisted_observations = list(
        observations if observations is not None else [observation(target_trade_date)]
    )
    observation_store = PersistedObservationStore(
        persisted_observations,
        target_trade_date,
    )

    def freeze(session_dates, rows):
        assert [row.candidate.code for row in rows] == ["600000"]
        freeze_calls.append(session_dates.target_trade_date)
        signal_store.rows = [frozen_signal().model_copy(
            update={
                "trade_date": session_dates.target_trade_date,
                "strategy_version": "auction-board-v1.1.0",
            }
        )]

    return AuctionExecutionRefresher(
        store=signal_store,
        observation_store=observation_store,
        observation_service=ObservationServiceMustNotBuild(),
        quote_provider=quotes,
        transaction_provider=StaticTransactions(),
        strategy_version="auction-board-v1.1.0",
        calendar=ChinaTradingCalendar(),
        now=lambda: moment,
        id_factory=lambda: "event-1",
        freeze_observations=freeze if freeze_calls is not None else None,
        trade_store=trade_store,
    ), quotes, observation_store


def test_stage_aware_refresher_uses_persisted_observations_before_upstream_rebuild() -> None:
    refresher, quotes, _ = stage_refresher(
        datetime(2026, 8, 5, 8, 30, tzinfo=SHANGHAI)
    )

    snapshot = refresher()

    assert snapshot["phase"] == AuctionMarketPhase.CLOSED.value
    assert snapshot["view_mode"] == "review"
    assert snapshot["review_trade_date"] == "2026-08-04"
    assert snapshot["target_trade_date"] == "2026-08-05"
    assert snapshot["rows"] == []
    assert snapshot["observation_rows"][0]["quote"] is not None
    assert round(snapshot["observation_rows"][0]["quote"]["pct"], 2) == 4.8
    assert quotes.calls == 1


def test_closed_stage_keeps_review_available_before_the_next_session() -> None:
    for moment, target_date, review_date in (
        (datetime(2026, 8, 5, 8, 30, tzinfo=SHANGHAI), date(2026, 8, 5), date(2026, 8, 4)),
        (datetime(2026, 8, 8, 10, 0, tzinfo=SHANGHAI), date(2026, 8, 10), date(2026, 8, 7)),
    ):
        refresher, _, _ = stage_refresher(
            moment,
            target_trade_date=target_date,
            observations=[observation(target_date)],
        )

        snapshot = refresher()

        assert snapshot["phase"] == AuctionMarketPhase.CLOSED.value
        assert snapshot["view_mode"] == "review"
        assert snapshot["target_trade_date"] == target_date.isoformat()
        assert snapshot["review_trade_date"] == review_date.isoformat()
        assert "review_rows" in snapshot


def test_stage_refresher_reuses_compatible_observation_pool_before_rebuild() -> None:
    source = observation().model_copy(
        update={"strategy_version": "auction-board-v1.4.0"}
    )
    observation_store = CompatibleObservationStore(source)
    refresher = AuctionExecutionRefresher(
        store=EmptySignals(),
        observation_store=observation_store,
        observation_service=ObservationServiceMustNotBuild(),
        quote_provider=PreviewQuotes(),
        transaction_provider=StaticTransactions(),
        strategy_version="auction-board-v1.5.0",
        calendar=ChinaTradingCalendar(),
        now=lambda: datetime(2026, 8, 5, 8, 30, tzinfo=SHANGHAI),
        id_factory=lambda: "event-1",
    )

    snapshot = refresher()

    assert observation_store.calls == [
        (date(2026, 8, 5), "auction-board-v1.5.0"),
        (date(2026, 8, 5), "auction-board-v1.4.0"),
    ]
    assert len(observation_store.saved) == 1
    assert observation_store.saved[0].strategy_version == "auction-board-v1.5.0"
    assert observation_store.saved[0].candidate == source.candidate
    assert observation_store.saved[0].evidence == source.evidence
    assert observation_store.saved[0].created_at == source.created_at
    assert snapshot["observation_rows"][0]["observation"]["strategy_version"] == (
        "auction-board-v1.5.0"
    )


def test_persisted_observation_snapshot_hides_non_main_board_candidates() -> None:
    main_board = observation()
    star_board = observation().model_copy(
        update={
            "id": "observation-star",
            "candidate": main_board.candidate.model_copy(
                update={"code": "688073", "name": "毕得医药"}
            ),
        }
    )
    refresher, _, _ = stage_refresher(
        datetime(2026, 8, 5, 8, 30, tzinfo=SHANGHAI),
        observations=[star_board, main_board],
    )

    snapshot = refresher()

    assert [
        row["observation"]["candidate"]["code"]
        for row in snapshot["observation_rows"]
    ] == ["600000"]


def test_preview_quotes_observations_without_formal_freeze() -> None:
    freeze_calls: list[date] = []
    refresher, quotes, _ = stage_refresher(
        datetime(2026, 8, 5, 9, 16, tzinfo=SHANGHAI),
        freeze_calls=freeze_calls,
    )

    snapshot = refresher()

    assert snapshot["view_mode"] == AuctionViewMode.PREVIEW.value
    assert snapshot["rows"] == []
    assert snapshot["observation_rows"][0]["quote"] is not None
    assert freeze_calls == []
    assert quotes.calls == 1


def test_formal_boundary_freezes_persisted_candidates_and_lunch_keeps_formal_view() -> None:
    freeze_calls: list[date] = []
    refresher, _, _ = stage_refresher(
        datetime(2026, 8, 5, 9, 25, 1, tzinfo=SHANGHAI),
        freeze_calls=freeze_calls,
    )

    formal = refresher()

    assert formal["view_mode"] == AuctionViewMode.FORMAL.value
    assert formal["rows"]
    assert formal["observation_rows"] == []
    assert formal["rows"][0]["execution_state"] == "pending_order"
    assert freeze_calls == [date(2026, 8, 5)]

    lunch_refresher, _, _ = stage_refresher(
        datetime(2026, 8, 5, 12, 0, tzinfo=SHANGHAI),
        signals=[frozen_signal().model_copy(update={"strategy_version": "auction-board-v1.1.0", "trade_date": date(2026, 8, 5)})],
    )
    lunch = lunch_refresher()
    assert lunch["phase"] == AuctionMarketPhase.CLOSED.value
    assert lunch["view_mode"] == AuctionViewMode.FORMAL.value
    assert lunch["rows"]


def test_formal_snapshot_exposes_an_existing_simulated_trade() -> None:
    signal = frozen_signal().model_copy(
        update={
            "strategy_version": "auction-board-v1.1.0",
            "trade_date": date(2026, 8, 5),
        }
    )
    trade = AuctionSimulatedTrade(
        id="trade-1",
        signal_id=signal.id,
        strategy_version=signal.strategy_version,
        code=signal.code,
        exchange=signal.exchange,
        name=signal.name,
        state=AuctionTradeState.OPEN,
        entry_timestamp=datetime(2026, 8, 5, 9, 31, tzinfo=SHANGHAI),
        entry_price=10.40,
        highest_price=10.48,
        mark_price=10.60,
        mark_return_pct=1.9231,
        mark_timestamp=datetime(2026, 8, 5, 9, 0, tzinfo=SHANGHAI),
        created_at=datetime(2026, 8, 5, 9, 31, tzinfo=SHANGHAI),
        updated_at=datetime(2026, 8, 5, 9, 35, tzinfo=SHANGHAI),
    )

    class ExistingTradeStore:
        def get_for_signal(self, signal_id):
            assert signal_id == signal.id
            return trade

        def list_open(self, strategy_version=None):
            assert strategy_version is None
            return [trade]

    refresher, _, _ = stage_refresher(
        datetime(2026, 8, 5, 9, 35, tzinfo=SHANGHAI),
        signals=[signal],
        trade_store=ExistingTradeStore(),
    )

    snapshot = refresher()

    assert snapshot["rows"][0]["trade"]["state"] == "open"
    assert snapshot["trade_rows"][0]["signal_id"] == signal.id
    assert snapshot["rows"][0]["trade"]["mark_price"] is None
    assert snapshot["trade_rows"][0]["mark_price"] is None


def test_closed_trade_history_hides_a_stale_mark_on_an_open_trade() -> None:
    signal = frozen_signal()
    trade = AuctionSimulatedTrade(
        id="trade-history",
        signal_id=signal.id,
        strategy_version=signal.strategy_version,
        code=signal.code,
        exchange=signal.exchange,
        name=signal.name,
        state=AuctionTradeState.OPEN,
        entry_timestamp=datetime(2026, 8, 5, 9, 31, tzinfo=SHANGHAI),
        entry_price=10.40,
        highest_price=10.60,
        mark_price=10.60,
        mark_return_pct=1.9231,
        mark_timestamp=datetime(2026, 8, 5, 10, 0, tzinfo=SHANGHAI),
        created_at=datetime(2026, 8, 5, 9, 31, tzinfo=SHANGHAI),
        updated_at=datetime(2026, 8, 5, 10, 0, tzinfo=SHANGHAI),
    )

    class TradeHistoryStore:
        def list_trades(self, strategy_version=None, *, limit=None):
            assert strategy_version is None
            assert limit == 200
            return [trade]

    refresher, _, _ = stage_refresher(
        datetime(2026, 8, 5, 15, 30, tzinfo=SHANGHAI),
        target_trade_date=date(2026, 8, 6),
        observations=[observation(date(2026, 8, 6))],
        trade_store=TradeHistoryStore(),
    )

    snapshot = refresher()

    assert snapshot["trade_rows"][0]["state"] == "open"
    assert snapshot["trade_rows"][0]["mark_price"] is None
    assert snapshot["trade_rows"][0]["mark_return_pct"] is None
    assert snapshot["trade_rows"][0]["mark_timestamp"] is None


def test_formal_view_after_final_window_never_rebuilds_or_freezes_on_restart() -> None:
    for moment in (
        datetime(2026, 8, 5, 9, 30, tzinfo=SHANGHAI),
        datetime(2026, 8, 5, 12, 0, tzinfo=SHANGHAI),
    ):
        freeze_calls: list[date] = []
        refresher, quotes, observation_store = stage_refresher(
            moment,
            freeze_calls=freeze_calls,
        )

        snapshot = refresher()

        assert snapshot["view_mode"] == AuctionViewMode.FORMAL.value
        assert snapshot["rows"] == []
        assert freeze_calls == []
        assert observation_store.calls == 0
        assert quotes.calls == 0


def test_exact_close_switches_to_next_session_observation_without_freeze() -> None:
    freeze_calls: list[date] = []
    refresher, quotes, observation_store = stage_refresher(
        datetime(2026, 8, 5, 15, 0, tzinfo=SHANGHAI),
        freeze_calls=freeze_calls,
        target_trade_date=date(2026, 8, 6),
    )

    snapshot = refresher()

    assert snapshot["phase"] == AuctionMarketPhase.CLOSED.value
    assert snapshot["view_mode"] == "review"
    assert snapshot["target_trade_date"] == "2026-08-06"
    assert snapshot["rows"] == []
    assert snapshot["observation_rows"]
    assert snapshot["review_trade_date"] == "2026-08-05"
    assert snapshot["review_rows"] == []
    assert snapshot["trade_rows"] == []
    assert observation_store.calls == 1
    assert quotes.calls == 1
    assert freeze_calls == []
