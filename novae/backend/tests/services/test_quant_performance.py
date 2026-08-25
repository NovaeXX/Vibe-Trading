from datetime import date, datetime, timezone
from decimal import Decimal

from novae_api.services.a_share_execution import FeeSchedule, select_fee_schedule


def test_effective_fee_schedule_uses_latest_version():
    old = FeeSchedule(effective_from=date(2020, 1, 1), stamp_duty_rate=Decimal("0.001"))
    current = FeeSchedule(effective_from=date(2023, 8, 28), stamp_duty_rate=Decimal("0.0005"))
    assert select_fee_schedule([old, current], date(2026, 8, 25)) == current


def test_default_runtime_fees_preserve_historical_stamp_duty():
    from novae_api.services.quant_runtime import DEFAULT_FEE_SCHEDULES
    assert select_fee_schedule(
        DEFAULT_FEE_SCHEDULES, date(2022, 8, 25)
    ).stamp_duty_rate == Decimal("0.001")


def test_empty_performance_uses_initial_capital(tmp_path):
    from novae_api.models.simulation import default_simulation_config
    from novae_api.services.quant_performance import QuantPerformanceService
    from novae_api.storage.database import Database
    from novae_api.storage.simulation import SimulationStore

    database = Database(tmp_path / "performance.db")
    database.initialize()
    store = SimulationStore(database)
    store.seed_accounts(default_simulation_config())
    summary = QuantPerformanceService(store).summarize()
    assert summary.net_value == Decimal("1")
    assert summary.realized_trades == 0
    assert summary.plugin_coverage == Decimal("0")


def test_combined_source_counts_both_plugin_and_fallback_coverage():
    from novae_api.models.quant_strategy import StrategyAccountKind
    from novae_api.models.simulation import FillSide, SimulationFill, StrategyAccount
    from novae_api.services.quant_performance import QuantPerformanceService

    account = StrategyAccount(
        account=StrategyAccountKind.RSI,
        strategy_version="a-stock-enhanced-v1.0.0",
        cash=Decimal("90000"), initial_cash=Decimal("100000"),
        max_positions=10, max_daily_entries=2, max_industry_positions=4,
        target_weight=Decimal("0.1"),
    )
    fill = SimulationFill(
        id="fill-combined", intent_id="intent-combined", lot_id="lot-combined",
        account=StrategyAccountKind.RSI, full_code="600000.SH",
        side=FillSide.BUY, quantity=100, price=Decimal("10"), fee=Decimal("5"),
        trade_date=date(2026, 8, 25),
        source_timestamp=datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc),
        provenance={
            "source": "tonghuasun_plugin+tencent",
            "fallbackUsed": True,
        },
        signal_atr=Decimal("0.5"), stop_price=Decimal("9"),
        target_price=Decimal("12"),
    )

    class Store:
        def list_accounts(self, **kwargs): return [account]
        def daily_equity(self, **kwargs): return []
        def list_fills(self, **kwargs): return [fill]
        def list_intents(self, **kwargs): return []

    summary = QuantPerformanceService(Store()).summarize()
    assert summary.plugin_coverage == Decimal("1")
    assert summary.fallback_coverage == Decimal("1")
