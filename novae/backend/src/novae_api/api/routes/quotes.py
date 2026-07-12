from fastapi import APIRouter, Depends, HTTPException, Query, Request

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
from novae_api.providers.astock.symbols import (
    Exchange,
    InstrumentKind,
    normalize_symbol,
)
from novae_api.providers.astock.tencent import TencentQuoteProvider
from novae_api.providers.base import ProviderError
from novae_api.services.kline_service import KlineService
from novae_api.services.live_quotes import LiveQuoteService

router = APIRouter(tags=["quotes"])


def get_live_quote_service(request: Request) -> LiveQuoteService:
    service = getattr(request.app.state, "live_quote_service", None)
    if service is None:
        service = LiveQuoteService(provider=TencentQuoteProvider(), ttl_seconds=30)
        request.app.state.live_quote_service = service
    return service


def get_kline_service(request: Request) -> KlineService:
    service = getattr(request.app.state, "kline_service", None)
    if service is None:
        service = KlineService(
            minute_provider=MootdxMinuteKlineProvider(),
            daily_provider=AStockHistoryRouter(
                [MootdxKlineProvider(), BaiduKlineProvider()],
                ttl_seconds=600,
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
    interval: KlineInterval = Query(default=KlineInterval.MINUTE_1),
    limit: int = Query(default=240, ge=20, le=800),
    service: KlineService = Depends(get_kline_service),
) -> KlineSeries:
    symbol = parse_symbols(code, maximum=1)[0]
    try:
        return service.get_kline(symbol, interval=interval, limit=limit)
    except ProviderError as error:
        raise HTTPException(status_code=503, detail="K 线数据暂不可用") from error
