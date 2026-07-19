import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from novae_api.api.routes.auth import require_connected
from novae_api.api.routes.quotes import get_live_quote_service
from novae_api.api.routes.watchlists import normalize_watch_symbol
from novae_api.config import get_settings
from novae_api.models.instruments import MarketCode
from novae_api.models.portfolio import (
    PortfolioPosition,
    PortfolioPositionCreate,
    PortfolioPositionsResponse,
    PortfolioPositionUpdate,
)
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.storage.database import Database
from novae_api.storage.portfolios import PortfolioStore, StoredPortfolioPosition


logger = logging.getLogger(__name__)
router = APIRouter(tags=["portfolios"])


def create_portfolio_store() -> PortfolioStore:
    database = Database(get_settings().database_path)
    database.initialize()
    return PortfolioStore(database)


def get_portfolio_store(request: Request) -> PortfolioStore:
    store = getattr(request.app.state, "portfolio_store", None)
    if store is None:
        store = create_portfolio_store()
        request.app.state.portfolio_store = store
    return store


def _a_share_symbol(market: MarketCode, symbol: str) -> str:
    if market is not MarketCode.A:
        raise HTTPException(status_code=422, detail="当前持仓功能仅支持 A 股")
    return normalize_watch_symbol(market, symbol)


def _quotes(service, positions: list[StoredPortfolioPosition]):
    a_positions = [position for position in positions if position.market == "A"]
    if not a_positions:
        return {}, None, None
    try:
        batch = service.get_quotes(
            [normalize_symbol(position.symbol) for position in a_positions]
        )
    except Exception:
        logger.warning("持仓实时行情获取失败", exc_info=True)
        return {}, None, "实时行情暂不可用，持仓成本与数量已保留"
    return (
        {quote.code: quote for quote in batch.quotes},
        batch.meta.as_of,
        None,
    )


def _quote(service, symbol: str):
    try:
        batch = service.get_quotes([normalize_symbol(symbol)])
    except Exception:
        logger.warning("持仓实时行情获取失败: %s", symbol, exc_info=True)
        return None, None
    quote = next((item for item in batch.quotes if item.code == symbol), None)
    return quote, batch.meta.as_of


def _position(
    stored: StoredPortfolioPosition,
    *,
    quote=None,
    quote_as_of=None,
) -> PortfolioPosition:
    latest_price = quote.price if quote is not None else None
    market_value = (
        latest_price * stored.quantity if latest_price is not None else None
    )
    unrealized_pnl = (
        (latest_price - stored.average_cost) * stored.quantity
        if latest_price is not None
        else None
    )
    return_percent = (
        (latest_price / stored.average_cost - 1) * 100
        if latest_price is not None
        else None
    )
    market = MarketCode(stored.market)
    return PortfolioPosition(
        id=stored.id,
        market=market,
        symbol=stored.symbol,
        code=stored.symbol if market is MarketCode.A else None,
        name=quote.name if quote is not None else stored.name,
        quantity=stored.quantity,
        average_cost=stored.average_cost,
        latest_price=latest_price,
        market_value=(round(market_value, 2) if market_value is not None else None),
        unrealized_pnl=(
            round(unrealized_pnl, 2) if unrealized_pnl is not None else None
        ),
        return_percent=(
            round(return_percent, 2) if return_percent is not None else None
        ),
        quote_available=latest_price is not None,
        quote_as_of=quote_as_of if latest_price is not None else None,
        created_at=stored.created_at,
        updated_at=stored.updated_at,
    )


def _response(store: PortfolioStore, owner_id: str, service) -> PortfolioPositionsResponse:
    positions = store.list_positions(owner_id)
    quotes, as_of, warning = _quotes(service, positions)
    return PortfolioPositionsResponse(
        items=[
            _position(position, quote=quotes.get(position.symbol), quote_as_of=as_of)
            for position in positions
        ],
        quote_warning=warning,
    )


@router.get(
    "/portfolios/positions",
    response_model=PortfolioPositionsResponse,
    response_model_exclude_none=True,
)
def read_positions(
    session=Depends(require_connected),
    store: PortfolioStore = Depends(get_portfolio_store),
    quotes=Depends(get_live_quote_service),
) -> PortfolioPositionsResponse:
    return _response(store, session.owner_id, quotes)


@router.post(
    "/portfolios/positions",
    response_model=PortfolioPosition,
    response_model_exclude_none=True,
)
def add_position(
    payload: PortfolioPositionCreate,
    session=Depends(require_connected),
    store: PortfolioStore = Depends(get_portfolio_store),
    quotes=Depends(get_live_quote_service),
) -> PortfolioPosition:
    symbol = _a_share_symbol(payload.market, payload.symbol)
    quote, as_of = _quote(quotes, symbol)
    stored = store.upsert(
        session.owner_id,
        market=payload.market.value,
        symbol=symbol,
        name=quote.name if quote is not None else (payload.name or symbol),
        quantity=payload.quantity,
        average_cost=payload.average_cost,
    )
    return _position(stored, quote=quote, quote_as_of=as_of)


@router.patch(
    "/portfolios/positions/{market}/{symbol}",
    response_model=PortfolioPosition,
    response_model_exclude_none=True,
)
def update_position(
    market: MarketCode,
    symbol: str,
    payload: PortfolioPositionUpdate,
    session=Depends(require_connected),
    store: PortfolioStore = Depends(get_portfolio_store),
    quotes=Depends(get_live_quote_service),
) -> PortfolioPosition:
    normalized = _a_share_symbol(market, symbol)
    current = store.get(session.owner_id, market=market.value, symbol=normalized)
    if current is None:
        raise HTTPException(status_code=404, detail="持仓记录不存在")
    stored = store.upsert(
        session.owner_id,
        market=market.value,
        symbol=normalized,
        name=payload.name if payload.name is not None else current.name,
        quantity=(
            payload.quantity if payload.quantity is not None else current.quantity
        ),
        average_cost=(
            payload.average_cost
            if payload.average_cost is not None
            else current.average_cost
        ),
    )
    quote, as_of = _quote(quotes, normalized)
    return _position(
        stored,
        quote=quote,
        quote_as_of=as_of,
    )


@router.delete(
    "/portfolios/positions/{market}/{symbol}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_position(
    market: MarketCode,
    symbol: str,
    session=Depends(require_connected),
    store: PortfolioStore = Depends(get_portfolio_store),
) -> Response:
    normalized = _a_share_symbol(market, symbol)
    store.remove(session.owner_id, market=market.value, symbol=normalized)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
