from datetime import date, datetime, timedelta, timezone

from novae_api.models.radar import EntryState
from novae_api.scoring.radar_timing import TimingEvaluation
from novae_api.services.radar_timing_state import RadarTimingStabilizer


TRADE_DATE = date(2026, 7, 17)
T1 = datetime(2026, 7, 17, 1, 30, tzinfo=timezone.utc)
T2 = T1 + timedelta(seconds=30)
T3 = T2 + timedelta(seconds=30)
T4 = T3 + timedelta(seconds=30)
T5 = T4 + timedelta(seconds=30)
FINGERPRINT = (9.5, 10.5, 8.5, 12.0, 13.0)


class Clock:
    def __init__(self, now: datetime = T1) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def evaluation(state: EntryState, timing_score: float | None = 75) -> TimingEvaluation:
    return TimingEvaluation(
        timing_score=timing_score,
        candidate_state=state,
        rationale=f"candidate: {state.value}",
    )


def update(
    store: RadarTimingStabilizer,
    timestamp: datetime | None,
    state: EntryState,
    *,
    symbol: str = "600001.SH",
    trade_date: date = TRADE_DATE,
    fingerprint: tuple[float | None, ...] = FINGERPRINT,
) -> EntryState:
    return store.update(
        symbol,
        trade_date,
        timestamp,
        fingerprint,
        evaluation(state),
    )


def ready_store(*, clock: Clock | None = None) -> RadarTimingStabilizer:
    store = RadarTimingStabilizer(clock=clock or Clock())
    assert update(store, T1, EntryState.READY) is EntryState.WAIT_CONFIRMATION
    assert update(store, T2, EntryState.READY) is EntryState.READY
    return store


def test_ready_requires_two_distinct_quote_timestamps() -> None:
    store = RadarTimingStabilizer(clock=Clock())

    first = update(store, T1, EntryState.READY)
    duplicate = update(store, T1, EntryState.READY)
    second = update(store, T2, EntryState.READY)

    assert first is EntryState.WAIT_CONFIRMATION
    assert duplicate is EntryState.WAIT_CONFIRMATION
    assert second is EntryState.READY


def test_ready_requires_two_failures_to_exit() -> None:
    store = ready_store()

    assert update(store, T3, EntryState.WAIT_CONFIRMATION) is EntryState.READY
    assert update(store, T4, EntryState.WAIT_CONFIRMATION) is EntryState.WAIT_CONFIRMATION


def test_ready_recovery_clears_the_failure_count() -> None:
    store = ready_store()

    assert update(store, T3, EntryState.WAIT_PULLBACK) is EntryState.READY
    assert update(store, T4, EntryState.READY) is EntryState.READY
    assert update(store, T5, EntryState.WAIT_CONFIRMATION) is EntryState.READY


def test_safety_states_override_immediately() -> None:
    for state in (EntryState.BLOCKED, EntryState.DO_NOT_CHASE):
        store = ready_store()

        assert update(store, T3, state) is state


def test_immediate_states_override_ready_for_duplicate_and_older_timestamps() -> None:
    for timestamp in (T2, T1):
        for state in (EntryState.BLOCKED, EntryState.DO_NOT_CHASE):
            store = ready_store()

            assert update(store, timestamp, state) is state


def test_insufficient_data_keeps_last_state_for_ninety_seconds() -> None:
    clock = Clock(T3)
    store = ready_store(clock=clock)

    assert update(store, T3, EntryState.INSUFFICIENT_DATA) is EntryState.READY
    clock.now += timedelta(seconds=89)
    assert update(store, T3, EntryState.INSUFFICIENT_DATA) is EntryState.READY
    clock.now += timedelta(seconds=1)
    assert update(store, T3, EntryState.INSUFFICIENT_DATA) is EntryState.INSUFFICIENT_DATA


def test_duplicate_immediate_state_does_not_extend_timestamp_expiry() -> None:
    clock = Clock()
    store = ready_store(clock=clock)

    clock.now += timedelta(minutes=29)
    assert update(store, T2, EntryState.BLOCKED) is EntryState.BLOCKED
    clock.now += timedelta(minutes=1)

    assert update(store, T2, EntryState.READY) is EntryState.WAIT_CONFIRMATION


def test_ready_needs_two_new_quotes_after_an_immediate_override() -> None:
    store = ready_store()
    assert update(store, T3, EntryState.BLOCKED) is EntryState.BLOCKED

    assert update(store, T3, EntryState.READY) is EntryState.BLOCKED
    assert update(store, T4, EntryState.READY) is EntryState.WAIT_CONFIRMATION
    assert update(store, T5, EntryState.READY) is EntryState.READY


def test_trade_date_change_resets_confirmation() -> None:
    store = ready_store()

    next_date = TRADE_DATE + timedelta(days=1)
    assert (
        update(store, T3, EntryState.READY, trade_date=next_date)
        is EntryState.WAIT_CONFIRMATION
    )


def test_any_plan_price_change_resets_confirmation() -> None:
    store = ready_store()

    for index in range(len(FINGERPRINT)):
        changed = list(FINGERPRINT)
        changed[index] = changed[index] + 0.01  # type: ignore[operator]
        assert (
            update(store, T3, EntryState.READY, fingerprint=tuple(changed))
            is EntryState.WAIT_CONFIRMATION
        )
        store = ready_store()


def test_thirty_minutes_without_a_new_timestamp_resets_confirmation() -> None:
    clock = Clock()
    store = ready_store(clock=clock)

    clock.now += timedelta(minutes=29)
    assert update(store, T2, EntryState.READY) is EntryState.READY
    clock.now += timedelta(minutes=1)
    assert update(store, T2, EntryState.READY) is EntryState.WAIT_CONFIRMATION

    assert update(store, T1, EntryState.READY) is EntryState.WAIT_CONFIRMATION
    assert update(store, T3, EntryState.READY) is EntryState.WAIT_CONFIRMATION
    assert update(store, T4, EntryState.READY) is EntryState.READY


def test_missing_quote_timestamp_cannot_complete_confirmation() -> None:
    clock = Clock()
    store = RadarTimingStabilizer(clock=clock)

    assert update(store, None, EntryState.READY) is EntryState.WAIT_CONFIRMATION
    clock.now += timedelta(seconds=90)
    assert update(store, None, EntryState.READY) is EntryState.INSUFFICIENT_DATA
    assert update(store, T1, EntryState.READY) is EntryState.WAIT_CONFIRMATION
    assert update(store, None, EntryState.READY) is EntryState.WAIT_CONFIRMATION


def test_symbols_keep_independent_confirmation_state() -> None:
    store = RadarTimingStabilizer(clock=Clock())

    assert update(store, T1, EntryState.READY, symbol="600001.SH") is EntryState.WAIT_CONFIRMATION
    assert update(store, T1, EntryState.READY, symbol="000001.SZ") is EntryState.WAIT_CONFIRMATION
    assert update(store, T2, EntryState.READY, symbol="600001.SH") is EntryState.READY
    assert update(store, T2, EntryState.WAIT_PULLBACK, symbol="000001.SZ") is EntryState.WAIT_PULLBACK


def test_invalidate_clears_only_the_requested_symbol_history() -> None:
    store = RadarTimingStabilizer(clock=Clock())
    for symbol in ("600001.SH", "000001.SZ"):
        assert update(store, T1, EntryState.READY, symbol=symbol) is EntryState.WAIT_CONFIRMATION
        assert update(store, T2, EntryState.READY, symbol=symbol) is EntryState.READY

    store.invalidate("600001.SH")

    assert update(store, T3, EntryState.READY, symbol="600001.SH") is EntryState.WAIT_CONFIRMATION
    assert update(store, T3, EntryState.READY, symbol="000001.SZ") is EntryState.READY
