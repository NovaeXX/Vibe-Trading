from datetime import datetime
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import Field, field_validator, model_validator

from novae_api.api.routes.auth import require_connected
from novae_api.config import get_settings
from novae_api.models.common import ContractModel, require_timezone
from novae_api.models.instruments import MarketCode
from novae_api.providers.astock.symbols import Board, InstrumentKind, normalize_symbol
from novae_api.storage.database import Database
from novae_api.storage.watchlists import DEFAULT_MARKET, DEFAULT_NAME, WatchlistStore

router = APIRouter(tags=["watchlists"])


class WatchlistItemCreate(ContractModel):
    market: MarketCode | None = None
    symbol: str | None = Field(default=None, min_length=1, max_length=24)
    code: str | None = Field(default=None, pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def resolve_legacy_a_share_payload(self) -> "WatchlistItemCreate":
        if self.code is not None:
            if self.market is not None or self.symbol is not None:
                raise ValueError("use either market and symbol or legacy code")
            self.market = MarketCode.A
            self.symbol = self.code
        elif self.market is None or self.symbol is None:
            raise ValueError("market and symbol are required")
        return self


class WatchlistItem(ContractModel):
    market: MarketCode
    symbol: str = Field(min_length=1, max_length=24)
    code: str | None = Field(default=None, pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=80)
    added_at: datetime

    _validate_added_at = field_validator("added_at")(require_timezone)


class WatchlistResponse(ContractModel):
    market: Literal["A"] = "A"
    name: str = DEFAULT_NAME
    items: list[WatchlistItem]


def create_watchlist_store() -> WatchlistStore:
    database = Database(get_settings().database_path)
    database.initialize()
    return WatchlistStore(database)


def get_watchlist_store(request: Request) -> WatchlistStore:
    store = getattr(request.app.state, "watchlist_store", None)
    if store is None:
        store = create_watchlist_store()
        request.app.state.watchlist_store = store
    return store


def _validate_equity(code: str) -> str:
    try:
        symbol = normalize_symbol(code)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="股票代码格式不正确") from error
    if symbol.kind is not InstrumentKind.EQUITY or symbol.board not in {
        Board.MAIN,
        Board.CHINEXT,
        Board.STAR,
    }:
        raise HTTPException(status_code=422, detail="当前仅支持沪深 A 股个股")
    return symbol.code


def normalize_watch_symbol(market: MarketCode, symbol: str) -> str:
    value = symbol.strip().upper()
    if market is MarketCode.A:
        return _validate_equity(value)
    if not re.fullmatch(r"[A-Z0-9.-]{1,24}", value):
        raise HTTPException(status_code=422, detail="invalid watchlist symbol")
    return value


def _normalize_name(name: str) -> str:
    value = name.strip()
    if not value:
        raise HTTPException(status_code=422, detail="watchlist name cannot be blank")
    return value


def _watchlist_item(item) -> WatchlistItem:
    market = MarketCode(item.market)
    return WatchlistItem(
        market=market,
        symbol=item.symbol,
        code=item.symbol if market is MarketCode.A else None,
        name=item.name,
        added_at=item.added_at,
    )


def _response(store: WatchlistStore, owner_id: str) -> WatchlistResponse:
    return WatchlistResponse(
        market=DEFAULT_MARKET,
        name=DEFAULT_NAME,
        items=[_watchlist_item(item) for item in store.list_items(owner_id)],
    )


@router.get(
    "/watchlists",
    response_model=WatchlistResponse,
    response_model_exclude_none=True,
)
def read_watchlist(
    session=Depends(require_connected),
    store: WatchlistStore = Depends(get_watchlist_store),
) -> WatchlistResponse:
    return _response(store, session.owner_id)


@router.post(
    "/watchlists/items",
    response_model=WatchlistItem,
    response_model_exclude_none=True,
)
def add_watchlist_item(
    payload: WatchlistItemCreate,
    session=Depends(require_connected),
    store: WatchlistStore = Depends(get_watchlist_store),
) -> WatchlistItem:
    assert payload.market is not None
    assert payload.symbol is not None
    item = store.add(
        session.owner_id,
        market=payload.market.value,
        symbol=normalize_watch_symbol(payload.market, payload.symbol),
        name=_normalize_name(payload.name),
    )
    return _watchlist_item(item)


@router.delete(
    "/watchlists/items/{market}/{symbol}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_watchlist_item_by_market(
    market: MarketCode,
    symbol: str,
    session=Depends(require_connected),
    store: WatchlistStore = Depends(get_watchlist_store),
) -> Response:
    store.remove(
        session.owner_id,
        market=market.value,
        symbol=normalize_watch_symbol(market, symbol),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/watchlists/items/{code}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_watchlist_item(
    code: str,
    session=Depends(require_connected),
    store: WatchlistStore = Depends(get_watchlist_store),
) -> Response:
    store.remove(
        session.owner_id,
        market=DEFAULT_MARKET,
        symbol=normalize_watch_symbol(MarketCode.A, code),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
