from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Protocol
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

from novae_api.models.auction import (
    AuctionExecutionEvent,
    AuctionExecutionState,
    AuctionFormalState,
    AuctionObservation,
    AuctionSignal,
    AuctionSimulatedTrade,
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
    TERMINAL_EXECUTION_STATES,
    evaluate_auction_order,
    evaluate_current_execution,
)
from novae_api.services.auction_mark_freshness import sanitize_auction_trade_mark
from novae_api.services.auction_runtime_loop import (
    AdaptiveAuctionCadence,
    AuctionMarketPhase,
    AuctionRuntime,
    AuctionRuntimeSnapshot,
    BASE_INTERVALS,
    phase_for,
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
COMPATIBLE_OBSERVATION_VERSIONS = {
    "auction-board-v1.5.0": "auction-board-v1.4.0",
}


class AuctionViewMode(str, Enum):
    OBSERVATION = "observation"
    PREVIEW = "preview"
    FORMAL = "formal"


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


def view_mode_for(
    moment: datetime,
    session_dates: AuctionSessionDates,
) -> AuctionViewMode:
    """Map session time to the user-facing view independently of cadence."""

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
        """Initialize the stage-aware snapshot builder and its data providers."""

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
        """Build the snapshot appropriate for the current market phase."""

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
            ):
                snapshot = self._build_closed_snapshot(
                    session_dates=session_dates,
                    observations=self._load_observations(session_dates),
                    now=now,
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
                    now=now,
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
        if self._trade_lifecycle is not None and self._trade_store is not None and any(
            row.get("execution_state") == AuctionExecutionState.ALLOW.value
            and row.get("trade") is None
            for row in snapshot["rows"]
        ):
            try:
                lifecycle_result = self._trade_lifecycle.refresh(now)
            except Exception as error:
                lifecycle_warnings.append(f"模拟交易同步暂不可用: {error}")
            else:
                lifecycle_warnings.extend(lifecycle_result.warnings)
                open_trades = {
                    trade.signal_id: sanitize_auction_trade_mark(
                        trade,
                        as_of=now,
                        calendar=self._calendar,
                    )
                    for trade in self._trade_store.list_open()
                }
                snapshot["trade_rows"] = [
                    trade.model_dump(mode="json") for trade in open_trades.values()
                ]
                for row in snapshot["rows"]:
                    trade = open_trades.get(row["signal"]["id"])
                    if trade is not None:
                        row["trade"] = trade.model_dump(mode="json")
        snapshot["warnings"] = list(
            dict.fromkeys([*snapshot["warnings"], *lifecycle_warnings])
        )
        return snapshot

    def _build_closed_snapshot(
        self,
        *,
        session_dates: AuctionSessionDates,
        observations: Sequence[AuctionObservation],
        now: datetime,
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
                    "trade": self._trade_payload(trade, now),
                }
            )
        trades = (
            self._trade_store.list_trades(limit=200)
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
            "trade_rows": [self._trade_payload(trade, now) for trade in trades],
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
        else:
            compatible_version = COMPATIBLE_OBSERVATION_VERSIONS.get(
                self._strategy_version
            )
            compatible = (
                self._observation_store.list_for_date(
                    session_dates.target_trade_date,
                    compatible_version,
                )
                if compatible_version is not None
                else []
            )
            observations = self._clone_compatible_observations(compatible)
        if not observations and self._observation_service is not None:
            observations = self._observation_service.ensure(
                session_dates.target_trade_date,
                session_dates.source_trade_date,
            )
        return [
            observation
            for observation in observations
            if is_main_board_candidate(
                observation.candidate.qualified_symbol,
                name=observation.candidate.name,
            )
        ]

    def _clone_compatible_observations(
        self,
        observations: Sequence[AuctionObservation],
    ) -> list[AuctionObservation]:
        if self._observation_store is None or not observations:
            return []
        cloned = [
            observation.model_copy(
                update={
                    "id": str(
                        uuid5(
                            NAMESPACE_URL,
                            ":".join(
                                (
                                    "novae-auction-observation",
                                    self._strategy_version,
                                    observation.target_trade_date.isoformat(),
                                    observation.candidate.qualified_symbol,
                                )
                            ),
                        )
                    ),
                    "strategy_version": self._strategy_version,
                }
            )
            for observation in observations
        ]
        return self._observation_store.upsert_many(cloned)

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
        now: datetime,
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
            "trade_rows": self._open_trade_rows(now),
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
                "trade_rows": self._open_trade_rows(now),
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

            if phase is AuctionMarketPhase.AUCTION_FINAL and trade is None:
                decision = evaluate_auction_order(signal, now=now)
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
            elif phase in {
                AuctionMarketPhase.OPEN_EXECUTION,
                AuctionMarketPhase.EARLY_INTRADAY,
                AuctionMarketPhase.INTRADAY,
            } and trade is None:
                prints = []
                if (
                    phase is AuctionMarketPhase.OPEN_EXECUTION
                    and signal.formal_state is AuctionFormalState.TRIGGERED
                ):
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
                local_time = now.astimezone(SHANGHAI_TZ).timetz().replace(tzinfo=None)
                if phase is AuctionMarketPhase.INTRADAY and local_time >= time(14, 30):
                    decision = AuctionExecutionDecision(
                        state=AuctionExecutionState.WAIT,
                        source_timestamp=quote.timestamp if quote and quote.timestamp else now,
                        reference_price=quote.price if quote else None,
                        reason="已超过14:30新开仓窗口",
                        payload={"trigger_path": "intraday_cutoff"},
                    )
                else:
                    decision = evaluate_current_execution(
                        signal,
                        quote,
                        prints,
                        now=now,
                        freshness_seconds=BASE_INTERVALS[phase],
                        opening_window=phase is AuctionMarketPhase.OPEN_EXECUTION,
                        late_session=phase is AuctionMarketPhase.INTRADAY,
                    )
                if latest is not None and latest.state in TERMINAL_EXECUTION_STATES:
                    decision = AuctionExecutionDecision(
                        state=latest.state,
                        source_timestamp=latest.source_timestamp,
                        reference_price=latest.reference_price,
                        reason=latest.reason,
                        payload=latest.payload,
                    )
                if (
                    latest is None
                    or latest.state is not decision.state
                    or latest.reason != decision.reason
                ):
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
                    "trade": self._trade_payload(trade, now),
                }
            )
        return {
            "strategy_version": self._strategy_version,
            "phase": phase.value,
            "view_mode": AuctionViewMode.FORMAL.value,
            "target_trade_date": target_trade_date.isoformat(),
            "observation_rows": [],
            "trade_rows": self._open_trade_rows(now),
            "rows": rows,
            "warnings": list(dict.fromkeys(warnings)),
        }

    def _open_trade_rows(self, now: datetime) -> list[dict[str, Any]]:
        if self._trade_store is None:
            return []
        return [
            self._trade_payload(trade, now)
            for trade in self._trade_store.list_open()
        ]

    def _trade_payload(
        self,
        trade: AuctionSimulatedTrade | None,
        now: datetime,
    ) -> dict[str, Any] | None:
        if trade is None:
            return None
        return sanitize_auction_trade_mark(
            trade,
            as_of=now,
            calendar=self._calendar,
        ).model_dump(mode="json")


def create_auction_runtime(
    *,
    database_path: str | Path,
    strategy_version: str,
    candidate_limit: int = 80,
) -> AuctionRuntime:
    """Create the production auction runtime and its provider graph."""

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
        quotes=quote_router,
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
