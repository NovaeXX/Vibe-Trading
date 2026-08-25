from datetime import datetime, timezone
from decimal import Decimal

from novae_api.models.quant_api import (
    QuantAccountSummary,
    QuantDashboardResponse,
    QuantPerformanceView,
    QuantSourceHealth,
)
from novae_api.models.quant_strategy import StrategyAccountKind


NOW = datetime(2026, 8, 25, 7, 0, tzinfo=timezone.utc)


def test_dashboard_contract_serializes_camel_case_and_simulation_identity():
    dashboard = QuantDashboardResponse(
        strategy_version="a-stock-enhanced-v1.0.0",
        accounts=[QuantAccountSummary(
            account=StrategyAccountKind.RSI,
            cash=Decimal("100000"), initial_cash=Decimal("100000"),
            position_count=0, max_positions=10,
            daily_entry_count=0, max_daily_entries=2,
        )],
        candidates=[], buy_intents=[], positions=[], pending_exits=[], trades=[],
        performance=QuantPerformanceView(
            net_value=1, max_drawdown=0, realized_win_rate=0,
            realized_trades=0, pending_exit_count=0,
            plugin_coverage=0, fallback_coverage=0,
        ),
        source_health=QuantSourceHealth(state="unavailable"),
        updated_at=NOW,
    )
    payload = dashboard.model_dump(mode="json", by_alias=True)
    assert payload["simulation"] is True
    assert payload["strategyVersion"] == "a-stock-enhanced-v1.0.0"
    assert payload["pendingExits"] == []
    assert payload["sourceHealth"]["fallbackActive"] is False
