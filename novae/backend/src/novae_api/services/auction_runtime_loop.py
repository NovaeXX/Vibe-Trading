from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timezone
from enum import Enum
from threading import Event, Lock, RLock, Thread, current_thread
from typing import Any
from zoneinfo import ZoneInfo

from novae_api.services.trading_calendar import ChinaTradingCalendar

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class AuctionMarketPhase(str, Enum):
    AUCTION_PREVIEW = "auction_preview"
    AUCTION_FINAL = "auction_final"
    OPEN_EXECUTION = "open_execution"
    EARLY_INTRADAY = "early_intraday"
    INTRADAY = "intraday"
    CLOSED = "closed"


BASE_INTERVALS: dict[AuctionMarketPhase, float] = {
    AuctionMarketPhase.AUCTION_PREVIEW: 2.0,
    AuctionMarketPhase.AUCTION_FINAL: 1.0,
    AuctionMarketPhase.OPEN_EXECUTION: 1.0,
    AuctionMarketPhase.EARLY_INTRADAY: 4.0,
    AuctionMarketPhase.INTRADAY: 20.0,
    AuctionMarketPhase.CLOSED: 300.0,
}
BACKOFF_STEPS = (1.0, 2.0, 5.0, 10.0)


def phase_for(
    moment: datetime,
    *,
    calendar: ChinaTradingCalendar | None = None,
) -> AuctionMarketPhase:
    """Resolve the runtime refresh phase for a timezone-aware moment.

    Args:
        moment: Timestamp to classify.
        calendar: Optional China trading calendar for holiday detection.

    Returns:
        The refresh phase controlling cadence and execution behavior.

    Raises:
        ValueError: If ``moment`` is timezone naive.
    """

    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("market phase clock must include timezone")
    local = moment.astimezone(SHANGHAI_TZ)
    if calendar is not None and not calendar.is_trading_day(local.date()):
        return AuctionMarketPhase.CLOSED
    if local.weekday() >= 5:
        return AuctionMarketPhase.CLOSED
    current = local.time()
    if time(9, 15) <= current < time(9, 25):
        return AuctionMarketPhase.AUCTION_PREVIEW
    if time(9, 25) <= current < time(9, 30):
        return AuctionMarketPhase.AUCTION_FINAL
    if time(9, 30) <= current < time(9, 35):
        return AuctionMarketPhase.OPEN_EXECUTION
    if time(9, 35) <= current < time(10, 30):
        return AuctionMarketPhase.EARLY_INTRADAY
    if time(10, 30) <= current <= time(11, 30) or time(13, 0) <= current < time(15, 0):
        return AuctionMarketPhase.INTRADAY
    return AuctionMarketPhase.CLOSED


class AdaptiveAuctionCadence:
    """Adjust refresh cadence after failures and sustained recovery."""

    def __init__(self) -> None:
        """Initialize cadence counters at the healthy base interval."""

        self._failure_count = 0
        self._success_count = 0
        self._backoff_index = 0

    @property
    def backoff_seconds(self) -> float:
        """Return the active provider backoff floor in seconds."""

        return BACKOFF_STEPS[self._backoff_index]

    @property
    def degraded(self) -> bool:
        """Return whether recent failures place the runtime in degraded mode."""

        return self._failure_count >= 3 or self._backoff_index > 0

    def interval_for(self, phase: AuctionMarketPhase) -> float:
        """Return the larger of phase cadence and provider backoff.

        Args:
            phase: Current market phase.

        Returns:
            Refresh interval in seconds.
        """

        return max(BASE_INTERVALS[phase], self.backoff_seconds)

    def record_failure(self) -> float:
        """Record one provider failure and return the backoff floor."""

        self._failure_count += 1
        self._success_count = 0
        if self._failure_count >= 5:
            self._backoff_index = 3
        elif self._failure_count == 4:
            self._backoff_index = 2
        elif self._failure_count == 3:
            self._backoff_index = 1
        return self.backoff_seconds

    def record_success(self) -> float:
        """Record one success and return the recovered backoff floor."""

        self._failure_count = 0
        if self._backoff_index == 0:
            self._success_count = 0
            return self.backoff_seconds
        self._success_count += 1
        if self._success_count >= 5:
            self._backoff_index -= 1
            self._success_count = 0
        return self.backoff_seconds


@dataclass(frozen=True, slots=True)
class AuctionRuntimeSnapshot:
    data: dict[str, Any]
    updated_at: datetime | None
    phase: AuctionMarketPhase
    next_refresh_seconds: float
    degraded: bool
    last_error: str | None


class AuctionRuntime:
    """Own the latest auction snapshot and serialized refresh loop."""

    def __init__(
        self,
        *,
        refresh: Callable[[], dict[str, Any]],
        now: Callable[[], datetime] | None = None,
        cadence: AdaptiveAuctionCadence | None = None,
        calendar: ChinaTradingCalendar | None = None,
        close: Callable[[], None] | None = None,
    ) -> None:
        """Initialize the runtime without starting its worker thread.

        Args:
            refresh: Callable that builds one complete stage snapshot.
            now: Optional timezone-aware clock.
            cadence: Optional adaptive cadence state.
            calendar: Optional China trading calendar.
            close: Optional resource cleanup callback invoked once on stop.
        """

        self._refresh = refresh
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._cadence = cadence or AdaptiveAuctionCadence()
        self._calendar = calendar
        self._close = close
        self._closed = False
        self._stop = Event()
        self._thread: Thread | None = None
        self._refresh_lock = Lock()
        self._lock = RLock()
        self._snapshot = AuctionRuntimeSnapshot(
            data={},
            updated_at=None,
            phase=AuctionMarketPhase.CLOSED,
            next_refresh_seconds=BASE_INTERVALS[AuctionMarketPhase.CLOSED],
            degraded=False,
            last_error=None,
        )

    @property
    def running(self) -> bool:
        """Return whether the background refresh thread is alive."""

        return self._thread is not None and self._thread.is_alive()

    def snapshot(self) -> AuctionRuntimeSnapshot:
        """Return the latest immutable runtime snapshot."""

        with self._lock:
            return self._snapshot

    def refresh_once(self) -> AuctionRuntimeSnapshot:
        """Refresh once while serializing background and manual requests.

        Returns:
            The newly published success or degraded snapshot.
        """

        with self._refresh_lock:
            now = self._now()
            phase = phase_for(now, calendar=self._calendar)
            try:
                data = self._refresh()
            except Exception as error:
                self._cadence.record_failure()
                with self._lock:
                    self._snapshot = AuctionRuntimeSnapshot(
                        data=self._snapshot.data,
                        updated_at=self._snapshot.updated_at,
                        phase=phase,
                        next_refresh_seconds=self._cadence.interval_for(phase),
                        degraded=True,
                        last_error=str(error),
                    )
                    return self._snapshot
            self._cadence.record_success()
            with self._lock:
                self._snapshot = AuctionRuntimeSnapshot(
                    data=data,
                    updated_at=now,
                    phase=phase,
                    next_refresh_seconds=self._cadence.interval_for(phase),
                    degraded=self._cadence.degraded,
                    last_error=None,
                )
                return self._snapshot

    def start(self) -> None:
        """Start the daemon refresh thread when it is not already running."""

        if self.running:
            return
        self._stop.clear()
        self._thread = Thread(
            target=self._run,
            name="novae-auction-runtime",
            daemon=True,
        )
        self._thread.start()

    def stop(self, *, timeout: float = 2.0) -> None:
        """Stop the refresh thread and close owned provider resources.

        Args:
            timeout: Maximum seconds to wait for the worker thread.
        """

        thread = self._thread
        if thread is not None:
            self._stop.set()
            if thread is not current_thread():
                thread.join(timeout=timeout)
            self._thread = None
        if self._close is not None and not self._closed:
            self._close()
            self._closed = True

    def _run(self) -> None:
        while not self._stop.is_set():
            snapshot = self.refresh_once()
            self._stop.wait(snapshot.next_refresh_seconds)
