from datetime import datetime, timezone
import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ValidationError

from novae_api.config import Settings, get_settings
from novae_api.models.collector import CollectorBatch, CollectorDataset, CollectorPlan
from novae_api.models.quant_strategy import STRATEGY_VERSION
from novae_api.services.collector_plan import CollectorPlanService
from novae_api.services.security_master import SecurityMasterService
from novae_api.services.quant_data import QuantDataService
from novae_api.services.realtime_feed import RealtimeFeed
from novae_api.security.collector_signatures import (
    CollectorAuthenticationError,
    CollectorReplayError,
    verify_collector_request,
)
from novae_api.storage.collector_batches import (
    CollectorBatchConflict,
    CollectorBatchStore,
)
from novae_api.storage.database import Database
from novae_api.storage.security_master import IncompleteCatalogError, SecurityMasterStore


router = APIRouter(tags=["collector"])
_BATCH_ID = re.compile(r"^[a-f0-9-]{16,64}$")


def _batch_id_from_body(body: bytes) -> str:
    try:
        value = json.loads(body).get("batchId")
    except (AttributeError, json.JSONDecodeError, UnicodeDecodeError):
        return ""
    text = str(value or "")
    return text if _BATCH_ID.fullmatch(text) else ""


def _collector_error(
    request: Request, code: str, *, batch_id: str = ""
) -> dict[str, str]:
    return {
        "code": code,
        "collectorId": request.headers.get("X-NOVAE-Collector-Id", ""),
        "batchId": batch_id,
    }


def get_collector_settings(request: Request) -> Settings:
    settings = getattr(request.app.state, "collector_settings", None)
    return settings if settings is not None else get_settings()


def get_collector_store(request: Request) -> CollectorBatchStore:
    store = getattr(request.app.state, "collector_batch_store", None)
    if store is None:
        settings = get_collector_settings(request)
        database = Database(settings.database_path)
        database.initialize()
        store = CollectorBatchStore(database)
        request.app.state.collector_batch_store = store
    return store


def utc_now(request: Request) -> datetime:
    clock = getattr(request.app.state, "utc_now", None)
    return clock() if clock is not None else datetime.now(timezone.utc)


def get_security_master_service(
    request: Request, store: CollectorBatchStore
) -> SecurityMasterService:
    service = getattr(request.app.state, "security_master_service", None)
    if service is None:
        service = SecurityMasterService(SecurityMasterStore(store.database), store)
        request.app.state.security_master_service = service
    return service


def get_realtime_feed(
    request: Request, store: CollectorBatchStore
) -> RealtimeFeed:
    feed = getattr(request.app.state, "realtime_feed", None)
    if feed is None:
        feed = RealtimeFeed(
            store.database,
            runtime=getattr(request.app.state, "quant_runtime", None),
            data=QuantDataService(store),
            batch_store=store,
        )
        request.app.state.realtime_feed = feed
    return feed


def get_collector_plan_service(
    request: Request, store: CollectorBatchStore
) -> CollectorPlanService:
    service = getattr(request.app.state, "collector_plan_service", None)
    if service is None:
        settings = get_collector_settings(request)
        service = CollectorPlanService(
            store.database,
            strategy_version=getattr(
                settings, "quant_strategy_version", STRATEGY_VERSION
            ),
        )
        request.app.state.collector_plan_service = service
    return service


def collector_secret(settings: Settings) -> str:
    if settings.collector_hmac_secret is not None:
        secret = settings.collector_hmac_secret.get_secret_value().strip()
        if secret:
            return secret
    if settings.collector_hmac_secret_file is not None:
        secret = settings.collector_hmac_secret_file.read_text(encoding="utf-8").strip()
        if secret:
            return secret
    raise RuntimeError("collector secret is not configured")


def _verify_signed_request(
    request: Request,
    store: CollectorBatchStore,
    settings: Settings,
    body: bytes,
    *,
    batch_id: str = "",
) -> str:
    try:
        header_collector_id = verify_collector_request(
            request.headers,
            body,
            secret=collector_secret(settings),
            nonce_store=store,
            now=utc_now(request),
            clock_skew_seconds=settings.collector_clock_skew_seconds,
        )
    except CollectorReplayError as error:
        raise HTTPException(
            status_code=409,
            detail=_collector_error(
                request, "collector_request_replayed", batch_id=batch_id
            ),
        ) from error
    except (CollectorAuthenticationError, OSError, RuntimeError) as error:
        raise HTTPException(
            status_code=401,
            detail=_collector_error(request, "collector_authentication_failed"),
        ) from error
    if header_collector_id != settings.collector_id:
        raise HTTPException(
            status_code=401,
            detail=_collector_error(
                request, "collector_identity_mismatch", batch_id=batch_id
            ),
        )
    return header_collector_id


@router.get("/collector/plan", response_model=CollectorPlan)
def read_collector_plan(
    request: Request,
    store: CollectorBatchStore = Depends(get_collector_store),
) -> CollectorPlan:
    settings = get_collector_settings(request)
    if not settings.collector_enabled:
        raise HTTPException(
            status_code=503,
            detail=_collector_error(request, "collector_receiver_disabled"),
        )
    _verify_signed_request(request, store, settings, b"")
    return get_collector_plan_service(request, store).build()


@router.post("/collector/batches", status_code=status.HTTP_202_ACCEPTED)
async def ingest_collector_batch(
    request: Request,
    store: CollectorBatchStore = Depends(get_collector_store),
):
    settings = get_collector_settings(request)
    if not settings.collector_enabled:
        raise HTTPException(
            status_code=503,
            detail=_collector_error(request, "collector_receiver_disabled"),
        )

    body = await request.body()
    batch_id = _batch_id_from_body(body)
    header_collector_id = _verify_signed_request(
        request, store, settings, body, batch_id=batch_id
    )

    try:
        batch = CollectorBatch.model_validate_json(body)
    except ValidationError as error:
        raise HTTPException(
            status_code=422,
            detail=_collector_error(
                request,
                "invalid_collector_batch",
                batch_id=batch_id,
            ),
        ) from error

    if (
        header_collector_id != settings.collector_id
        or batch.collector_id != header_collector_id
    ):
        raise HTTPException(
            status_code=401,
            detail=_collector_error(
                request, "collector_identity_mismatch", batch_id=batch.batch_id
            ),
        )
    try:
        stored = store.insert_once(batch, payload_bytes=body)
    except CollectorBatchConflict as error:
        raise HTTPException(
            status_code=409,
            detail=_collector_error(
                request, "collector_batch_conflict", batch_id=batch.batch_id
            ),
        ) from error
    if stored.dataset is CollectorDataset.SECURITY_MASTER:
        try:
            get_security_master_service(request, store).accept(stored)
        except IncompleteCatalogError as error:
            raise HTTPException(
                status_code=422,
                detail=_collector_error(
                    request, "invalid_security_master_group", batch_id=batch.batch_id
                ),
            ) from error
    elif stored.dataset is CollectorDataset.REALTIME:
        get_realtime_feed(request, store).ingest_batch(stored)
    return {"accepted": True, "batchId": stored.batch_id}
