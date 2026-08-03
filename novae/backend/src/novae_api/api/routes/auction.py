from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from novae_api.api.routes.jobs import is_job_authorized
from novae_api.config import get_settings
from novae_api.services.auction_performance import AuctionPerformanceService
from novae_api.services.auction_runtime import (
    AuctionRuntime,
    AuctionRuntimeSnapshot,
    create_auction_runtime,
)
from novae_api.storage.auction_signals import AuctionSignalStore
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


def get_auction_performance_service(
    request: Request,
    store: AuctionSignalStore = Depends(get_auction_store),
) -> AuctionPerformanceService:
    service = getattr(request.app.state, "auction_performance_service", None)
    if service is None:
        service = AuctionPerformanceService(store)
        request.app.state.auction_performance_service = service
    return service


def _snapshot_response(snapshot: AuctionRuntimeSnapshot) -> dict:
    return {
        "data": snapshot.data,
        "updated_at": snapshot.updated_at,
        "phase": snapshot.phase.value,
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
):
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


@router.get("/radar/auction/{code}")
def read_auction_detail(
    code: str = Path(pattern=r"^\d{6}$"),
    strategy_version: str | None = Query(default=None, min_length=1, max_length=80),
    store: AuctionSignalStore = Depends(get_auction_store),
) -> dict:
    version = strategy_version or get_settings().auction_strategy_version
    signal = next(
        (
            item
            for item in store.list_signals(strategy_version=version)
            if item.code == code
        ),
        None,
    )
    if signal is None:
        raise HTTPException(status_code=404, detail="暂无该股票的竞价策略记录")
    return {
        "signal": signal,
        "execution_events": store.list_execution_events(signal.id),
        "outcome": store.get_outcome(signal.id),
    }
