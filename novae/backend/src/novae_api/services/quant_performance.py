from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import Field

from novae_api.models.common import ContractModel
from novae_api.models.simulation import FillSide, IntentState
from novae_api.models.quant_strategy import STRATEGY_VERSION


class QuantPerformanceSummary(ContractModel):
    net_value: Decimal = Field(ge=0, decimal_places=6)
    max_drawdown: Decimal = Field(ge=0, le=1, decimal_places=6)
    realized_win_rate: Decimal = Field(ge=0, le=1, decimal_places=6)
    realized_trades: int = Field(ge=0)
    pending_exit_count: int = Field(ge=0)
    plugin_coverage: Decimal = Field(ge=0, le=1, decimal_places=6)
    fallback_coverage: Decimal = Field(ge=0, le=1, decimal_places=6)
    as_of: date | None = None


class QuantPerformanceService:
    """Calculate only from persisted fills and daily equity snapshots."""

    def __init__(
        self, store: Any, *, strategy_version: str = STRATEGY_VERSION
    ) -> None:
        self._store = store
        self._version = strategy_version

    def summarize(self) -> QuantPerformanceSummary:
        """Summarize persisted ledger performance without external reads."""
        accounts = self._store.list_accounts(strategy_version=self._version)
        rows = self._store.daily_equity(strategy_version=self._version)
        by_date: dict[date, Decimal] = {}
        for row in rows:
            day = date.fromisoformat(row["tradeDate"])
            by_date[day] = by_date.get(day, Decimal("0")) + Decimal(row["equity"])
        initial = sum((item.initial_cash for item in accounts), Decimal("0"))
        latest = by_date[max(by_date)] if by_date else initial
        net_value = latest / initial if initial else Decimal("0")
        peak = Decimal("0")
        max_drawdown = Decimal("0")
        for value in (by_date[day] for day in sorted(by_date)):
            peak = max(peak, value)
            if peak:
                max_drawdown = max(max_drawdown, (peak - value) / peak)

        fills = self._store.list_fills(strategy_version=self._version)
        entries = {fill.lot_id: fill for fill in fills if fill.side is FillSide.BUY}
        exits = [fill for fill in fills if fill.side is FillSide.SELL]
        wins = sum(
            1
            for fill in exits
            if fill.lot_id in entries
            and fill.price * fill.quantity - fill.fee
            > entries[fill.lot_id].price * fill.quantity + entries[fill.lot_id].fee
        )
        provenance_count = len(fills)
        plugin = sum(
            1 for fill in fills
            if "tonghuasun_plugin"
            in str(fill.provenance.get("source", "")).split("+")
        )
        fallback = sum(
            1 for fill in fills if fill.provenance.get("fallbackUsed", False)
        )
        pending_exits = self._store.list_intents(
            strategy_version=self._version,
            side=FillSide.SELL,
            states={IntentState.PENDING, IntentState.DEFERRED_EXIT},
        )
        divisor = Decimal(provenance_count or 1)
        return QuantPerformanceSummary(
            net_value=net_value,
            max_drawdown=max_drawdown,
            realized_win_rate=Decimal(wins) / Decimal(len(exits) or 1),
            realized_trades=len(exits),
            pending_exit_count=len(pending_exits),
            plugin_coverage=Decimal(plugin) / divisor,
            fallback_coverage=Decimal(fallback) / divisor,
            as_of=max(by_date) if by_date else None,
        )
