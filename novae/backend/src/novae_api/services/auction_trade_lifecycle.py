from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol
from uuid import uuid4

from novae_api.models.auction import (
    AuctionExecutionState,
    AuctionSimulatedTrade,
    AuctionTradeEvent,
    AuctionTradeEventKind,
    AuctionTradeState,
)
from novae_api.models.common import RiskGate
from novae_api.models.market import KlineBar, Quote
from novae_api.providers.astock.symbols import AStockSymbol, normalize_symbol
from novae_api.scoring.auction_exit import (
    AuctionExitAction,
    AuctionExitInput,
    evaluate_auction_exit,
)
from novae_api.services.auction_mark_freshness import is_auction_mark_fresh
from novae_api.services.technical_indicators import TechnicalIndicatorService
from novae_api.services.trading_calendar import ChinaTradingCalendar, SHANGHAI_TZ
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.auction_trades import AuctionTradeStore


class _QuoteReader(Protocol):
    def fetch_quotes(self, symbols): ...


class _DailyReader(Protocol):
    def fetch_daily(self, symbol: AStockSymbol, *, limit: int): ...


class _MinuteReader(Protocol):
    def fetch_many(self, symbols, *, limit: int): ...


@dataclass(frozen=True, slots=True)
class AuctionTradeTechnicalEvidence:
    atr_percent: float | None
    provisional_rsi14: float | None
    previous_rsi14: float | None
    provisional_ma5: float | None
    intraday_vwap: float | None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AuctionTradeRefreshResult:
    created_entries: int
    updated_trades: int
    closed_trades: int
    warnings: tuple[str, ...]


class AuctionTradeLifecycle:
    def __init__(
        self,
        *,
        signal_store: AuctionSignalStore,
        trade_store: AuctionTradeStore,
        quote_provider: _QuoteReader,
        strategy_version: str,
        history_provider: _DailyReader | None = None,
        minute_provider: _MinuteReader | None = None,
        calendar: ChinaTradingCalendar | None = None,
        technical_service: TechnicalIndicatorService | None = None,
        technical_builder: Callable[
            [AuctionSimulatedTrade, Quote, datetime],
            AuctionTradeTechnicalEvidence,
        ]
        | None = None,
    ) -> None:
        self._signals = signal_store
        self._trades = trade_store
        self._quotes = quote_provider
        self._strategy_version = strategy_version
        self._history = history_provider
        self._minutes = minute_provider
        self._calendar = calendar or ChinaTradingCalendar()
        self._technicals = technical_service or TechnicalIndicatorService()
        self._technical_builder = technical_builder

    def refresh(self, moment: datetime) -> AuctionTradeRefreshResult:
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("auction trade lifecycle clock must include timezone")
        warnings: list[str] = []
        created_entries = self._sync_entries()
        # Open positions remain governed by the strategy version that created them.
        # A strategy upgrade must not orphan an existing simulated holding.
        open_trades = self._trades.list_open()
        if not open_trades:
            return AuctionTradeRefreshResult(created_entries, 0, 0, ())

        symbols = [normalize_symbol(f"{trade.code}.{trade.exchange}") for trade in open_trades]
        try:
            quote_result = self._quotes.fetch_quotes(symbols)
        except Exception as error:
            return AuctionTradeRefreshResult(
                created_entries,
                0,
                0,
                (f"simulated trade quotes unavailable: {error}",),
            )
        warnings.extend(quote_result.warnings)
        signals = {signal.id: signal for signal in self._signals.list_signals()}
        updated = 0
        closed = 0
        for trade, symbol in zip(open_trades, symbols, strict=True):
            quote = quote_result.data.get(symbol.qualified)
            if quote is None or quote.price in (None, 0):
                warnings.append(f"{symbol.qualified}: simulated trade quote missing")
                continue
            if not self._quote_is_fresh(quote, moment):
                warnings.append(f"{symbol.qualified}: simulated trade quote stale")
                continue
            assert quote.timestamp is not None
            try:
                technical = self._build_technical(trade, quote, moment, symbol)
            except Exception as error:
                technical = AuctionTradeTechnicalEvidence(
                    atr_percent=None,
                    provisional_rsi14=None,
                    previous_rsi14=None,
                    provisional_ma5=None,
                    intraday_vwap=None,
                    warnings=(f"{symbol.qualified}: technical evidence unavailable: {error}",),
                )
            warnings.extend(technical.warnings)
            holding_days = self._holding_trade_days(trade.entry_timestamp, moment)
            signal = signals.get(trade.signal_id)
            risk_gate = signal.risk_gate if signal is not None else RiskGate.CAUTION
            evaluation_trade = self._trade_with_pending_start(trade)
            decision = evaluate_auction_exit(
                AuctionExitInput(
                    trade=evaluation_trade,
                    moment=moment.astimezone(SHANGHAI_TZ),
                    holding_trade_days=holding_days,
                    price=float(quote.price),
                    open_price=quote.open,
                    day_high=quote.high,
                    limit_up=quote.limit_up,
                    limit_down=quote.limit_down,
                    quote_fresh=True,
                    tradable=True,
                    risk_gate=risk_gate,
                    atr_percent=technical.atr_percent,
                    provisional_rsi14=technical.provisional_rsi14,
                    previous_rsi14=technical.previous_rsi14,
                    provisional_ma5=technical.provisional_ma5,
                    intraday_vwap=technical.intraday_vwap,
                    volume_ratio=quote.volume_ratio,
                )
            )
            if decision.action is AuctionExitAction.SELL:
                self._trades.close_trade(
                    trade.id,
                    timestamp=quote.timestamp,
                    price=float(quote.price),
                    reason=decision.reason_code,
                    evidence=decision.evidence,
                    holding_trade_days=holding_days,
                )
                closed += 1
                continue

            next_state = (
                AuctionTradeState.EXIT_PENDING
                if decision.action is AuctionExitAction.PENDING
                else AuctionTradeState.OPEN
            )
            pending_reason = (
                decision.reason_code
                if decision.action is AuctionExitAction.PENDING
                else None
            )
            changed = (
                float(quote.price) != trade.mark_price
                or quote.timestamp != trade.mark_timestamp
                or decision.next_highest_price != trade.highest_price
                or decision.next_weakness_confirmations != trade.weakness_confirmations
                or next_state is not trade.state
                or pending_reason != trade.pending_exit_reason
                or holding_days != trade.holding_trade_days
            )
            if changed:
                self._trades.update_monitor_state(
                    trade.id,
                    highest_price=decision.next_highest_price,
                    mark_price=float(quote.price),
                    mark_timestamp=quote.timestamp,
                    weakness_confirmations=decision.next_weakness_confirmations,
                    pending_exit_reason=pending_reason,
                    state=next_state,
                    evaluated_at=moment,
                    holding_trade_days=holding_days,
                )
                updated += 1
            if decision.action is AuctionExitAction.PENDING and trade.state is not next_state:
                self._trades.append_event(
                    AuctionTradeEvent(
                        id=uuid4().hex,
                        trade_id=trade.id,
                        kind=AuctionTradeEventKind.EXIT_PENDING,
                        source_timestamp=quote.timestamp or moment,
                        reference_price=quote.price,
                        reason=decision.reason_code,
                        evidence=decision.evidence,
                        created_at=moment,
                    )
                )
        return AuctionTradeRefreshResult(
            created_entries=created_entries,
            updated_trades=updated,
            closed_trades=closed,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def _trade_with_pending_start(
        self,
        trade: AuctionSimulatedTrade,
    ) -> AuctionSimulatedTrade:
        if trade.state is not AuctionTradeState.EXIT_PENDING:
            return trade
        pending_event = next(
            (
                event
                for event in reversed(self._trades.list_events(trade.id))
                if event.kind is AuctionTradeEventKind.EXIT_PENDING
            ),
            None,
        )
        if pending_event is None:
            return trade
        return trade.model_copy(update={"updated_at": pending_event.source_timestamp})

    def _sync_entries(self) -> int:
        created = 0
        for signal in self._signals.list_signals(strategy_version=self._strategy_version):
            if self._trades.get_for_signal(signal.id) is not None:
                continue
            allow = next(
                (
                    event
                    for event in self._signals.list_execution_events(signal.id)
                    if event.state is AuctionExecutionState.ALLOW
                    and event.reference_price is not None
                ),
                None,
            )
            if allow is None:
                continue
            self._trades.create_from_allow(signal, allow)
            created += 1
        return created

    def _build_technical(
        self,
        trade: AuctionSimulatedTrade,
        quote: Quote,
        moment: datetime,
        symbol: AStockSymbol,
    ) -> AuctionTradeTechnicalEvidence:
        if self._technical_builder is not None:
            return self._technical_builder(trade, quote, moment)
        if self._history is None:
            raise RuntimeError("daily history provider is not configured")

        local_date = moment.astimezone(SHANGHAI_TZ).date()
        result = self._history.fetch_daily(symbol, limit=260)
        completed = [bar for bar in result.data if bar.timestamp.date() < local_date]
        if len(completed) < 60:
            raise ValueError("at least 60 completed daily bars are required")
        previous_date = completed[-1].timestamp.date()
        previous = self._technicals.calculate(
            symbol.qualified,
            completed,
            completed_through=previous_date,
        )
        price = float(quote.price)
        provisional = KlineBar(
            timestamp=moment,
            open=float(quote.open or price),
            high=max(float(quote.high or price), float(quote.open or price), price),
            low=min(float(quote.low or price), float(quote.open or price), price),
            close=price,
            volume=float(quote.volume or 0),
            amount=quote.amount,
        )
        current = self._technicals.calculate(
            symbol.qualified,
            [*completed, provisional],
            completed_through=local_date,
        )
        vwap, minute_warnings = self._intraday_vwap(symbol, local_date)
        return AuctionTradeTechnicalEvidence(
            atr_percent=current.atr_percent,
            provisional_rsi14=current.rsi14,
            previous_rsi14=previous.rsi14,
            provisional_ma5=current.ma5,
            intraday_vwap=vwap,
            warnings=tuple((*result.warnings, *minute_warnings)),
        )

    def _intraday_vwap(
        self,
        symbol: AStockSymbol,
        local_date: date,
    ) -> tuple[float | None, tuple[str, ...]]:
        if self._minutes is None:
            return None, (f"{symbol.qualified}: minute_vwap_missing",)
        try:
            result = self._minutes.fetch_many([symbol], limit=260)
        except Exception as error:
            return None, (f"{symbol.qualified}: minute_vwap_missing: {error}",)
        bars = [
            bar
            for bar in result.data.get(symbol.qualified, [])
            if bar.timestamp.astimezone(SHANGHAI_TZ).date() == local_date
            and bar.amount is not None
            and bar.volume > 0
        ]
        total_volume = sum(bar.volume for bar in bars)
        if not bars or total_volume <= 0:
            return None, tuple((*result.warnings, f"{symbol.qualified}: minute_vwap_missing"))
        return (
            sum(float(bar.amount) for bar in bars) / total_volume,
            tuple(result.warnings),
        )

    def _holding_trade_days(self, entry: datetime, moment: datetime) -> int:
        entry_date = entry.astimezone(SHANGHAI_TZ).date()
        current_date = moment.astimezone(SHANGHAI_TZ).date()
        cursor = entry_date + timedelta(days=1)
        days = 0
        while cursor <= current_date:
            if self._calendar.is_trading_day(cursor):
                days += 1
            cursor += timedelta(days=1)
        return days

    def _quote_is_fresh(self, quote: Quote, moment: datetime) -> bool:
        return is_auction_mark_fresh(
            quote.timestamp,
            as_of=moment,
            calendar=self._calendar,
        )
