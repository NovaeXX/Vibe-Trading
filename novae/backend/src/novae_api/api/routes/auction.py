from copy import deepcopy
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from novae_api.api.routes.jobs import is_job_authorized
from novae_api.config import get_settings
from novae_api.models.auction import AuctionPerformance
from novae_api.services.auction_performance import AuctionPerformanceService
from novae_api.services.auction_runtime import (
    AuctionMarketPhase,
    AuctionRuntime,
    AuctionRuntimeSnapshot,
    create_auction_runtime,
)
from novae_api.storage.auction_observations import AuctionObservationStore
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.auction_trades import AuctionTradeStore
from novae_api.storage.database import Database

router = APIRouter(tags=["auction"])


def get_auction_runtime(request: Request) -> AuctionRuntime:
    runtime = getattr(request.app.state, "auction_runtime", None)
    if runtime is None:
        settings = get_settings()
        runtime = create_auction_runtime(
            database_path=settings.database_path,
            strategy_version=settings.auction_strategy_version,
            candidate_limit=settings.auction_candidate_limit,
        )
        request.app.state.auction_runtime = runtime
    return runtime


def get_auction_store(request: Request) -> AuctionSignalStore:
    store = getattr(request.app.state, "auction_signal_store", None)
    if store is None:
        database = Database(get_settings().database_path)
        database.initialize()
        store = AuctionSignalStore(database)
        request.app.state.auction_signal_store = store
    return store


def get_auction_observation_store(request: Request) -> AuctionObservationStore:
    store = getattr(request.app.state, "auction_observation_store", None)
    if store is None:
        database = Database(get_settings().database_path)
        database.initialize()
        store = AuctionObservationStore(database)
        request.app.state.auction_observation_store = store
    return store


def get_auction_trade_store(request: Request) -> AuctionTradeStore:
    store = getattr(request.app.state, "auction_trade_store", None)
    if store is None:
        database = Database(get_settings().database_path)
        database.initialize()
        store = AuctionTradeStore(database)
        request.app.state.auction_trade_store = store
    return store


def get_auction_performance_service(
    request: Request,
    store: AuctionSignalStore = Depends(get_auction_store),
    trade_store: AuctionTradeStore = Depends(get_auction_trade_store),
) -> AuctionPerformanceService:
    service = getattr(request.app.state, "auction_performance_service", None)
    if service is None:
        service = AuctionPerformanceService(store, trade_store)
        request.app.state.auction_performance_service = service
    return service


def _view_mode_for_phase(phase: AuctionMarketPhase) -> str:
    if phase is AuctionMarketPhase.CLOSED:
        return "observation"
    if phase is AuctionMarketPhase.AUCTION_PREVIEW:
        return "preview"
    return "formal"


def _empty_stage_data(
    *,
    phase: AuctionMarketPhase,
    strategy_version: str | None,
) -> dict[str, Any]:
    return {
        "strategy_version": strategy_version or get_settings().auction_strategy_version,
        "phase": phase.value,
        "view_mode": _view_mode_for_phase(phase),
        "target_trade_date": None,
        "review_trade_date": None,
        "review_rows": [],
        "trade_rows": [],
        "observation_rows": [],
        "rows": [],
        "warnings": [],
    }


def _snapshot_response(snapshot: AuctionRuntimeSnapshot) -> dict[str, Any]:
    phase = snapshot.phase.value
    data = deepcopy(snapshot.data)
    snapshot_phase = data.get("phase")
    if snapshot_phase not in {item.value for item in AuctionMarketPhase}:
        data = _empty_stage_data(
            phase=snapshot.phase,
            strategy_version=data.get("strategy_version"),
        )
    else:
        data["phase"] = phase
        data.setdefault("strategy_version", get_settings().auction_strategy_version)
        data.setdefault(
            "view_mode",
            _view_mode_for_phase(AuctionMarketPhase(snapshot_phase)),
        )
        data.setdefault("target_trade_date", None)
        data.setdefault("review_trade_date", None)
        data["review_rows"] = list(data.get("review_rows") or [])
        data["trade_rows"] = list(data.get("trade_rows") or [])
        data["observation_rows"] = list(data.get("observation_rows") or [])
        data["rows"] = list(data.get("rows") or [])
        data["warnings"] = list(data.get("warnings") or [])
        if snapshot_phase != phase:
            data["stale_from_phase"] = snapshot_phase
            data["warnings"].append(
                "跨阶段旧快照："
                f"当前阶段为 {phase}，数据来自 {snapshot_phase}；"
                "请结合 updated_at 判断时效。"
            )
            data["warnings"] = list(dict.fromkeys(data["warnings"]))
        else:
            data.pop("stale_from_phase", None)
    return {
        "data": data,
        "updated_at": snapshot.updated_at,
        "phase": phase,
        "recommended_poll_ms": max(
            1_000,
            round(snapshot.next_refresh_seconds * 1_000),
        ),
        "degraded": snapshot.degraded,
        "last_error": snapshot.last_error,
    }


@router.get("/radar/auction")
def read_auction(
    runtime: AuctionRuntime = Depends(get_auction_runtime),
) -> dict:
    return _snapshot_response(runtime.snapshot())


@router.get("/radar/auction/performance")
def read_auction_performance(
    strategy_version: str | None = Query(default=None, min_length=1, max_length=80),
    service: AuctionPerformanceService = Depends(get_auction_performance_service),
) -> AuctionPerformance:
    version = strategy_version or get_settings().auction_strategy_version
    return service.summarize(version)


@router.post("/radar/auction/refresh")
async def refresh_auction(
    request: Request,
    runtime: AuctionRuntime = Depends(get_auction_runtime),
) -> dict:
    if not await is_job_authorized(request):
        raise HTTPException(status_code=403, detail="需要授权后才能立即刷新竞价策略")
    return _snapshot_response(runtime.refresh_once())


@router.get("/radar/auction/observations/{code}")
def read_auction_observation_detail(
    code: str = Path(pattern=r"^\d{6}$"),
    strategy_version: str | None = Query(default=None, min_length=1, max_length=80),
    runtime: AuctionRuntime = Depends(get_auction_runtime),
    store: AuctionObservationStore = Depends(get_auction_observation_store),
) -> dict:
    snapshot = runtime.snapshot()
    data = snapshot.data
    version = (
        strategy_version
        or data.get("strategy_version")
        or get_settings().auction_strategy_version
    )
    target_trade_date = data.get("target_trade_date")
    observation = None
    if isinstance(target_trade_date, str):
        try:
            target_date = date.fromisoformat(target_trade_date)
        except ValueError:
            target_date = None
        if target_date is not None:
            observation = next(
                (
                    row
                    for row in store.list_for_date(target_date, version)
                    if row.candidate.code == code
                ),
                None,
            )
    if observation is None:
        observation = store.find_latest_for_code(code, version)
    if observation is None:
        raise HTTPException(status_code=404, detail="暂无该股票的竞价观察记录")
    return {"observation": observation}


@router.get("/radar/auction/{code}")
def read_auction_detail(
    code: str = Path(pattern=r"^\d{6}$"),
    strategy_version: str | None = Query(default=None, min_length=1, max_length=80),
    signal_id: str | None = Query(default=None, min_length=1, max_length=80),
    store: AuctionSignalStore = Depends(get_auction_store),
    trade_store: AuctionTradeStore = Depends(get_auction_trade_store),
) -> dict:
    version = strategy_version or get_settings().auction_strategy_version
    lookup_version = None if signal_id is not None else version
    signal = next(
        (
            item
            for item in store.list_signals(strategy_version=lookup_version)
            if item.code == code and (signal_id is None or item.id == signal_id)
        ),
        None,
    )
    if signal is None:
        raise HTTPException(status_code=404, detail="暂无该股票的竞价策略记录")
    trade = trade_store.get_for_signal(signal.id)
    return {
        "signal": signal,
        "execution_events": store.list_execution_events(signal.id),
        "outcome": store.get_outcome(signal.id),
        "simulated_trade": trade,
        "trade_events": trade_store.list_events(trade.id) if trade else [],
    }
