from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ValidationError

from novae_api.config import Settings, get_settings
from novae_api.models.collector import CollectorBatch, CollectorDataset
from novae_api.services.security_master import SecurityMasterService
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


@router.post("/collector/batches", status_code=status.HTTP_202_ACCEPTED)
async def ingest_collector_batch(
    request: Request,
    store: CollectorBatchStore = Depends(get_collector_store),
):
    settings = get_collector_settings(request)
    if not settings.collector_enabled:
        raise HTTPException(status_code=503, detail="collector receiver is disabled")

    body = await request.body()
    try:
        secret = collector_secret(settings)
        header_collector_id = verify_collector_request(
            request.headers,
            body,
            secret=secret,
            nonce_store=store,
            now=utc_now(request),
            clock_skew_seconds=settings.collector_clock_skew_seconds,
        )
    except CollectorReplayError as error:
        raise HTTPException(status_code=409, detail="collector request replayed") from error
    except (CollectorAuthenticationError, OSError, RuntimeError) as error:
        raise HTTPException(status_code=401, detail="collector authentication failed") from error

    try:
        batch = CollectorBatch.model_validate_json(body)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail="invalid collector batch") from error

    if (
        header_collector_id != settings.collector_id
        or batch.collector_id != header_collector_id
    ):
        raise HTTPException(status_code=401, detail="collector identity mismatch")
    try:
        stored = store.insert_once(batch)
    except CollectorBatchConflict as error:
        raise HTTPException(status_code=409, detail="collector batch conflict") from error
    if stored.dataset is CollectorDataset.SECURITY_MASTER:
        try:
            get_security_master_service(request, store).accept(stored)
        except IncompleteCatalogError as error:
            raise HTTPException(
                status_code=422, detail="invalid security master group"
            ) from error
    return {"accepted": True, "batchId": stored.batch_id}
