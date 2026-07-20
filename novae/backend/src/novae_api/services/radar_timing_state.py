from collections.abc import Callable, Hashable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from threading import RLock

from novae_api.models.radar import EntryState
from novae_api.scoring.radar_timing import TimingEvaluation


_RESET_AFTER = timedelta(minutes=30)
_MISSING_GRACE = timedelta(seconds=90)
_IMMEDIATE_STATES = {
    EntryState.BLOCKED,
    EntryState.DO_NOT_CHASE,
}


@dataclass(slots=True)
class _SymbolState:
    trade_date: date
    plan_fingerprint: Hashable
    stable_state: EntryState = EntryState.WAIT_CONFIRMATION
    last_timestamp: datetime | None = None
    last_seen_at: datetime | None = None
    missing_since: datetime | None = None
    positive_streak: int = 0
    negative_streak: int = 0


class RadarTimingStabilizer:
    def __init__(
        self,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._states: dict[str, _SymbolState] = {}
        self._lock = RLock()

    def invalidate(self, symbol: str) -> None:
        with self._lock:
            self._states.pop(symbol, None)

    def update(
        self,
        symbol: str,
        trade_date: date,
        quote_timestamp: datetime | None,
        plan_fingerprint: Hashable,
        evaluation: TimingEvaluation,
    ) -> EntryState:
        with self._lock:
            now = self._clock()
            state = self._states.get(symbol)
            if state is None:
                state = _SymbolState(trade_date, plan_fingerprint)
                self._states[symbol] = state
            elif (
                state.trade_date != trade_date
                or state.plan_fingerprint != plan_fingerprint
            ):
                state = _SymbolState(trade_date, plan_fingerprint)
                self._states[symbol] = state
            elif (
                state.last_seen_at is not None
                and now - state.last_seen_at >= _RESET_AFTER
            ):
                state.stable_state = EntryState.WAIT_CONFIRMATION
                state.positive_streak = 0
                state.negative_streak = 0
                state.last_seen_at = None

            candidate = evaluation.candidate_state
            if candidate in _IMMEDIATE_STATES:
                state.missing_since = None
                self._record_timestamp(state, quote_timestamp, now)
                state.stable_state = candidate
                state.positive_streak = 0
                state.negative_streak = 0
                return candidate

            if candidate is EntryState.INSUFFICIENT_DATA or quote_timestamp is None:
                if state.missing_since is None:
                    state.missing_since = now
                if now - state.missing_since < _MISSING_GRACE:
                    return state.stable_state
                state.stable_state = EntryState.INSUFFICIENT_DATA
                state.positive_streak = 0
                state.negative_streak = 0
                return state.stable_state

            state.missing_since = None
            if (
                state.last_timestamp is not None
                and quote_timestamp <= state.last_timestamp
            ):
                return state.stable_state

            if not self._record_timestamp(state, quote_timestamp, now):
                return state.stable_state

            if candidate is EntryState.READY:
                state.negative_streak = 0
                if state.stable_state is EntryState.READY:
                    state.positive_streak = 0
                    return state.stable_state
                state.positive_streak += 1
                if state.positive_streak >= 2:
                    state.stable_state = EntryState.READY
                    state.positive_streak = 0
                else:
                    state.stable_state = EntryState.WAIT_CONFIRMATION
                return state.stable_state

            state.positive_streak = 0
            if state.stable_state is EntryState.READY:
                state.negative_streak += 1
                if state.negative_streak < 2:
                    return state.stable_state
            state.stable_state = candidate
            state.negative_streak = 0
            return state.stable_state

    @staticmethod
    def _record_timestamp(
        state: _SymbolState,
        quote_timestamp: datetime | None,
        now: datetime,
    ) -> bool:
        if quote_timestamp is None or (
            state.last_timestamp is not None
            and quote_timestamp <= state.last_timestamp
        ):
            return False
        state.last_timestamp = quote_timestamp
        state.last_seen_at = now
        return True
