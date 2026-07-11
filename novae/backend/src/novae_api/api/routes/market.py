from fastapi import APIRouter, Depends, Query, Request

from novae_api.models.market import MarketOverview
from novae_api.config import get_settings
from novae_api.providers.astock.eastmoney import (
    EastmoneyClient,
    EastmoneyMarketProvider,
    EastmoneyQuoteProvider,
)
from novae_api.providers.astock.mootdx import MootdxQuoteProvider
from novae_api.providers.astock.router import AStockRouter
from novae_api.providers.astock.tencent import TencentQuoteProvider
from novae_api.services.market_overview import MarketOverviewService
from novae_api.services.trading_calendar import ChinaTradingCalendar
from novae_api.storage.cache import CacheStore
from novae_api.storage.database import Database

router = APIRouter(tags=["market"])


def create_market_overview_service() -> MarketOverviewService:
    settings = get_settings()
    database = Database(settings.database_path)
    database.initialize()
    eastmoney_client = EastmoneyClient()
    quote_router = AStockRouter(
        primary_quote_providers=[TencentQuoteProvider(), MootdxQuoteProvider()],
        eastmoney=EastmoneyQuoteProvider(client=eastmoney_client),
    )
    return MarketOverviewService(
        quote_provider=quote_router,
        market_provider=EastmoneyMarketProvider(client=eastmoney_client),
        calendar=ChinaTradingCalendar(),
        persistent_cache=CacheStore(database),
    )


def get_market_overview_service(request: Request) -> MarketOverviewService:
    service = getattr(request.app.state, "market_overview_service", None)
    if service is None:
        service = create_market_overview_service()
        request.app.state.market_overview_service = service
    return service


@router.get("/market/overview", response_model=MarketOverview)
def read_market_overview(
    refresh: bool = Query(default=False),
    service: MarketOverviewService = Depends(get_market_overview_service),
) -> MarketOverview:
    return service.get_overview(force_refresh=refresh)
