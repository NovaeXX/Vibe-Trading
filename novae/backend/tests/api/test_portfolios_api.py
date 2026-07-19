from datetime import date, datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from novae_api.api.routes.auth import AuthService, router as auth_router
from novae_api.api.routes.portfolios import router as portfolios_router
from novae_api.models.common import CacheState, DataMeta, MarketPhase
from novae_api.models.market import LiveQuoteBatch, Quote
from novae_api.security.sessions import SessionManager, SessionScope
from novae_api.storage.database import Database
from novae_api.storage.portfolios import PortfolioStore


NOW = datetime(2026, 7, 19, 2, 0, tzinfo=timezone.utc)


class FixedVerifier:
    def verify(self, credential: str) -> bool:
        return credential == "valid-owner-code"


class StaticQuotes:
    def get_quotes(self, symbols, *, force_refresh: bool = False) -> LiveQuoteBatch:
        quotes = [
            Quote(
                code=symbol.code,
                exchange=symbol.exchange.value,
                name="浦发银行",
                price=12,
                pct=1.2,
                timestamp=NOW,
            )
            for symbol in symbols
        ]
        return LiveQuoteBatch(
            meta=DataMeta(
                source="tencent",
                as_of=NOW,
                trade_date=date(2026, 7, 17),
                market_phase=MarketPhase.HOLIDAY,
                cache_state=CacheState.FRESH,
            ),
            requested_count=len(symbols),
            quotes=quotes,
        )


class FailedQuotes:
    def get_quotes(self, symbols, *, force_refresh: bool = False):
        raise RuntimeError("quote unavailable")


def build_client(tmp_path, *, quotes=None) -> TestClient:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    app = FastAPI()
    app.include_router(auth_router, prefix="/api")
    app.include_router(portfolios_router, prefix="/api")
    app.state.auth_service = AuthService(
        verifier=FixedVerifier(),
        sessions=SessionManager(
            database,
            ttl=timedelta(hours=24),
            now=lambda: NOW,
        ),
        cookie_name="novae_session",
        cookie_secure=False,
    )
    app.state.session_manager = app.state.auth_service.sessions
    app.state.portfolio_store = PortfolioStore(database)
    app.state.live_quote_service = quotes or StaticQuotes()
    return TestClient(app)


def authorize(client: TestClient, owner_id: str) -> None:
    session = client.app.state.session_manager.create(
        owner_id,
        scope=SessionScope.OWNER,
    )
    client.cookies.set("novae_session", session.token)


def test_portfolio_requires_authorization(tmp_path) -> None:
    client = build_client(tmp_path)

    assert client.get("/api/portfolios/positions").status_code == 401
    assert client.post(
        "/api/portfolios/positions",
        json={"symbol": "600000", "quantity": 100, "average_cost": 10},
    ).status_code == 401


def test_portfolio_calculates_live_market_value_and_pnl(tmp_path) -> None:
    client = build_client(tmp_path)
    authorize(client, "owner-a")

    created = client.post(
        "/api/portfolios/positions",
        json={"symbol": "600000", "quantity": 100, "average_cost": 10},
    )
    assert created.status_code == 200
    assert created.json()["name"] == "浦发银行"
    assert created.json()["latest_price"] == 12
    assert created.json()["market_value"] == 1200
    assert created.json()["unrealized_pnl"] == 200
    assert created.json()["return_percent"] == 20

    updated = client.patch(
        "/api/portfolios/positions/A/600000",
        json={"quantity": 200, "average_cost": 11},
    )
    assert updated.status_code == 200
    assert updated.json()["market_value"] == 2400
    assert updated.json()["unrealized_pnl"] == 200
    assert updated.json()["return_percent"] == pytest.approx(9.09, abs=0.01)

    listed = client.get("/api/portfolios/positions")
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1

    assert client.delete("/api/portfolios/positions/A/600000").status_code == 204
    assert client.get("/api/portfolios/positions").json()["items"] == []


def test_portfolio_keeps_manual_values_when_quote_is_unavailable(tmp_path) -> None:
    client = build_client(tmp_path)
    authorize(client, "owner-a")
    assert client.post(
        "/api/portfolios/positions",
        json={
            "symbol": "600000",
            "name": "浦发银行",
            "quantity": 100,
            "average_cost": 10,
        },
    ).status_code == 200

    client.app.state.live_quote_service = FailedQuotes()
    item = client.get("/api/portfolios/positions").json()["items"][0]

    assert item["quantity"] == 100
    assert item["average_cost"] == 10
    assert item["quote_available"] is False
    assert "latest_price" not in item
