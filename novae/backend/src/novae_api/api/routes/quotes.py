from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from novae_api.config import get_settings
from novae_api.models.common import MarketPhase
from novae_api.models.market import (
    KlineInterval,
    KlineSeries,
    LiveQuoteBatch,
    SparklineBatch,
)
from novae_api.providers.astock.history import (
    AStockHistoryRouter,
    BaiduKlineProvider,
    MootdxKlineProvider,
    MootdxMinuteKlineProvider,
)
from novae_api.providers.astock.eastmoney import (
    EastmoneyClient,
    EastmoneyQuoteProvider,
)
from novae_api.providers.astock.mootdx import MootdxQuoteProvider
from novae_api.providers.astock.router import AStockRouter
from novae_api.providers.astock.symbols import (
    Exchange,
    InstrumentKind,
    normalize_symbol,
)
from novae_api.providers.astock.tencent import TencentQuoteProvider
from novae_api.providers.base import ProviderError
from novae_api.services.kline_service import KlineService
from novae_api.services.live_quotes import LiveQuoteService
from novae_api.services.quant_data import QuantDataService
from novae_api.services.trading_calendar import ChinaTradingCalendar
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.database import Database
from novae_api.storage.kline_requests import KlineRequestStore

router = APIRouter(tags=["quotes"])


def get_plugin_first_data(request: Request) -> QuantDataService:
    data = getattr(request.app.state, "plugin_first_market_data", None)
    if data is None:
        database = Database(get_settings().database_path)
        database.initialize()
        eastmoney = EastmoneyClient()
        data = QuantDataService(
            CollectorBatchStore(database),
            fallback_quotes=AStockRouter(
                primary_quote_providers=[
                    TencentQuoteProvider(),
                    MootdxQuoteProvider(),
                ],
                eastmoney=EastmoneyQuoteProvider(client=eastmoney),
            ),
            fallback_history=AStockHistoryRouter(
                [MootdxKlineProvider(), BaiduKlineProvider()],
                ttl_seconds=600,
            ),
            fallback_minutes=MootdxMinuteKlineProvider(),
            kline_requests=KlineRequestStore(database),
        )
        request.app.state.plugin_first_market_data = data
    return data


class _PluginFirstQuoteProvider:
    name = "tonghuasun_plugin_first"

    def __init__(self, data: QuantDataService) -> None:
        self.data = data

    def fetch_quotes(self, symbols):
        return self.data.quotes(symbols, at=datetime.now(timezone.utc))


class _PluginFirstDailyProvider:
    def __init__(self, data: QuantDataService) -> None:
        self.data = data
        self.calendar = ChinaTradingCalendar()

    def fetch_daily(self, symbol, *, limit: int):
        moment = self.calendar.inspect(datetime.now(timezone.utc))
        end_date = (
            moment.previous_trade_date
            if moment.phase is MarketPhase.PRE_MARKET
            else moment.trade_date
        )
        return self.data.daily_bars(symbol, end_date=end_date, limit=limit)


class _PluginFirstMinuteProvider:
    name = "tonghuasun_plugin_first"

    def __init__(self, data: QuantDataService) -> None:
        self.data = data

    def fetch_many(self, symbols, *, limit: int):
        return self.data.minute_bars(
            symbols,
            at=datetime.now(timezone.utc),
            limit=limit,
        )


def get_live_quote_service(request: Request) -> LiveQuoteService:
    service = getattr(request.app.state, "live_quote_service", None)
    if service is None:
        service = LiveQuoteService(
            provider=_PluginFirstQuoteProvider(get_plugin_first_data(request)),
            ttl_seconds=30,
        )
        request.app.state.live_quote_service = service
    return service


def get_kline_service(request: Request) -> KlineService:
    service = getattr(request.app.state, "kline_service", None)
    if service is None:
        service = KlineService(
            minute_provider=_PluginFirstMinuteProvider(
                get_plugin_first_data(request)
            ),
            daily_provider=_PluginFirstDailyProvider(
                get_plugin_first_data(request)
            ),
            ttl_seconds=20,
        )
        request.app.state.kline_service = service
    return service


def parse_symbols(raw: str, *, maximum: int) -> list:
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        raise HTTPException(status_code=422, detail="至少需要一个股票代码")
    symbols = []
    try:
        for part in parts:
            symbol = normalize_symbol(part)
            if (
                symbol.exchange not in (Exchange.SHANGHAI, Exchange.SHENZHEN)
                or symbol.kind is not InstrumentKind.EQUITY
            ):
                raise ValueError(part)
            symbols.append(symbol)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="包含无效或暂不支持的 A 股代码") from error
    symbols = list(dict.fromkeys(symbols))
    if len(symbols) > maximum:
        raise HTTPException(
            status_code=422,
            detail=f"单次最多请求 {maximum} 只股票",
        )
    return symbols


@router.get("/quotes", response_model=LiveQuoteBatch)
def read_quotes(
    symbols: str = Query(min_length=1),
    refresh: bool = Query(default=False),
    service: LiveQuoteService = Depends(get_live_quote_service),
) -> LiveQuoteBatch:
    parsed = parse_symbols(symbols, maximum=100)
    try:
        return service.get_quotes(parsed, force_refresh=refresh)
    except ProviderError as error:
        raise HTTPException(status_code=503, detail="实时行情暂不可用") from error


@router.get("/sparklines", response_model=SparklineBatch)
def read_sparklines(
    symbols: str = Query(min_length=1),
    service: KlineService = Depends(get_kline_service),
) -> SparklineBatch:
    parsed = parse_symbols(symbols, maximum=30)
    try:
        return service.get_sparklines(parsed)
    except ProviderError as error:
        raise HTTPException(status_code=503, detail="分时走势暂不可用") from error


@router.get("/stocks/{code}/kline", response_model=KlineSeries)
def read_stock_kline(
    code: str,
    interval: KlineInterval = Query(default=KlineInterval.DAY_1),
    limit: int = Query(default=240, ge=20, le=800),
    service: KlineService = Depends(get_kline_service),
) -> KlineSeries:
    symbol = parse_symbols(code, maximum=1)[0]
    try:
        return service.get_kline(symbol, interval=interval, limit=limit)
    except ProviderError as error:
        raise HTTPException(status_code=503, detail="K 线数据暂不可用") from error
