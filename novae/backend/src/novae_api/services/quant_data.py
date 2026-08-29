from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import json
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo

from novae_api.models.auction import FinalAuctionSnapshot
from novae_api.models.collector import CollectorDataset
from novae_api.models.common import DataProvenance, MarketPhase
from novae_api.models.market import KlineBar, Quote, WencaiSnapshot
from novae_api.providers.astock.symbols import AStockSymbol, normalize_symbol
from novae_api.providers.base import ProviderError, ProviderResult, SourceUnavailable
from novae_api.services.trading_calendar import ChinaTradingCalendar


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
OPEN_AUCTION_START = time(9, 24, 50)
OPEN_AUCTION_END = time(9, 25, 5)


@dataclass(frozen=True, slots=True)
class ExecutionEvidence:
    quote: Quote | None
    can_prove_fill: bool
    trade_state_conflict: bool
    reasons: tuple[str, ...] = ()
    corporate_action_verified: bool = False
    limit_up_locked: bool | None = None
    limit_down_locked: bool | None = None


def _aware_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _boolean(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value in (0, "0", "false", "False"):
        return False
    if value in (1, "1", "true", "True"):
        return True
    return None


def _date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _freshness(source_timestamp: datetime, at: datetime, max_age: timedelta) -> str:
    age = at.astimezone(timezone.utc) - source_timestamp.astimezone(timezone.utc)
    return (
        "fresh"
        if -timedelta(seconds=5) <= age <= max_age
        else "stale"
    )


class QuantDataService:
    """Select verified plugin data first and conservatively fill common gaps."""

    def __init__(
        self,
        batches,
        *,
        fallback_quotes=None,
        fallback_history=None,
        fallback_minutes=None,
        kline_requests=None,
        clock=None,
    ) -> None:
        self._batches = batches
        self._fallback_quotes = fallback_quotes
        self._fallback_history = fallback_history
        self._fallback_minutes = fallback_minutes
        self._kline_requests = kline_requests
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._calendar = ChinaTradingCalendar()

    def _batches_for(self, dataset: CollectorDataset):
        recent = getattr(self._batches, "recent", None)
        if recent is not None:
            return recent(dataset, limit=1000)
        latest = self._batches.latest(dataset)
        return [latest] if latest is not None else []

    def plugin_trading_day(self, day: date) -> bool:
        """Confirm a session when any plugin quote explicitly carries its date."""
        batches = [
            *self._batches_for(CollectorDataset.REALTIME),
            *self._batches_for(CollectorDataset.QUOTE),
        ]
        for batch in batches:
            if batch.provenance.source != "tonghuasun_plugin":
                continue
            for row in batch.items:
                _, values, provenance = self._row_parts(row)
                quote_day = _date(
                    values.get("tradeDate") or values.get("trade_date")
                )
                source_time = _aware_datetime(provenance.get("sourceTimestamp"))
                if quote_day == day and (
                    source_time is None
                    or source_time.astimezone(SHANGHAI_TZ).date() == day
                ):
                    return True
        return False

    def _batches_for_symbols(
        self, dataset: CollectorDataset, symbols: Sequence[AStockSymbol]
    ):
        bulk = getattr(self._batches, "recent_for_symbols", None)
        if bulk is not None:
            return bulk(
                dataset,
                [symbol.qualified for symbol in symbols],
                limit=20,
            )
        scoped = getattr(self._batches, "recent_for_symbol", None)
        if scoped is None:
            return self._batches_for(dataset)
        batches = []
        seen: set[str] = set()
        for symbol in symbols:
            for batch in scoped(dataset, symbol.qualified, limit=20):
                if batch.batch_id not in seen:
                    batches.append(batch)
                    seen.add(batch.batch_id)
        batches.sort(key=lambda batch: batch.captured_at, reverse=True)
        return batches

    def _batches_for_query(self, query_text: str, signal_date: date):
        exact = getattr(self._batches, "for_query_date", None)
        if exact is not None:
            return exact(query_text, signal_date)
        scoped = getattr(self._batches, "recent_for_query", None)
        if scoped is not None:
            return scoped(query_text, limit=20)
        return self._batches_for(CollectorDataset.WENCAI)

    @staticmethod
    def _row_parts(row: dict[str, Any]):
        security = row.get("security")
        values = row.get("values")
        provenance = row.get("provenance")
        return (
            security if isinstance(security, dict) else {},
            values if isinstance(values, dict) else {},
            provenance if isinstance(provenance, dict) else {},
        )

    @staticmethod
    def _provenance(
        raw: dict[str, Any],
        *,
        at: datetime,
        max_age: timedelta,
        source: str = "tonghuasun_plugin",
        fallback_used: bool = False,
    ) -> DataProvenance | None:
        timestamp = _aware_datetime(raw.get("sourceTimestamp"))
        received_at = _aware_datetime(raw.get("receivedAt"))
        if timestamp is None or received_at is None:
            return None
        declared = str(raw.get("freshness") or "unknown")
        freshness = (
            _freshness(timestamp, at, max_age)
            if declared == "fresh"
            else declared
        )
        if freshness not in {"fresh", "stale", "unknown"}:
            freshness = "unknown"
        return DataProvenance(
            source=source,
            source_timestamp=timestamp,
            received_at=received_at,
            freshness=freshness,
            fallback_used=fallback_used,
            trace_id=str(raw.get("traceId") or "") or None,
            plugin_version=str(raw.get("pluginVersion") or "") or None,
        )

    def _plugin_quotes(
        self,
        *,
        at: datetime,
        symbols: Sequence[AStockSymbol],
    ) -> tuple[dict[str, Quote], list[str]]:
        batches = [
            *self._batches_for_symbols(CollectorDataset.REALTIME, symbols),
            *self._batches_for_symbols(CollectorDataset.QUOTE, symbols),
        ]
        batches.sort(key=lambda item: item.captured_at, reverse=True)
        if not batches:
            return {}, ["plugin quote unavailable"]
        quotes: dict[str, Quote] = {}
        warnings: list[str] = []
        for batch in batches:
            for row in batch.items:
                security, values, raw_provenance = self._row_parts(row)
                full_code = str(security.get("fullCode") or "")
                if not full_code or "." not in full_code or full_code in quotes:
                    continue
                provenance = self._provenance(
                    raw_provenance, at=at, max_age=timedelta(seconds=30)
                )
                if provenance is None or provenance.freshness != "fresh":
                    warnings.append(f"stale plugin quote: {full_code}")
                    continue
                code, exchange = full_code.rsplit(".", 1)
                try:
                    volume = _number(values.get("transaction_volume"))
                    amount = _number(values.get("transaction_amount"))
                    quotes[full_code] = Quote(
                        code=code,
                        exchange=exchange,
                        name=str(
                            security.get("name")
                            or values.get("security_name")
                            or code
                        ),
                        price=_number(values.get("latest")),
                        previous_close=_number(values.get("prev_close")),
                        open=_number(values.get("open")),
                        high=_number(values.get("high")),
                        low=_number(values.get("low")),
                        volume=volume,
                        amount=amount,
                        limit_up=_number(values.get("limit_up")),
                        limit_down=_number(values.get("limit_down")),
                        is_suspended=_boolean(values.get("suspended")),
                        trade_date=(
                            _date(values.get("trade_date"))
                            or provenance.source_timestamp.astimezone(
                                SHANGHAI_TZ
                            ).date()
                        ),
                        timestamp=provenance.source_timestamp,
                        provenance=provenance,
                    )
                except ValueError:
                    warnings.append(f"invalid plugin quote: {full_code}")
        return quotes, warnings

    @staticmethod
    def _fallback_quote(quote: Quote, result, *, at: datetime) -> Quote:
        timestamp = quote.timestamp or result.as_of
        return quote.model_copy(
            update={
                "trade_date": quote.trade_date or timestamp.astimezone(SHANGHAI_TZ).date(),
                "is_suspended": (
                    quote.is_suspended
                    if quote.is_suspended is not None
                    else None
                ),
                "provenance": DataProvenance(
                    source=result.source,
                    source_timestamp=timestamp,
                    received_at=at,
                    freshness=_freshness(timestamp, at, timedelta(seconds=30)),
                    fallback_used=True,
                )
            }
        )

    def _fetch_fallback_quotes(
        self, symbols: Sequence[AStockSymbol], *, at: datetime
    ) -> tuple[dict[str, Quote], tuple[str, ...]]:
        if self._fallback_quotes is None or not symbols:
            return {}, ()
        try:
            result = self._fallback_quotes.fetch_quotes(symbols)
        except ProviderError as error:
            name = getattr(self._fallback_quotes, "name", "fallback")
            return {}, (f"{name}: {error}",)
        return (
            {
                key: self._fallback_quote(value, result, at=at)
                for key, value in result.data.items()
            },
            result.warnings,
        )

    @staticmethod
    def _merge_quote(plugin: Quote, fallback: Quote) -> Quote:
        if fallback.provenance is None:
            return plugin
        common_fields = (
            "price",
            "pct",
            "volume",
            "amount",
            "turnover",
            "previous_close",
            "open",
            "high",
            "low",
            "pe_ttm",
            "pe_static",
            "pb",
            "market_cap",
            "float_market_cap",
            "limit_up",
            "limit_down",
            "volume_ratio",
            "amplitude",
            "is_suspended",
            "trade_date",
        )
        stable_fields = {"previous_close", "limit_up", "limit_down"}
        stable_session = bool(
            plugin.trade_date
            and fallback.trade_date == plugin.trade_date
            and fallback.provenance.source_timestamp.astimezone(SHANGHAI_TZ).date()
            == plugin.trade_date
        )
        updates = {}
        for field in common_fields:
            if getattr(plugin, field) is not None or getattr(fallback, field) is None:
                continue
            if (
                fallback.provenance.freshness == "fresh"
                or (field in stable_fields and stable_session)
            ):
                updates[field] = getattr(fallback, field)
        if updates and plugin.provenance is not None:
            price_from_fallback = plugin.price is None and fallback.price is not None
            updates["provenance"] = (
                DataProvenance(
                    source=f"{plugin.provenance.source}+{fallback.provenance.source}",
                    source_timestamp=fallback.provenance.source_timestamp,
                    received_at=max(
                        plugin.provenance.received_at,
                        fallback.provenance.received_at,
                    ),
                    freshness=fallback.provenance.freshness,
                    fallback_used=True,
                    trace_id=plugin.provenance.trace_id,
                    plugin_version=plugin.provenance.plugin_version,
                    fallback_source=fallback.provenance.source,
                    fallback_source_timestamp=fallback.provenance.source_timestamp,
                )
                if price_from_fallback
                else plugin.provenance.model_copy(update={
                    "fallback_used": True,
                    "fallback_source": fallback.provenance.source,
                    "fallback_source_timestamp": fallback.provenance.source_timestamp,
                })
            )
        return plugin.model_copy(update=updates)

    def quotes(
        self, symbols: Sequence[AStockSymbol], *, at: datetime
    ) -> ProviderResult[dict[str, Quote]]:
        requested = {symbol.qualified: symbol for symbol in symbols}
        plugin, warnings = self._plugin_quotes(
            at=at, symbols=list(requested.values())
        )
        fallback, fallback_warnings = self._fetch_fallback_quotes(
            list(requested.values()), at=at
        )
        selected: dict[str, Quote] = {}
        for key in requested:
            plugin_quote = plugin.get(key)
            fallback_quote = fallback.get(key)
            if plugin_quote is not None and fallback_quote is not None:
                selected[key] = self._merge_quote(plugin_quote, fallback_quote)
            elif plugin_quote is not None:
                selected[key] = plugin_quote
            elif fallback_quote is not None:
                selected[key] = fallback_quote
        warnings.extend(fallback_warnings)
        unresolved = sorted(set(requested) - set(selected))
        if unresolved:
            warnings.append(f"unresolved quotes: {', '.join(unresolved)}")
        sources = list(
            dict.fromkeys(
                quote.provenance.source
                for quote in selected.values()
                if quote.provenance is not None
            )
        )
        if any(
            quote.provenance is not None and quote.provenance.fallback_used
            for quote in selected.values()
        ):
            for quote in fallback.values():
                if (
                    quote.provenance is not None
                    and quote.provenance.source not in sources
                ):
                    sources.append(quote.provenance.source)
        timestamps = [
            quote.provenance.source_timestamp
            for quote in selected.values()
            if quote.provenance is not None
        ]
        return ProviderResult(
            source="+".join(sources) or "none",
            as_of=max(timestamps, default=at),
            data=selected,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    @staticmethod
    def _limit_state(quote: Quote) -> str | None:
        if quote.price is None:
            return None
        if quote.limit_up is not None and quote.price >= quote.limit_up * 0.999:
            return "limit_up"
        if quote.limit_down is not None and quote.price <= quote.limit_down * 1.001:
            return "limit_down"
        if quote.limit_up is not None or quote.limit_down is not None:
            return "normal"
        return None

    @classmethod
    def _trade_state_conflict(cls, left: Quote, right: Quote) -> bool:
        if (
            left.provenance is None
            or right.provenance is None
            or left.provenance.freshness != "fresh"
            or right.provenance.freshness != "fresh"
        ):
            return False
        pairs = (
            (left.is_suspended, right.is_suspended),
            (left.trade_date, right.trade_date),
            (cls._limit_state(left), cls._limit_state(right)),
        )
        if any(a is not None and b is not None and a != b for a, b in pairs):
            return True
        if left.price is not None and right.price is not None:
            tolerance = max(0.01, max(left.price, right.price) * 0.002)
            if abs(left.price - right.price) > tolerance:
                return True
        source_gap = abs(
            left.provenance.source_timestamp - right.provenance.source_timestamp
        )
        return source_gap > timedelta(seconds=5)

    def execution_evidence(
        self, symbol: AStockSymbol, *, at: datetime
    ) -> ExecutionEvidence:
        plugin, warnings = self._plugin_quotes(at=at, symbols=[symbol])
        plugin_quote = plugin.get(symbol.qualified)
        fallback, fallback_warnings = self._fetch_fallback_quotes([symbol], at=at)
        fallback_quote = fallback.get(symbol.qualified)
        return self._build_execution_evidence(
            plugin_quote, fallback_quote, at=at,
            reasons=[*warnings, *fallback_warnings],
        )

    def execution_evidence_for_event(
        self, row: dict[str, Any], *, at: datetime
    ) -> ExecutionEvidence:
        """Evaluate one exact WS event, never a later row from its batch."""
        security, values, raw_provenance = self._row_parts(row)
        full_code = str(security.get("fullCode") or row.get("fullCode") or "")
        plugin_quote = None
        warnings: list[str] = []
        provenance = self._provenance(
            raw_provenance, at=at, max_age=timedelta(seconds=30)
        )
        if full_code and provenance is not None:
            code, exchange = full_code.rsplit(".", 1)
            try:
                plugin_quote = Quote(
                    code=code, exchange=exchange,
                    name=str(security.get("name") or values.get("security_name") or code),
                    price=_number(values.get("latest") or values.get("price")),
                    previous_close=_number(values.get("prev_close")),
                    open=_number(values.get("open")), high=_number(values.get("high")),
                    low=_number(values.get("low")),
                    volume=_number(values.get("transaction_volume") or values.get("volume")),
                    amount=_number(values.get("transaction_amount")),
                    limit_up=_number(values.get("limit_up")),
                    limit_down=_number(values.get("limit_down")),
                    is_suspended=_boolean(values.get("suspended")),
                    trade_date=_date(values.get("trade_date")) or provenance.source_timestamp.astimezone(SHANGHAI_TZ).date(),
                    timestamp=provenance.source_timestamp, provenance=provenance,
                )
            except (TypeError, ValueError):
                warnings.append(f"invalid plugin quote: {full_code}")
        symbol = normalize_symbol(full_code)
        fallback, fallback_warnings = self._fetch_fallback_quotes([symbol], at=at)
        return self._build_execution_evidence(
            plugin_quote, fallback.get(full_code), at=at,
            reasons=[*warnings, *fallback_warnings],
        )

    def _feed_backfill_required(self, full_code: str | None) -> bool:
        database = getattr(self._batches, "database", None)
        if database is None:
            return False
        with database.connection() as connection:
            row = connection.execute(
                """
                SELECT backfill_required, required_codes_json
                FROM realtime_feed_state WHERE singleton = 1
                """
            ).fetchone()
        if not row or not row["backfill_required"]:
            return False
        required = set(json.loads(row["required_codes_json"] or "[]"))
        return not required or full_code is None or full_code in required

    def _build_execution_evidence(
        self,
        plugin_quote: Quote | None,
        fallback_quote: Quote | None,
        *,
        at: datetime,
        reasons: list[str],
    ) -> ExecutionEvidence:
        conflict = bool(
            plugin_quote
            and fallback_quote
            and self._trade_state_conflict(plugin_quote, fallback_quote)
        )
        selected = (
            self._merge_quote(plugin_quote, fallback_quote)
            if plugin_quote is not None and fallback_quote is not None
            else plugin_quote or fallback_quote
        )
        if conflict:
            reasons.append("trade state conflict")
        full_code = (
            f"{selected.code}.{selected.exchange}" if selected is not None else None
        )
        feed_blocked = self._feed_backfill_required(full_code)
        if feed_blocked:
            reasons.append("realtime feed requires REST backfill")
        local_trade_date = at.astimezone(SHANGHAI_TZ).date()
        trade_state_complete = bool(
            selected
            and selected.is_suspended is not None
            and selected.trade_date == local_trade_date
            and selected.limit_up is not None
            and selected.limit_down is not None
        )
        if selected is not None and not trade_state_complete:
            reasons.append("trade state incomplete")
        can_prove = bool(
            selected
            and selected.price is not None
            and selected.provenance
            and selected.provenance.freshness == "fresh"
            and selected.is_suspended is False
            and trade_state_complete
            and not conflict
            and not feed_blocked
        )
        return ExecutionEvidence(selected, can_prove, conflict, tuple(reasons))

    def daily_bars(
        self, symbol: AStockSymbol, *, end_date: date, limit: int
    ) -> ProviderResult[list[KlineBar]]:
        if self._kline_requests is not None:
            try:
                self._kline_requests.request(
                    symbol.qualified,
                    period=7,
                    requested_at=self._clock(),
                )
            except sqlite3.Error:
                pass
        batches = self._batches_for_symbols(CollectorDataset.CANDLE, [symbol])
        bars: list[KlineBar] = []
        seen_timestamps: set[datetime] = set()
        at = datetime.combine(end_date, datetime.max.time(), SHANGHAI_TZ)
        for batch in batches:
            for row in batch.items:
                if row.get("period") not in (None, 7, "7"):
                    continue
                security, values, raw_provenance = self._row_parts(row)
                if security.get("fullCode") != symbol.qualified:
                    continue
                timestamp = _aware_datetime(raw_provenance.get("sourceTimestamp"))
                if timestamp is None or timestamp.astimezone(SHANGHAI_TZ).date() > end_date:
                    continue
                if timestamp in seen_timestamps:
                    continue
                provenance = self._provenance(
                    raw_provenance, at=at, max_age=timedelta(days=7)
                )
                try:
                    bars.append(
                        KlineBar(
                            timestamp=timestamp,
                            open=float(values["open"]),
                            high=float(values["high"]),
                            low=float(values["low"]),
                            close=float(values["close"]),
                            volume=float(values["volume"]),
                            amount=_number(values.get("amount")),
                            provenance=provenance,
                        )
                    )
                    seen_timestamps.add(timestamp)
                except (KeyError, TypeError, ValueError):
                    continue
        bars.sort(key=lambda bar: bar.timestamp)
        complete = bool(
            len(bars) >= limit
            and bars[-1].timestamp.astimezone(SHANGHAI_TZ).date() == end_date
        )
        if complete:
            return ProviderResult(
                source="tonghuasun_plugin", as_of=bars[-1].timestamp,
                data=bars[-limit:],
            )
        if self._fallback_history is not None:
            try:
                result = self._fallback_history.fetch_daily(symbol, limit=limit)
            except ProviderError as error:
                return ProviderResult(
                    source="tonghuasun_plugin" if bars else "none",
                    as_of=bars[-1].timestamp if bars else at,
                    data=bars[-limit:],
                    warnings=(f"fallback history: {error}",),
                )
            combined: dict[date, KlineBar] = {}
            for bar in result.data:
                bar_date = bar.timestamp.astimezone(SHANGHAI_TZ).date()
                if bar_date > end_date:
                    continue
                combined[bar_date] = bar.model_copy(
                    update={
                        "provenance": DataProvenance(
                            source=result.source,
                            source_timestamp=bar.timestamp,
                            received_at=at,
                            freshness="fresh",
                            fallback_used=True,
                        )
                    }
                )
            for bar in bars:
                combined[bar.timestamp.astimezone(SHANGHAI_TZ).date()] = bar
            merged = [combined[key] for key in sorted(combined)]
            if (
                not merged
                or merged[-1].timestamp.astimezone(SHANGHAI_TZ).date()
                != end_date
            ):
                return ProviderResult(
                    source="none",
                    as_of=result.as_of,
                    data=[],
                    warnings=("daily candle does not cover expected session",),
                )
            sources = (
                "tonghuasun_plugin+" + result.source if bars else result.source
            )
            warnings = ["plugin daily candle incomplete", *result.warnings]
            if len(merged) < limit:
                warnings.append(
                    f"daily candle history incomplete: {len(merged)} of {limit}"
                )
            return ProviderResult(
                source=sources,
                as_of=merged[-1].timestamp if merged else result.as_of,
                data=merged[-limit:],
                warnings=tuple(warnings),
            )
        return ProviderResult(
            source="none", as_of=at, data=[],
            warnings=("plugin daily candle incomplete",),
        )

    def minute_bars(
        self,
        symbols: Sequence[AStockSymbol],
        *,
        at: datetime,
        limit: int,
    ) -> ProviderResult[dict[str, list[KlineBar]]]:
        """Read plugin period=2 bars first and queue missing/freshening work."""
        if at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("minute K-line clock must be timezone-aware")
        if not 20 <= limit <= 800:
            raise ValueError("minute K-line limit must be between 20 and 800")
        requested = list(dict.fromkeys(symbols))
        if not requested:
            return ProviderResult(source="tonghuasun_plugin", as_of=at, data={})

        warnings: list[str] = []
        if self._kline_requests is not None:
            for symbol in requested:
                try:
                    self._kline_requests.request(
                        symbol.qualified, period=2, requested_at=at
                    )
                except sqlite3.Error as error:
                    warnings.append(
                        f"{symbol.qualified}: minute K-line request queue unavailable: {error}"
                    )

        rows: dict[str, list[KlineBar]] = {}
        seen: dict[str, set[datetime]] = {
            symbol.qualified: set() for symbol in requested
        }
        batches = self._batches_for_symbols(CollectorDataset.CANDLE, requested)
        for batch in batches:
            for row in batch.items:
                if row.get("period") not in (2, "2"):
                    continue
                security, values, raw_provenance = self._row_parts(row)
                full_code = str(security.get("fullCode") or "")
                if full_code not in seen:
                    continue
                timestamp = (
                    _aware_datetime(row.get("timestampUtc"))
                    or _aware_datetime(raw_provenance.get("sourceTimestamp"))
                )
                if timestamp is None or timestamp in seen[full_code]:
                    continue
                provenance = self._provenance(
                    raw_provenance, at=at, max_age=timedelta(days=7)
                )
                try:
                    bar = KlineBar(
                        timestamp=timestamp,
                        open=float(values["open"]),
                        high=float(values["high"]),
                        low=float(values["low"]),
                        close=float(values["close"]),
                        volume=float(values["volume"]),
                        amount=_number(values.get("amount")),
                        provenance=provenance,
                    )
                except (KeyError, TypeError, ValueError):
                    continue
                rows.setdefault(full_code, []).append(bar)
                seen[full_code].add(timestamp)
        for bars in rows.values():
            bars.sort(key=lambda bar: bar.timestamp)

        moment = self._calendar.inspect(at)
        target_date = (
            moment.previous_trade_date
            if moment.phase is MarketPhase.PRE_MARKET
            else moment.trade_date
        )
        missing = [
            symbol
            for symbol in requested
            if not any(
                bar.timestamp.astimezone(SHANGHAI_TZ).date() == target_date
                for bar in rows.get(symbol.qualified, ())
            )
        ]
        plugin_present = bool(rows)
        fallback_source = ""
        if missing and self._fallback_minutes is not None:
            try:
                fallback = self._fallback_minutes.fetch_many(missing, limit=limit)
            except ProviderError as error:
                warnings.append(f"fallback minute K-line: {error}")
            else:
                fallback_source = fallback.source
                warnings.extend(fallback.warnings)
                for symbol in missing:
                    fallback_bars = fallback.data.get(symbol.qualified)
                    if fallback_bars:
                        rows[symbol.qualified] = list(fallback_bars)[-limit:]

        unresolved = [
            symbol.qualified for symbol in requested if symbol.qualified not in rows
        ]
        if unresolved:
            warnings.append(
                f"{len(unresolved)} symbols have no minute K-line while plugin collection is pending"
            )
        if not rows:
            raise SourceUnavailable("plugin and fallback minute K-line unavailable")
        times = [bar.timestamp for bars in rows.values() for bar in bars]
        source = (
            f"tonghuasun_plugin+{fallback_source}"
            if plugin_present and fallback_source
            else "tonghuasun_plugin" if plugin_present else fallback_source or "none"
        )
        return ProviderResult(
            source=source,
            as_of=max(times) if times else at,
            data={key: value[-limit:] for key, value in rows.items()},
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def industry_names(
        self, symbols: Sequence[AStockSymbol]
    ) -> dict[str, str]:
        """Return newest plugin industry labels for the requested securities."""
        requested = list(dict.fromkeys(symbols))
        batches = self._batches_for_symbols(
            CollectorDataset.CLASSIFICATION, requested
        )
        result: dict[str, str] = {}
        for batch in batches:
            for row in batch.items:
                if row.get("classificationKind") != "industry":
                    continue
                security, values, _ = self._row_parts(row)
                full_code = str(
                    security.get("fullCode") or row.get("fullCode") or ""
                )
                if not full_code or full_code in result:
                    continue
                raw = next((
                    value for value in (
                        values.get("industry_name"),
                        values.get("industryName"),
                        values.get("industry"),
                        values.get("name"),
                        row.get("industryName"),
                        row.get("industry"),
                        row.get("name"),
                        row.get("title"),
                    )
                    if isinstance(value, str) and value.strip()
                ), None)
                if raw is not None:
                    result[full_code] = raw.strip()
        return result

    def wencai_snapshot(
        self, query_text: str, *, signal_date: date
    ) -> WencaiSnapshot:
        batches = self._batches_for_query(query_text, signal_date)
        if not batches:
            signal_boundary = datetime.combine(
                signal_date, datetime.max.time(), SHANGHAI_TZ
            )
            return WencaiSnapshot(
                query_text=query_text, signal_date=signal_date, rows=[],
                source="tonghuasun_plugin", source_timestamp=signal_boundary,
                freshness="unknown",
            )
        newest_matching = None
        for batch in batches:
            matching = [
                row
                for row in batch.items
                if row.get("queryText") == query_text
            ]
            if not matching:
                continue
            if newest_matching is None:
                newest_matching = batch
            exact_batch = batch.captured_at.astimezone(SHANGHAI_TZ).date() == signal_date
            if not exact_batch:
                continue
            valid_rows = []
            valid_evidence = False
            unknown = False
            for row in matching:
                _, _, raw = self._row_parts(row)
                timestamp = _aware_datetime(raw.get("sourceTimestamp"))
                declared = str(raw.get("freshness") or "unknown")
                exact_item = bool(
                    timestamp
                    and timestamp.astimezone(SHANGHAI_TZ).date() == signal_date
                )
                if exact_item and declared == "fresh":
                    valid_evidence = True
                    result_meta = row.get("resultMeta")
                    empty = isinstance(result_meta, dict) and result_meta.get("empty")
                    if not empty:
                        valid_rows.append(row)
                elif declared == "unknown":
                    unknown = True
            return WencaiSnapshot(
                query_text=query_text, signal_date=signal_date,
                rows=valid_rows, source="tonghuasun_plugin",
                source_timestamp=batch.captured_at,
                freshness=(
                    "fresh" if valid_evidence else "unknown" if unknown else "stale"
                ),
                trace_id=batch.provenance.trace_id,
            )
        return WencaiSnapshot(
            query_text=query_text, signal_date=signal_date, rows=[],
            source="tonghuasun_plugin",
            source_timestamp=(newest_matching or batches[0]).captured_at,
            freshness="stale" if newest_matching is not None else "unknown",
            trace_id=(newest_matching or batches[0]).provenance.trace_id,
        )

    def auction_snapshot(
        self, symbols: Sequence[AStockSymbol], *, at: datetime
    ) -> ProviderResult[dict[str, FinalAuctionSnapshot]]:
        requested = {symbol.qualified for symbol in symbols}
        batches = self._batches_for_symbols(CollectorDataset.AUCTION, symbols)
        if not batches:
            return ProviderResult(
                source="tonghuasun_plugin", as_of=at, data={},
                warnings=("plugin-exclusive auction unavailable",),
            )
        snapshots: dict[str, FinalAuctionSnapshot] = {}
        fallback, fallback_warnings = self._fetch_fallback_quotes(symbols, at=at)
        warnings: list[str] = list(fallback_warnings)
        for batch in batches:
            for row in batch.items:
                security, values, raw_provenance = self._row_parts(row)
                full_code = str(security.get("fullCode") or "")
                if full_code not in requested or full_code in snapshots:
                    continue
                provenance = self._provenance(
                    raw_provenance, at=at, max_age=timedelta(seconds=5)
                )
                if provenance is None or provenance.freshness != "fresh":
                    warnings.append(f"stale plugin auction: {full_code}")
                    continue
                local_source = provenance.source_timestamp.astimezone(SHANGHAI_TZ)
                if (
                    str(values.get("phase") or "").lower() != "open"
                    or not OPEN_AUCTION_START
                    <= local_source.time()
                    <= OPEN_AUCTION_END
                ):
                    warnings.append(f"outside opening auction window: {full_code}")
                    continue
                common = fallback.get(full_code)
                if (
                    common is None
                    or common.provenance is None
                    or common.provenance.freshness != "fresh"
                    or common.previous_close is None
                    or common.limit_up is None
                    or common.trade_date
                    != provenance.source_timestamp.astimezone(SHANGHAI_TZ).date()
                ):
                    warnings.append(f"incomplete common auction fields: {full_code}")
                    continue
                try:
                    price = float(values["indicative_price"])
                    volume = float(values["matched_volume"])
                    if volume <= 0:
                        raise ValueError("matched auction volume must be positive")
                    snapshots[full_code] = FinalAuctionSnapshot(
                        trade_date=provenance.source_timestamp.astimezone(
                            SHANGHAI_TZ
                        ).date(),
                        source_timestamp=provenance.source_timestamp,
                        price=price,
                        previous_close=common.previous_close,
                        limit_up=common.limit_up,
                        volume=volume,
                        amount=price * volume,
                        source="tonghuasun_plugin+fallback",
                    )
                except (KeyError, TypeError, ValueError):
                    warnings.append(f"incomplete plugin auction: {full_code}")
        if not snapshots:
            warnings.append("plugin-exclusive auction unavailable")
        accepted_sources = sorted({item.source for item in snapshots.values()})
        accepted_timestamps = [
            item.source_timestamp for item in snapshots.values()
        ]
        return ProviderResult(
            source="+".join(accepted_sources) if accepted_sources else "tonghuasun_plugin",
            as_of=max(accepted_timestamps) if accepted_timestamps else at,
            data=snapshots, warnings=tuple(dict.fromkeys(warnings)),
        )
