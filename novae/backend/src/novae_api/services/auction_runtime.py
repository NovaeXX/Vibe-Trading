from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timezone
from enum import Enum
from threading import Event, RLock, Thread, current_thread
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from novae_api.models.auction import (
    AuctionExecutionEvent,
    AuctionExecutionState,
    AuctionFormalState,
    AuctionObservation,
    AuctionSignal,
)
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.astock.mootdx import MootdxQuoteProvider
from novae_api.providers.astock.router import AStockRouter
from novae_api.providers.astock.tencent import TencentQuoteProvider
from novae_api.providers.base import ProviderError
from novae_api.services.auction_execution import (
    AuctionExecutionDecision,
    evaluate_execution,
)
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


def phase_for(
    moment: datetime,
    *,
    calendar: ChinaTradingCalendar | None = None,
) -> AuctionMarketPhase:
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
    """Map session time to the user-facing auction view, independently of cadence."""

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
    def __init__(self) -> None:
        self._failure_count = 0
        self._success_count = 0
        self._backoff_index = 0

    @property
    def backoff_seconds(self) -> float:
        return BACKOFF_STEPS[self._backoff_index]

    @property
    def degraded(self) -> bool:
        return self._failure_count >= 3 or self._backoff_index > 0

    def interval_for(self, phase: AuctionMarketPhase) -> float:
        return max(BASE_INTERVALS[phase], self.backoff_seconds)

    def record_failure(self) -> float:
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
    def __init__(
        self,
        *,
        store: AuctionSignalStore,
        observation_store: AuctionObservationStore | None = None,
        observation_service=None,
        quote_provider,
        transaction_provider,
        strategy_version: str,
        now: Callable[[], datetime] | None = None,
        id_factory: Callable[[], str],
        calendar: ChinaTradingCalendar | None = None,
        freeze_observations: Callable[
            [AuctionSessionDates, Sequence[AuctionObservation]], object
        ]
        | None = None,
        prepare_signals: Callable[[], object] | None = None,
    ) -> None:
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
        self._frozen_targets: set = set()

    def __call__(self) -> dict[str, Any]:
        now = self._now()
        session_dates = resolve_auction_session_dates(self._calendar, now)
        phase = phase_for(now, calendar=self._calendar)
        view_mode = view_mode_for(now, session_dates)

        if self._observation_store is not None:
            if view_mode in {AuctionViewMode.OBSERVATION, AuctionViewMode.PREVIEW}:
                observations = self._load_observations(session_dates)
                return self._build_observation_snapshot(
                    phase=phase,
                    view_mode=view_mode,
                    session_dates=session_dates,
                    observations=observations,
                    with_quotes=view_mode is AuctionViewMode.PREVIEW,
                )

            if phase is AuctionMarketPhase.AUCTION_FINAL:
                self._freeze_formal_signals_if_needed(session_dates)

        signals = self._store.list_signals(
            trade_date=session_dates.target_trade_date,
            strategy_version=self._strategy_version,
        )
        return self._build_formal_snapshot(
            phase=phase,
            target_trade_date=session_dates.target_trade_date,
            signals=signals,
            now=now,
        )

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
        if existing or self._observation_service is None:
            return existing
        return self._observation_service.ensure(
            session_dates.target_trade_date,
            session_dates.source_trade_date,
        )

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
                    "quote": (
                        quotes[observation.candidate.qualified_symbol].model_dump(
                            mode="json"
                        )
                        if observation.candidate.qualified_symbol in quotes
                        else None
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
        target_trade_date,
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
            normalize_symbol(f"{signal.code}.{signal.exchange}")
            for signal in signals
        ]
        quote_result = self._quotes.fetch_quotes(symbols)
        rows: list[dict[str, Any]] = []
        warnings = list(quote_result.warnings)
        for signal, symbol in zip(signals, symbols, strict=True):
            existing = self._store.list_execution_events(signal.id)
            latest = existing[-1] if existing else None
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
                        else latest.reason
                        if latest is not None
                        else None
                    ),
                    "quote": quote.model_dump(mode="json") if quote is not None else None,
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
    def __init__(
        self,
        *,
        refresh: Callable[[], dict[str, Any]],
        now: Callable[[], datetime] | None = None,
        cadence: AdaptiveAuctionCadence | None = None,
        calendar: ChinaTradingCalendar | None = None,
        close: Callable[[], None] | None = None,
    ) -> None:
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
        return self._thread is not None and self._thread.is_alive()

    def snapshot(self) -> AuctionRuntimeSnapshot:
        with self._lock:
            return self._snapshot

    def refresh_once(self) -> AuctionRuntimeSnapshot:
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
    database_path,
    strategy_version: str,
    candidate_limit: int = 80,
) -> AuctionRuntime:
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
    from novae_api.services.auction_pipeline import AuctionSignalPipeline
    from novae_api.services.auction_observation import AuctionObservationService
    from novae_api.services.auction_signal import AuctionSignalService
    from novae_api.services.auction_universe import AuctionUniverseService
    from novae_api.services.radar_enrichment import (
        AStockAnnouncementRiskEnrichmentProvider,
        AStockRadarRiskEnrichmentProvider,
    )
    from novae_api.services.trading_calendar import ChinaTradingCalendar
    from novae_api.storage.auction_observations import AuctionObservationStore

    database = Database(database_path)
    database.initialize()
    store = AuctionSignalStore(database)
    observation_store = AuctionObservationStore(database)
    eastmoney_client = EastmoneyClient()
    tencent = TencentQuoteProvider()
    ths = ThsProvider()
    transactions = MootdxQuoteProvider()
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
        quote_provider=AStockRouter(
            primary_quote_providers=[
                TencentQuoteProvider(),
                MootdxQuoteProvider(),
            ],
            eastmoney=None,
        ),
        transaction_provider=transactions,
        strategy_version=strategy_version,
        calendar=calendar,
        id_factory=lambda: uuid4().hex,
        freeze_observations=freeze_observations,
    )
    return AuctionRuntime(refresh=refresher, calendar=calendar, close=close)
