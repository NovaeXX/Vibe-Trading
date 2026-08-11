from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from enum import Enum
from pathlib import Path
from threading import Event, RLock, Thread, current_thread
from typing import Any, Protocol
from uuid import uuid4
from zoneinfo import ZoneInfo

from novae_api.models.auction import (
    AuctionExecutionEvent,
    AuctionExecutionState,
    AuctionFormalState,
    AuctionObservation,
    AuctionSignal,
    TradePrint,
)
from novae_api.models.market import Quote
from novae_api.providers.astock.mootdx import MootdxQuoteProvider
from novae_api.providers.astock.router import AStockRouter
from novae_api.providers.astock.symbols import AStockSymbol, normalize_symbol
from novae_api.providers.astock.tencent import TencentQuoteProvider
from novae_api.providers.base import ProviderError, ProviderResult
from novae_api.services.auction_execution import (
    AuctionExecutionDecision,
    evaluate_execution,
)
from novae_api.services.auction_universe import is_main_board_candidate
from novae_api.services.trading_calendar import (
    AuctionSessionDates,
    ChinaTradingCalendar,
    resolve_auction_session_dates,
)
from novae_api.storage.auction_observations import AuctionObservationStore
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.database import Database

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class AuctionMarketPhase(str, Enum):
    AUCTION_PREVIEW = "auction_preview"
    AUCTION_FINAL = "auction_final"
    OPEN_EXECUTION = "open_execution"
    EARLY_INTRADAY = "early_intraday"
    INTRADAY = "intraday"
    CLOSED = "closed"


class AuctionViewMode(str, Enum):
    OBSERVATION = "observation"
    PREVIEW = "preview"
    FORMAL = "formal"


BASE_INTERVALS: dict[AuctionMarketPhase, float] = {
    AuctionMarketPhase.AUCTION_PREVIEW: 2.0,
    AuctionMarketPhase.AUCTION_FINAL: 1.0,
    AuctionMarketPhase.OPEN_EXECUTION: 1.0,
    AuctionMarketPhase.EARLY_INTRADAY: 4.0,
    AuctionMarketPhase.INTRADAY: 20.0,
    AuctionMarketPhase.CLOSED: 300.0,
}
BACKOFF_STEPS = (1.0, 2.0, 5.0, 10.0)


def _quote_payload(quote: Quote | None) -> dict[str, Any] | None:
    if quote is None:
        return None
    payload = quote.model_dump(mode="json")
    if (
        payload.get("pct") is None
        and quote.price is not None
        and quote.previous_close not in (None, 0)
    ):
        payload["pct"] = ((quote.price / quote.previous_close) - 1) * 100
    return payload


class _AuctionObservationBuilder(Protocol):
    """Build a persisted observation pool for a target trading date."""

    def ensure(
        self,
        target_trade_date: date,
        source_trade_date: date,
    ) -> list[AuctionObservation]:
        """Return or build the observation pool for the target date."""

        ...


class _AuctionQuoteReader(Protocol):
    """Read quote snapshots required by the auction runtime."""

    def fetch_quotes(
        self,
        symbols: Sequence[AStockSymbol],
    ) -> ProviderResult[dict[str, Quote]]:
        """Fetch the latest quote for each requested symbol."""

        ...


class _AuctionTransactionReader(Protocol):
    """Read transaction prints required by open-execution checks."""

    def fetch_transactions(
        self,
        symbol: AStockSymbol,
        trade_date: date,
    ) -> ProviderResult[list[TradePrint]]:
        """Fetch transaction prints for one security and trading date."""

        ...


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


def view_mode_for(
    moment: datetime,
    session_dates: AuctionSessionDates,
) -> AuctionViewMode:
    """Map session time to the user-facing view independently of cadence.

    Args:
        moment: Timestamp to classify.
        session_dates: Resolved source and target trading-session dates.

    Returns:
        Observation, preview, or formal presentation mode.

    Raises:
        ValueError: If ``moment`` is timezone naive.
    """

    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("auction view clock must include timezone")
    if not session_dates.is_trading_session:
        return AuctionViewMode.OBSERVATION

    current = moment.astimezone(SHANGHAI_TZ).time()
    if current < time(9, 15) or current >= time(15, 0):
        return AuctionViewMode.OBSERVATION
    if current < time(9, 25):
        return AuctionViewMode.PREVIEW
    return AuctionViewMode.FORMAL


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
        """Record one provider failure and return the updated backoff floor."""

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
        """Record one success and return the gradually recovered backoff floor."""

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


class AuctionExecutionRefresher:
    """Build one stage-aware snapshot from persisted strategy evidence."""

    def __init__(
        self,
        *,
        store: AuctionSignalStore,
        observation_store: AuctionObservationStore | None = None,
        observation_service: _AuctionObservationBuilder | None = None,
        quote_provider: _AuctionQuoteReader,
        transaction_provider: _AuctionTransactionReader,
        strategy_version: str,
        now: Callable[[], datetime] | None = None,
        id_factory: Callable[[], str],
        calendar: ChinaTradingCalendar | None = None,
        freeze_observations: (
            Callable[[AuctionSessionDates, Sequence[AuctionObservation]], object] | None
        ) = None,
        prepare_signals: Callable[[], object] | None = None,
        outcome_service=None,
        trade_lifecycle=None,
        trade_store=None,
    ) -> None:
        """Initialize the stage-aware auction snapshot builder.

        Args:
            store: Formal signal and execution-event persistence.
            observation_store: Optional closed-market observation persistence.
            observation_service: Optional builder used when a pool is not persisted.
            quote_provider: Quote reader for preview and formal rows.
            transaction_provider: Transaction reader for opening execution checks.
            strategy_version: Strategy identifier for all reads and writes.
            now: Optional timezone-aware runtime clock.
            id_factory: Identifier factory for execution events.
            calendar: Optional China trading calendar.
            freeze_observations: Optional callback that freezes observations as signals.
            prepare_signals: Legacy fallback callback when no freeze callback exists.
        """

        self._store = store
        self._observation_store = observation_store
        self._observation_service = observation_service
        self._quotes = quote_provider
        self._transactions = transaction_provider
        self._strategy_version = strategy_version
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._id_factory = id_factory
        self._calendar = calendar or ChinaTradingCalendar()
        self._freeze_observations = freeze_observations
        self._prepare_signals = prepare_signals
        self._outcome_service = outcome_service
        self._trade_lifecycle = trade_lifecycle
        self._trade_store = trade_store
        self._frozen_targets: set[date] = set()
        self._outcome_backfilled_dates: set[date] = set()

    def __call__(self) -> dict[str, Any]:
        """Build the snapshot appropriate for the current market phase.

        Returns:
            Stage data containing observation, preview, or formal rows.
        """

        now = self._now()
        session_dates = resolve_auction_session_dates(self._calendar, now)
        phase = phase_for(now, calendar=self._calendar)
        view_mode = view_mode_for(now, session_dates)
        lifecycle_warnings: list[str] = []
        if self._trade_lifecycle is not None and phase in {
            AuctionMarketPhase.OPEN_EXECUTION,
            AuctionMarketPhase.EARLY_INTRADAY,
            AuctionMarketPhase.INTRADAY,
            AuctionMarketPhase.CLOSED,
        }:
            try:
                lifecycle_result = self._trade_lifecycle.refresh(now)
            except Exception as error:
                lifecycle_warnings.append(f"模拟交易生命周期暂不可用: {error}")
            else:
                lifecycle_warnings.extend(lifecycle_result.warnings)

        local_date = now.astimezone(SHANGHAI_TZ).date()
        if (
            phase is AuctionMarketPhase.CLOSED
            and self._outcome_service is not None
            and local_date not in self._outcome_backfilled_dates
        ):
            self._outcome_service.backfill(local_date)
            self._outcome_backfilled_dates.add(local_date)

        if self._observation_store is not None:
            if (
                phase is AuctionMarketPhase.CLOSED
                and view_mode is AuctionViewMode.OBSERVATION
                and now.astimezone(SHANGHAI_TZ).timetz().replace(tzinfo=None)
                >= time(15, 0)
            ):
                snapshot = self._build_closed_snapshot(
                    session_dates=session_dates,
                    observations=self._load_observations(session_dates),
                )
                snapshot["warnings"] = list(
                    dict.fromkeys([*snapshot["warnings"], *lifecycle_warnings])
                )
                return snapshot
            if view_mode in {AuctionViewMode.OBSERVATION, AuctionViewMode.PREVIEW}:
                observations = self._load_observations(session_dates)
                snapshot = self._build_observation_snapshot(
                    phase=phase,
                    view_mode=view_mode,
                    session_dates=session_dates,
                    observations=observations,
                    with_quotes=True,
                )
                snapshot["warnings"] = list(
                    dict.fromkeys([*snapshot["warnings"], *lifecycle_warnings])
                )
                return snapshot

            if phase is AuctionMarketPhase.AUCTION_FINAL:
                self._freeze_formal_signals_if_needed(session_dates)

        signals = self._store.list_signals(
            trade_date=session_dates.target_trade_date,
            strategy_version=self._strategy_version,
        )
        snapshot = self._build_formal_snapshot(
            phase=phase,
            target_trade_date=session_dates.target_trade_date,
            signals=signals,
            now=now,
        )
        snapshot["warnings"] = list(
            dict.fromkeys([*snapshot["warnings"], *lifecycle_warnings])
        )
        return snapshot

    def _build_closed_snapshot(
        self,
        *,
        session_dates: AuctionSessionDates,
        observations: Sequence[AuctionObservation],
    ) -> dict[str, Any]:
        signals = self._store.list_signals(
            trade_date=session_dates.source_trade_date,
            strategy_version=self._strategy_version,
        )
        quotes: dict[str, Quote] = {}
        warnings: list[str] = []
        symbols_by_qualified = {}
        for signal in signals:
            symbol = normalize_symbol(f"{signal.code}.{signal.exchange}")
            symbols_by_qualified[symbol.qualified] = symbol
        for observation in observations:
            symbol = normalize_symbol(observation.candidate.qualified_symbol)
            symbols_by_qualified[symbol.qualified] = symbol
        if symbols_by_qualified:
            try:
                quote_result = self._quotes.fetch_quotes(
                    list(symbols_by_qualified.values())
                )
            except ProviderError as error:
                warnings.append(f"收盘复盘行情暂不可用: {error}")
            else:
                quotes = quote_result.data
                warnings.extend(quote_result.warnings)
        review_rows = []
        for signal in signals:
            events = self._store.list_execution_events(signal.id)
            latest = events[-1] if events else None
            trade = (
                self._trade_store.get_for_signal(signal.id)
                if self._trade_store is not None
                else None
            )
            quote = quotes.get(f"{signal.code}.{signal.exchange}")
            review_rows.append(
                {
                    "signal": signal.model_dump(mode="json"),
                    "execution_state": latest.state.value if latest else None,
                    "execution_reason": latest.reason if latest else None,
                    "quote": _quote_payload(quote),
                    "trade": trade.model_dump(mode="json") if trade else None,
                }
            )
        trades = (
            self._trade_store.list_trades(self._strategy_version, limit=200)
            if self._trade_store is not None
            else []
        )
        return {
            "strategy_version": self._strategy_version,
            "phase": AuctionMarketPhase.CLOSED.value,
            "view_mode": "review",
            "target_trade_date": session_dates.target_trade_date.isoformat(),
            "review_trade_date": session_dates.source_trade_date.isoformat(),
            "review_rows": review_rows,
            "trade_rows": [trade.model_dump(mode="json") for trade in trades],
            "observation_rows": [
                {
                    "observation": observation.model_dump(mode="json"),
                    "quote": _quote_payload(
                        quotes.get(observation.candidate.qualified_symbol)
                    ),
                }
                for observation in observations
            ],
            "rows": [],
            "warnings": list(dict.fromkeys(warnings)),
        }

    def _load_observations(
        self,
        session_dates: AuctionSessionDates,
    ) -> list[AuctionObservation]:
        if self._observation_store is None:
            return []
        existing = self._observation_store.list_for_date(
            session_dates.target_trade_date,
            self._strategy_version,
        )
        if existing:
            observations = existing
        elif self._observation_service is not None:
            observations = self._observation_service.ensure(
                session_dates.target_trade_date,
                session_dates.source_trade_date,
            )
        else:
            observations = []
        return [
            observation
            for observation in observations
            if is_main_board_candidate(
                observation.candidate.qualified_symbol,
                name=observation.candidate.name,
            )
        ]

    def _freeze_formal_signals_if_needed(
        self,
        session_dates: AuctionSessionDates,
    ) -> None:
        if session_dates.target_trade_date in self._frozen_targets:
            return
        existing = self._store.list_signals(
            trade_date=session_dates.target_trade_date,
            strategy_version=self._strategy_version,
        )
        if existing:
            self._frozen_targets.add(session_dates.target_trade_date)
            return
        observations = self._load_observations(session_dates)
        if self._freeze_observations is not None:
            self._freeze_observations(session_dates, observations)
            self._frozen_targets.add(session_dates.target_trade_date)
        elif self._prepare_signals is not None:
            self._prepare_signals()
            self._frozen_targets.add(session_dates.target_trade_date)

    def _build_observation_snapshot(
        self,
        *,
        phase: AuctionMarketPhase,
        view_mode: AuctionViewMode,
        session_dates: AuctionSessionDates,
        observations: Sequence[AuctionObservation],
        with_quotes: bool,
    ) -> dict[str, Any]:
        quotes: dict[str, Any] = {}
        warnings: list[str] = []
        if with_quotes and observations:
            symbols = [
                normalize_symbol(
                    f"{observation.candidate.code}.{observation.candidate.exchange}"
                )
                for observation in observations
            ]
            try:
                quote_result = self._quotes.fetch_quotes(symbols)
            except ProviderError as error:
                warnings.append(f"竞价预览行情暂不可用: {error}")
            else:
                quotes = quote_result.data
                warnings.extend(quote_result.warnings)
        return {
            "strategy_version": self._strategy_version,
            "phase": phase.value,
            "view_mode": view_mode.value,
            "target_trade_date": session_dates.target_trade_date.isoformat(),
            "observation_rows": [
                {
                    "observation": observation.model_dump(mode="json"),
                    "quote": _quote_payload(
                        quotes.get(observation.candidate.qualified_symbol)
                    ),
                }
                for observation in observations
            ],
            "rows": [],
            "warnings": list(dict.fromkeys(warnings)),
        }

    def _build_formal_snapshot(
        self,
        *,
        phase: AuctionMarketPhase,
        target_trade_date: date,
        signals: Sequence[AuctionSignal],
        now: datetime,
    ) -> dict[str, Any]:
        if not signals:
            return {
                "strategy_version": self._strategy_version,
                "phase": phase.value,
                "view_mode": AuctionViewMode.FORMAL.value,
                "target_trade_date": target_trade_date.isoformat(),
                "observation_rows": [],
                "rows": [],
                "warnings": [],
            }

        symbols = [
            normalize_symbol(f"{signal.code}.{signal.exchange}") for signal in signals
        ]
        quote_result = self._quotes.fetch_quotes(symbols)
        rows: list[dict[str, Any]] = []
        warnings = list(quote_result.warnings)
        for signal, symbol in zip(signals, symbols, strict=True):
            existing = self._store.list_execution_events(signal.id)
            latest = existing[-1] if existing else None
            trade = (
                self._trade_store.get_for_signal(signal.id)
                if self._trade_store is not None
                else None
            )
            decision: AuctionExecutionDecision | None = None
            quote = quote_result.data.get(symbol.qualified)

            if phase is AuctionMarketPhase.OPEN_EXECUTION:
                prints = []
                if signal.formal_state is AuctionFormalState.TRIGGERED:
                    try:
                        trade_result = self._transactions.fetch_transactions(
                            symbol,
                            target_trade_date,
                        )
                    except ProviderError as error:
                        warnings.append(f"{symbol.qualified} 逐笔成交暂不可用: {error}")
                    else:
                        prints = trade_result.data
                        warnings.extend(trade_result.warnings)
                decision = evaluate_execution(
                    signal,
                    quote,
                    prints,
                    now=now,
                    freshness_seconds=BASE_INTERVALS[phase],
                )
                if latest is not None and latest.state is AuctionExecutionState.CANCEL:
                    decision = AuctionExecutionDecision(
                        state=latest.state,
                        source_timestamp=latest.source_timestamp,
                        reference_price=latest.reference_price,
                        reason=latest.reason,
                        payload=latest.payload,
                    )
                if latest is None or latest.state is not decision.state:
                    latest = self._store.append_execution_event(
                        AuctionExecutionEvent(
                            id=self._id_factory(),
                            signal_id=signal.id,
                            state=decision.state,
                            source_timestamp=decision.source_timestamp,
                            reference_price=decision.reference_price,
                            reason=decision.reason,
                            payload=decision.payload,
                            created_at=now,
                        )
                    )

            rows.append(
                {
                    "signal": signal.model_dump(mode="json"),
                    "execution_state": (
                        (decision.state if decision is not None else latest.state).value
                        if decision is not None or latest is not None
                        else None
                    ),
                    "execution_reason": (
                        decision.reason
                        if decision is not None
                        else latest.reason if latest is not None else None
                    ),
                    "quote": _quote_payload(quote),
                    "trade": trade.model_dump(mode="json") if trade else None,
                }
            )
        return {
            "strategy_version": self._strategy_version,
            "phase": phase.value,
            "view_mode": AuctionViewMode.FORMAL.value,
            "target_trade_date": target_trade_date.isoformat(),
            "observation_rows": [],
            "rows": rows,
            "warnings": list(dict.fromkeys(warnings)),
        }


class AuctionRuntime:
    """Own the latest auction snapshot and background refresh loop."""

    def __init__(
        self,
        *,
        refresh: Callable[[], dict[str, Any]],
        now: Callable[[], datetime] | None = None,
        cadence: AdaptiveAuctionCadence | None = None,
        calendar: ChinaTradingCalendar | None = None,
        close: Callable[[], None] | None = None,
    ) -> None:
        """Initialize the runtime without starting its background thread.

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
        """Refresh once, preserving the last valid data on provider failure.

        Returns:
            The newly published success or degraded snapshot.
        """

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


def create_auction_runtime(
    *,
    database_path: str | Path,
    strategy_version: str,
    candidate_limit: int = 80,
) -> AuctionRuntime:
    """Create the production auction runtime and its provider graph.

    Args:
        database_path: SQLite database location.
        strategy_version: Strategy identifier stored with observations and signals.
        candidate_limit: Maximum candidate universe size, capped at eighty.

    Returns:
        A configured runtime that has not yet started its background thread.
    """

    from novae_api.providers.astock.auction import AuctionQuoteProvider
    from novae_api.providers.astock.cninfo import CninfoProvider
    from novae_api.providers.astock.eastmoney import (
        EastmoneyClient,
        EastmoneyMarketProvider,
    )
    from novae_api.providers.astock.eastmoney_signals import (
        EastmoneyRiskSnapshotProvider,
        EastmoneySignalSnapshotProvider,
    )
    from novae_api.providers.astock.limit_pool import EastmoneyLimitPoolProvider
    from novae_api.providers.astock.history import (
        AStockHistoryRouter,
        BaiduKlineProvider,
        MootdxKlineProvider,
        MootdxMinuteKlineProvider,
    )
    from novae_api.providers.astock.router import (
        AStockMarketRouter,
        AStockSignalRouter,
    )
    from novae_api.providers.astock.sina import SinaMarketProvider
    from novae_api.providers.astock.sina_signals import SinaSignalSnapshotProvider
    from novae_api.providers.astock.ths import ThsProvider
    from novae_api.services.announcement_content import (
        AnnouncementContentService,
        AnnouncementService,
    )
    from novae_api.services.auction_observation import AuctionObservationService
    from novae_api.services.auction_outcome import AuctionOutcomeService
    from novae_api.services.auction_pipeline import AuctionSignalPipeline
    from novae_api.services.auction_signal import AuctionSignalService
    from novae_api.services.auction_trade_lifecycle import AuctionTradeLifecycle
    from novae_api.services.auction_universe import AuctionUniverseService
    from novae_api.services.radar_enrichment import (
        AStockAnnouncementRiskEnrichmentProvider,
        AStockRadarRiskEnrichmentProvider,
    )
    from novae_api.services.trading_calendar import ChinaTradingCalendar
    from novae_api.storage.auction_observations import AuctionObservationStore
    from novae_api.storage.auction_trades import AuctionTradeStore

    database = Database(database_path)
    database.initialize()
    store = AuctionSignalStore(database)
    observation_store = AuctionObservationStore(database)
    trade_store = AuctionTradeStore(database)
    eastmoney_client = EastmoneyClient()
    tencent = TencentQuoteProvider()
    ths = ThsProvider()
    transactions = MootdxQuoteProvider()
    quote_router = AStockRouter(
        primary_quote_providers=[tencent, MootdxQuoteProvider()],
        eastmoney=None,
    )
    history_router = AStockHistoryRouter(
        [MootdxKlineProvider(), BaiduKlineProvider()],
        ttl_seconds=600,
    )
    eastmoney_market = EastmoneyMarketProvider(client=eastmoney_client)
    market = AStockMarketRouter(
        board_providers=[eastmoney_market, SinaMarketProvider()],
        sentiment_provider=eastmoney_market,
    )
    signal_router = AStockSignalRouter(
        providers=[
            EastmoneySignalSnapshotProvider(client=eastmoney_client),
            SinaSignalSnapshotProvider(),
        ]
    )
    announcements = AnnouncementService(
        provider=CninfoProvider(),
        content=AnnouncementContentService(
            cache_dir=database.path.parent / "announcements"
        ),
    )
    risks = AStockRadarRiskEnrichmentProvider(
        snapshots=EastmoneyRiskSnapshotProvider(client=eastmoney_client),
        announcements=AStockAnnouncementRiskEnrichmentProvider(
            announcements=announcements,
            max_full_text=30,
        ),
        signals=None,
    )
    universe = AuctionUniverseService(
        pool_provider=EastmoneyLimitPoolProvider(client=eastmoney_client),
        hot_reason_provider=ths,
        candidate_limit=min(candidate_limit, 80),
    )
    pipeline = AuctionSignalPipeline(
        store=store,
        universe=universe,
        final_quotes=AuctionQuoteProvider(
            quote_providers=[tencent, MootdxQuoteProvider()]
        ),
        market=market,
        signals=signal_router,
        risks=risks,
        signal_service=AuctionSignalService(
            store=store,
            strategy_version=strategy_version,
        ),
        strategy_version=strategy_version,
    )
    calendar = ChinaTradingCalendar()
    observation_service = AuctionObservationService(
        store=observation_store,
        universe=universe,
        market=market,
        signals=signal_router,
        risks=risks,
        strategy_version=strategy_version,
    )

    def freeze_observations(
        session_dates: AuctionSessionDates,
        observations: Sequence[AuctionObservation],
    ) -> None:
        pipeline.freeze(
            trade_date=session_dates.target_trade_date,
            previous_trade_date=session_dates.source_trade_date,
            prior_trade_date=session_dates.prior_source_trade_date,
            candidates=[observation.candidate for observation in observations],
        )

    def close() -> None:
        for resource in (tencent, ths, announcements, eastmoney_client):
            try:
                resource.close()
            except Exception:
                continue

    refresher = AuctionExecutionRefresher(
        store=store,
        observation_store=observation_store,
        observation_service=observation_service,
        quote_provider=quote_router,
        transaction_provider=transactions,
        strategy_version=strategy_version,
        calendar=calendar,
        id_factory=lambda: uuid4().hex,
        freeze_observations=freeze_observations,
        outcome_service=AuctionOutcomeService(
            store=store,
            history=history_router,
        ),
        trade_lifecycle=AuctionTradeLifecycle(
            signal_store=store,
            trade_store=trade_store,
            quote_provider=quote_router,
            history_provider=history_router,
            minute_provider=MootdxMinuteKlineProvider(),
            calendar=calendar,
            strategy_version=strategy_version,
        ),
        trade_store=trade_store,
    )
    return AuctionRuntime(refresh=refresher, calendar=calendar, close=close)
