from datetime import date, datetime, timezone

from novae_api.api.routes.quant import QuantDashboardService
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.services.quant_data import QuantDataService
from novae_api.services.quant_runtime import create_quant_runtime
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.database import Database
from tests.services.test_quant_data import (
    BatchSource,
    NOW,
    StaticQuotes,
    plugin_batch,
    quote,
)


def test_collector_offline_keeps_common_quote_without_fabricating_auction() -> None:
    fallback_quote = quote(10.12, suspended=False).model_copy(
        update={"limit_up": 11.0, "limit_down": 9.0}
    )
    service = QuantDataService(
        BatchSource(),
        fallback_quotes=StaticQuotes({"600000.SH": fallback_quote}),
    )
    symbol = normalize_symbol("600000.SH")

    common = service.quotes([symbol], at=NOW)
    auction = service.auction_snapshot([symbol], at=NOW)

    assert common.data["600000.SH"].price == 10.12
    assert common.data["600000.SH"].provenance.fallback_used is True
    assert auction.data == {}
    assert "plugin-exclusive auction unavailable" in auction.warnings


def test_fallback_execution_evidence_is_auditable_and_trade_date_bound() -> None:
    fallback_quote = quote(10.12, suspended=False).model_copy(
        update={"limit_up": 11.0, "limit_down": 9.0}
    )
    evidence = QuantDataService(
        BatchSource(),
        fallback_quotes=StaticQuotes({"600000.SH": fallback_quote}),
    ).execution_evidence(normalize_symbol("600000.SH"), at=NOW)

    assert evidence.can_prove_fill is True
    assert evidence.quote is not None
    assert evidence.quote.trade_date == date(2026, 8, 25)
    assert evidence.quote.provenance.fallback_used is True
    assert evidence.quote.provenance.source == "fallback"


def test_production_runtime_wires_existing_common_data_fallbacks(tmp_path) -> None:
    runtime = create_quant_runtime(
        database_path=tmp_path / "production-runtime.db",
        strategy_version="a-stock-enhanced-v1.0.0",
    )

    assert runtime.data._fallback_quotes is not None
    assert runtime.data._fallback_history is not None
    offline_open = runtime.run_open(date(2026, 8, 25))
    assert offline_open.degraded is False
    assert offline_open.error_code is None


def test_old_plugin_batch_is_reported_as_unavailable_not_connected(tmp_path) -> None:
    database = Database(tmp_path / "health-old.db")
    database.initialize()
    CollectorBatchStore(database).insert_once(
        plugin_batch("quote", [], captured_at=NOW)
    )

    health = QuantDashboardService(
        database, strategy_version="a-stock-enhanced-v1.0.0"
    ).source_health()

    assert health.plugin_last_batch_at == NOW
    assert health.state == "unavailable"


def test_recent_plugin_batch_is_reported_as_connected(tmp_path) -> None:
    database = Database(tmp_path / "health-recent.db")
    database.initialize()
    captured_at = datetime.now(timezone.utc)
    CollectorBatchStore(database).insert_once(
        plugin_batch("quote", [], captured_at=captured_at)
    )

    health = QuantDashboardService(
        database, strategy_version="a-stock-enhanced-v1.0.0"
    ).source_health()

    assert health.state == "healthy"
