from datetime import date, datetime, timedelta, timezone
from enum import Enum

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from novae_api.api.routes.jobs import is_job_authorized
from novae_api.config import get_settings
from novae_api.models.collector import CollectorDataset
from novae_api.models.quant_api import (
    QuantAccountSummary,
    QuantCandidateView,
    QuantDashboardResponse,
    QuantHealthResponse,
    QuantPerformanceView,
    QuantPhaseCommand,
    QuantPhaseResult,
    QuantSourceHealth,
    SimulationFillView,
    SimulationIntentView,
    SimulationPositionView,
)
from novae_api.models.quant_strategy import QuantCandidate
from novae_api.models.simulation import (
    FillSide,
    IntentState,
    default_simulation_config,
)
from novae_api.services.quant_performance import (
    QuantPerformanceService,
    QuantPerformanceSummary,
)
from novae_api.services.quant_runtime import QuantRuntime, RuntimeOperationBusy
from novae_api.services.realtime_feed import RealtimeFeed
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.database import Database
from novae_api.storage.quant_candidates import QuantCandidateStore
from novae_api.storage.security_master import SecurityMasterStore
from novae_api.storage.simulation import SimulationStore


router = APIRouter(tags=["quant"])


class QuantPhase(str, Enum):
    CLOSE = "close"
    OPEN = "open"
    DAY_END = "day-end"


class QuantDashboardService:
    """Compose the workspace exclusively from persisted local state."""

    def __init__(self, database: Database, *, strategy_version: str) -> None:
        self.database = database
        self.strategy_version = strategy_version
        self.ledger = SimulationStore(database)
        self.candidates = QuantCandidateStore(database)
        self.batches = CollectorBatchStore(database)
        self.master = SecurityMasterStore(database)
        self.ledger.seed_accounts(
            default_simulation_config().model_copy(
                update={"strategy_version": strategy_version}
            )
        )

    def _latest_candidates(self) -> list[QuantCandidate]:
        with self.database.connection() as connection:
            row = connection.execute(
                """
                SELECT signal_date FROM quant_candidate_runs
                WHERE strategy_version = ?
                ORDER BY signal_date DESC, created_at DESC LIMIT 1
                """,
                (self.strategy_version,),
            ).fetchone()
        if row is None:
            return []
        return self.candidates.candidates_for(
            date.fromisoformat(row["signal_date"]),
            strategy_version=self.strategy_version,
        ) or []

    def source_health(
        self, performance: QuantPerformanceSummary | None = None
    ) -> QuantSourceHealth:
        """Summarize persisted source state without provider calls."""
        latest_batches = [
            batch
            for dataset in CollectorDataset
            if dataset is not CollectorDataset.WENCAI
            if (batch := self.batches.latest(dataset)) is not None
        ]
        realtime = RealtimeFeed(self.database).health()
        master = self.master.current_or_none()
        plugin_last_batch_at = max(
            (batch.captured_at for batch in latest_batches), default=None
        )
        now = datetime.now(timezone.utc)
        plugin_recent = any(
            value is not None and abs(now - value) <= timedelta(minutes=5)
            for value in (plugin_last_batch_at, realtime.last_event_at)
        )
        fallback_active = bool(
            performance is not None and performance.fallback_coverage > 0
        )
        level2 = self.batches.latest(CollectorDataset.LEVEL2)
        level2_recent = bool(
            level2 is not None
            and abs(now - level2.captured_at) <= timedelta(minutes=5)
        )
        state = (
            "degraded"
            if realtime.rest_backfill_required or fallback_active
            else "healthy" if plugin_recent else "unavailable"
        )
        return QuantSourceHealth(
            state=state,
            plugin_last_batch_at=plugin_last_batch_at,
            ws_last_event_at=realtime.last_event_at,
            dropped_count=realtime.dropped_count,
            timestamp_regressions=realtime.timestamp_regressions,
            rest_backfill_required=realtime.rest_backfill_required,
            fallback_active=fallback_active,
            security_master_snapshot_id=master.snapshot_id if master else None,
            level2_state=(
                "available" if level2_recent
                else "stale" if level2 is not None
                else "unavailable"
            ),
            level2_last_batch_at=level2.captured_at if level2 else None,
        )

    def read(self) -> QuantDashboardResponse:
        accounts = self.ledger.list_accounts(strategy_version=self.strategy_version)
        intents = self.ledger.list_intents(strategy_version=self.strategy_version)
        fills = self.ledger.list_fills(strategy_version=self.strategy_version)
        positions = self.ledger.list_lots(strategy_version=self.strategy_version)
        performance = QuantPerformanceService(
            self.ledger, strategy_version=self.strategy_version
        ).summarize()
        return QuantDashboardResponse(
            strategy_version=self.strategy_version,
            accounts=[QuantAccountSummary.model_validate(item) for item in accounts],
            candidates=[
                QuantCandidateView.model_validate(item)
                for item in self._latest_candidates()
            ],
            buy_intents=[
                SimulationIntentView.model_validate(item)
                for item in intents if item.side is FillSide.BUY
            ],
            positions=[
                SimulationPositionView.model_validate(item) for item in positions
            ],
            pending_exits=[
                SimulationIntentView.model_validate(item)
                for item in intents
                if item.side is FillSide.SELL
                and item.state in {IntentState.PENDING, IntentState.DEFERRED_EXIT}
            ],
            trades=[
                SimulationFillView.model_validate(item) for item in fills[-100:]
            ],
            performance=QuantPerformanceView.model_validate(performance),
            source_health=self.source_health(performance),
            updated_at=datetime.now(timezone.utc),
        )


def get_quant_dashboard_service(request: Request) -> QuantDashboardService:
    service = getattr(request.app.state, "quant_dashboard_service", None)
    if service is not None:
        return service
    settings = get_settings()
    database = Database(settings.database_path)
    database.initialize()
    service = QuantDashboardService(
        database, strategy_version=settings.quant_strategy_version
    )
    request.app.state.quant_dashboard_service = service
    return service


def _require_version(service: QuantDashboardService, version: str | None) -> None:
    if version is not None and version != service.strategy_version:
        raise HTTPException(status_code=404, detail="未找到该量化策略版本")


@router.get("/quant", response_model=QuantDashboardResponse)
def read_quant_dashboard(
    strategy_version: str | None = Query(default=None, min_length=1, max_length=64),
    service: QuantDashboardService = Depends(get_quant_dashboard_service),
) -> QuantDashboardResponse:
    _require_version(service, strategy_version)
    try:
        return service.read()
    except LookupError as error:
        raise HTTPException(status_code=404, detail="未找到该量化策略版本") from error


@router.get("/quant/health", response_model=QuantHealthResponse)
def read_quant_health(
    service: QuantDashboardService = Depends(get_quant_dashboard_service),
) -> QuantHealthResponse:
    settings = get_settings()
    return QuantHealthResponse(
        strategy_version=service.strategy_version,
        runtime_enabled=settings.quant_runtime_enabled,
        source_health=service.source_health(),
        updated_at=datetime.now(timezone.utc),
    )


@router.post("/quant/run/{phase}", response_model=QuantPhaseResult)
async def run_quant_phase(
    phase: QuantPhase,
    command: QuantPhaseCommand,
    request: Request,
) -> QuantPhaseResult:
    if not await is_job_authorized(request):
        raise HTTPException(status_code=403, detail="需要所有者授权")
    runtime: QuantRuntime | None = getattr(request.app.state, "quant_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=409, detail="量化运行器尚未启用")
    operation = getattr(runtime, {
        QuantPhase.CLOSE: "run_close",
        QuantPhase.OPEN: "run_open",
        QuantPhase.DAY_END: "run_day_end",
    }[phase])
    try:
        return QuantPhaseResult.model_validate(operation(command.trade_date))
    except RuntimeOperationBusy as error:
        raise HTTPException(status_code=409, detail="该阶段正在运行") from error
