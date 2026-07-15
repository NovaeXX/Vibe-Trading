from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from novae_api.config import get_settings
from novae_api.models.global_observation import (
    GlobalObservationSnapshot,
    IndustryIndexDetail,
)
from novae_api.models.instruments import MarketCode
from novae_api.providers.astock.eastmoney import EastmoneyClient, EastmoneyQuoteProvider
from novae_api.providers.astock.mootdx import MootdxQuoteProvider
from novae_api.providers.astock.router import AStockRouter
from novae_api.providers.astock.tencent import TencentQuoteProvider
from novae_api.providers.global_market.equities import (
    AlpacaIexQuoteProvider,
    AStockGlobalQuoteProvider,
    JQuantsDailyQuoteProvider,
    UnavailableMarketQuoteProvider,
)
from novae_api.providers.global_market.macro import FredMacroProvider
from novae_api.services.global_observation import GlobalObservationService
from novae_api.services.industry_catalog import load_industry_catalog
from novae_api.storage.cache import CacheStore
from novae_api.storage.database import Database


router = APIRouter(tags=["global-observation"])
SERVICE_CREATION_LOCK = Lock()


def create_global_observation_service() -> GlobalObservationService:
    settings = get_settings()
    database = Database(settings.database_path)
    database.initialize()
    eastmoney_client = EastmoneyClient()
    a_stock_router = AStockRouter(
        primary_quote_providers=[TencentQuoteProvider(), MootdxQuoteProvider()],
        eastmoney=EastmoneyQuoteProvider(client=eastmoney_client),
    )
    timeout = settings.global_market_timeout_seconds
    return GlobalObservationService(
        catalog=load_industry_catalog(),
        macro_provider=FredMacroProvider(
            api_key=settings.fred_api_key,
            timeout=timeout,
        ),
        quote_providers={
            MarketCode.A: AStockGlobalQuoteProvider(router=a_stock_router),
            MarketCode.US: AlpacaIexQuoteProvider(
                api_key_id=settings.alpaca_api_key_id,
                api_secret_key=settings.alpaca_api_secret_key,
                timeout=timeout,
            ),
            MarketCode.KR: UnavailableMarketQuoteProvider(
                market=MarketCode.KR,
                source="kr_market",
                message="韩股尚未配置授权数据源",
            ),
            MarketCode.JP: JQuantsDailyQuoteProvider(
                api_key=settings.jquants_api_key,
                timeout=timeout,
            ),
        },
        persistent_cache=CacheStore(database),
    )


def get_global_observation_service(request: Request) -> GlobalObservationService:
    service = getattr(request.app.state, "global_observation_service", None)
    if service is None:
        with SERVICE_CREATION_LOCK:
            service = getattr(request.app.state, "global_observation_service", None)
            if service is None:
                service = create_global_observation_service()
                request.app.state.global_observation_service = service
    return service


@router.get("/global-observation", response_model=GlobalObservationSnapshot)
def read_global_observation(
    refresh: bool = Query(default=False),
    service: GlobalObservationService = Depends(get_global_observation_service),
) -> GlobalObservationSnapshot:
    return service.get_snapshot(force_refresh=refresh)


@router.get(
    "/global-observation/industries/{industry_id}",
    response_model=IndustryIndexDetail,
)
def read_global_observation_industry(
    industry_id: str,
    category: str | None = Query(default=None),
    refresh: bool = Query(default=False),
    service: GlobalObservationService = Depends(get_global_observation_service),
) -> IndustryIndexDetail:
    try:
        return service.get_industry(
            industry_id,
            category=category,
            force_refresh=refresh,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="未找到该产业指数",
        ) from exc
