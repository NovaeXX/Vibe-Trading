from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from novae_api.models.auction import (
    AuctionExecutionState,
    AuctionFormalState,
    AuctionOutcome,
)
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderError
from novae_api.storage.auction_signals import AuctionSignalStore


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def _return(reference: float | None, close: float | None) -> float | None:
    if reference in (None, 0) or close is None:
        return None
    return (close / reference - 1) * 100


class AuctionOutcomeService:
    def __init__(self, *, store: AuctionSignalStore, history) -> None:
        self._store = store
        self._history = history

    def backfill(self, as_of_date: date) -> int:
        completed = 0
        for signal in self._store.list_signals():
            if (
                signal.formal_state is not AuctionFormalState.TRIGGERED
                or signal.trade_date >= as_of_date
            ):
                continue
            try:
                history = self._history.fetch_daily(
                    normalize_symbol(f"{signal.code}.{signal.exchange}"),
                    limit=20,
                    force_refresh=True,
                )
            except ProviderError:
                continue
            bars = [
                bar
                for bar in history.data
                if bar.timestamp.astimezone(SHANGHAI_TZ).date() <= as_of_date
            ]
            bars.sort(key=lambda bar: bar.timestamp)
            signal_index = next(
                (
                    index
                    for index, bar in enumerate(bars)
                    if bar.timestamp.astimezone(SHANGHAI_TZ).date()
                    == signal.trade_date
                ),
                None,
            )
            if signal_index is None or signal_index + 1 >= len(bars):
                continue
            signal_bar = bars[signal_index]
            future = bars[signal_index + 1 :]
            events = self._store.list_execution_events(signal.id)
            allow = next(
                (
                    event
                    for event in events
                    if event.state is AuctionExecutionState.ALLOW
                    and event.source_timestamp.astimezone(SHANGHAI_TZ).date()
                    == signal.trade_date
                    and time(9, 30)
                    <= event.source_timestamp.astimezone(SHANGHAI_TZ).time()
                    <= time(9, 35)
                    and event.reference_price is not None
                ),
                None,
            )
            executable = allow is not None
            entry_price = allow.reference_price if allow is not None else None
            exclusion_reason = None
            if not executable:
                exclusion_reason = events[-1].reason if events else "缺少开盘执行轨迹"
            horizon_1 = future[0]
            horizon_3 = future[2] if len(future) >= 3 else None
            horizon_5 = future[4] if len(future) >= 5 else None
            outcome = AuctionOutcome(
                signal_id=signal.id,
                executable=executable,
                exclusion_reason=exclusion_reason,
                entry_timestamp=allow.source_timestamp if allow is not None else None,
                entry_price=entry_price,
                exit_timestamp=horizon_1.timestamp if executable else None,
                exit_price=horizon_1.close if executable else None,
                exit_reason="T+1 收盘评估" if executable else None,
                baseline_open_price=signal_bar.open,
                return_1d=_return(entry_price, horizon_1.close),
                return_3d=_return(entry_price, horizon_3.close if horizon_3 else None),
                return_5d=_return(entry_price, horizon_5.close if horizon_5 else None),
                baseline_return_1d=_return(signal_bar.open, horizon_1.close),
                baseline_return_3d=_return(
                    signal_bar.open,
                    horizon_3.close if horizon_3 else None,
                ),
                baseline_return_5d=_return(
                    signal_bar.open,
                    horizon_5.close if horizon_5 else None,
                ),
                max_favorable_1d=_return(entry_price, horizon_1.high),
                max_adverse_1d=_return(entry_price, horizon_1.low),
                next_day_limit_up=(
                    horizon_1.close >= horizon_1.high * 0.999
                    and horizon_1.close >= signal_bar.close * 1.095
                ),
                completed_at=datetime.combine(
                    as_of_date,
                    time(15, 0),
                    tzinfo=SHANGHAI_TZ,
                ),
            )
            self._store.record_outcome(outcome)
            completed += 1
        return completed
