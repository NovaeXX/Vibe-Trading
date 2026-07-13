from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import Field, field_validator

from novae_api.api.routes.auth import require_owner
from novae_api.config import get_settings
from novae_api.models.common import ContractModel, require_timezone
from novae_api.providers.astock.symbols import Board, InstrumentKind, normalize_symbol
from novae_api.storage.database import Database
from novae_api.storage.watchlists import DEFAULT_MARKET, DEFAULT_NAME, WatchlistStore

router = APIRouter(tags=["watchlists"])


class WatchlistItemCreate(ContractModel):
    code: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=80)


class WatchlistItem(ContractModel):
    code: str = Field(pattern=r"^\d{6}$")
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


def _response(store: WatchlistStore, owner_id: str) -> WatchlistResponse:
    return WatchlistResponse(
        market=DEFAULT_MARKET,
        name=DEFAULT_NAME,
        items=[WatchlistItem.model_validate(item, from_attributes=True) for item in store.list_items(owner_id)],
    )


@router.get("/watchlists", response_model=WatchlistResponse)
def read_watchlist(
    owner_id: str = Depends(require_owner),
    store: WatchlistStore = Depends(get_watchlist_store),
) -> WatchlistResponse:
    return _response(store, owner_id)


@router.post("/watchlists/items", response_model=WatchlistItem)
def add_watchlist_item(
    payload: WatchlistItemCreate,
    owner_id: str = Depends(require_owner),
    store: WatchlistStore = Depends(get_watchlist_store),
) -> WatchlistItem:
    code = _validate_equity(payload.code)
    item = store.add(owner_id, code=code, name=payload.name.strip())
    return WatchlistItem.model_validate(item, from_attributes=True)


@router.delete(
    "/watchlists/items/{code}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_watchlist_item(
    code: str,
    owner_id: str = Depends(require_owner),
    store: WatchlistStore = Depends(get_watchlist_store),
) -> Response:
    store.remove(owner_id, code=_validate_equity(code))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
