import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from novae_api.models.signals import (
    DragonTigerSummary,
    SignalSnapshot,
    UnlockSummary,
)
from novae_api.providers.astock.eastmoney import (
    EASTMONEY_BOARD_URL,
    EastmoneyClient,
)
from novae_api.providers.astock.symbols import (
    AStockSymbol,
    Exchange,
    InstrumentKind,
    normalize_symbol,
)
from novae_api.providers.base import (
    MalformedProviderResponse,
    ProviderError,
    ProviderResult,
    SourceUnavailable,
)

ASTOCK_FILTER = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
SIGNAL_FIELDS = "f2,f3,f12,f14,f62,f100,f184"
EASTMONEY_BATCH_SIGNAL_URL = "https://push2.eastmoney.com/api/qt/ulist.np/get"
EASTMONEY_DATACENTER_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
DRAGON_TIGER_REPORT = "RPT_DAILYBILLBOARD_DETAILSNEW"
DRAGON_TIGER_BUY_REPORT = "RPT_BILLBOARD_DAILYDETAILSBUY"
DRAGON_TIGER_SELL_REPORT = "RPT_BILLBOARD_DAILYDETAILSSELL"
UNLOCK_REPORT = "RPT_LIFT_STAGE"


def _number(value) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _text(value) -> str | None:
    text = str(value or "").strip()
    return text if text not in {"", "-", "--"} else None


def _date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _qualified_equity(code_value) -> str | None:
    code = str(code_value or "").strip()
    if len(code) != 6 or not code.isdigit():
        return None
    try:
        symbol = normalize_symbol(code)
    except ValueError:
        return None
    if (
        symbol.exchange not in {Exchange.SHANGHAI, Exchange.SHENZHEN}
        or symbol.kind is not InstrumentKind.EQUITY
    ):
        return None
    return symbol.qualified


@dataclass(frozen=True, slots=True)
class _DragonTigerEvent:
    trading_date: date
    net_buy: float
    turnover: float | None


class EastmoneySignalSnapshotProvider:
    name = "eastmoney-push2"

    def __init__(
        self,
        *,
        client: EastmoneyClient | None = None,
        page_size: int = 500,
        batch_size: int = 50,
        ttl_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not 1 <= page_size <= 5_000:
            raise ValueError("page_size must be between 1 and 5000")
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be positive")
        if not 1 <= batch_size <= 100:
            raise ValueError("batch_size must be between 1 and 100")
        self._client = client or EastmoneyClient()
        self._owns_client = client is None
        self._page_size = page_size
        self._batch_size = batch_size
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._cached_result: ProviderResult[dict[str, SignalSnapshot]] | None = None
        self._cache_expires_at = 0.0
        self._candidate_cache: dict[
            tuple[str, ...],
            tuple[float, ProviderResult[dict[str, SignalSnapshot]]],
        ] = {}

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch(
        self,
        symbols: list[AStockSymbol] | None = None,
        *,
        force_refresh: bool = False,
    ) -> ProviderResult[dict[str, SignalSnapshot]]:
        if symbols is not None:
            return self._fetch_candidates(symbols, force_refresh=force_refresh)
        if (
            not force_refresh
            and self._cached_result is not None
            and self._clock() < self._cache_expires_at
        ):
            return self._cached_result

        snapshots: dict[str, SignalSnapshot] = {}
        warnings: list[str] = []
        page_number = 1
        seen_rows = 0
        total: int | None = None

        while total is None or seen_rows < total:
            payload = self._client.get_json(
                EASTMONEY_BOARD_URL,
                params={
                    "pn": str(page_number),
                    "pz": str(self._page_size),
                    "po": "1",
                    "np": "1",
                    "fltt": "2",
                    "invt": "2",
                    "fid": "f12",
                    "fs": ASTOCK_FILTER,
                    "fields": SIGNAL_FIELDS,
                },
            )
            data = payload.get("data")
            if not isinstance(data, dict):
                raise MalformedProviderResponse(
                    "eastmoney signal snapshot data must be an object"
                )
            raw_rows = data.get("diff")
            if not isinstance(raw_rows, list):
                raise MalformedProviderResponse(
                    "eastmoney signal snapshot rows must be a list"
                )
            try:
                total = max(0, int(data.get("total") or len(raw_rows)))
            except (TypeError, ValueError):
                total = len(raw_rows)

            for raw in raw_rows:
                snapshot = self._map_row(raw)
                if snapshot is None:
                    warnings.append("eastmoney skipped malformed signal row")
                    continue
                snapshots[snapshot.qualified] = snapshot

            seen_rows += len(raw_rows)
            if not raw_rows or len(raw_rows) < self._page_size:
                break
            page_number += 1

        if not snapshots:
            raise SourceUnavailable("eastmoney returned no usable signal snapshot")

        result = ProviderResult(
            source=self.name,
            as_of=self._now(),
            data=snapshots,
            warnings=tuple(dict.fromkeys(warnings)),
        )
        self._cached_result = result
        self._cache_expires_at = self._clock() + self._ttl_seconds
        return result

    def _fetch_candidates(
        self,
        symbols: list[AStockSymbol],
        *,
        force_refresh: bool,
    ) -> ProviderResult[dict[str, SignalSnapshot]]:
        unique = list(dict.fromkeys(symbols))
        cache_key = tuple(sorted(symbol.qualified for symbol in unique))
        cached = self._candidate_cache.get(cache_key)
        if (
            not force_refresh
            and cached is not None
            and self._clock() < cached[0]
        ):
            return cached[1]

        snapshots: dict[str, SignalSnapshot] = {}
        warnings: list[str] = []
        for offset in range(0, len(unique), self._batch_size):
            batch = unique[offset : offset + self._batch_size]
            payload = self._client.get_json(
                EASTMONEY_BATCH_SIGNAL_URL,
                params={
                    "fltt": "2",
                    "invt": "2",
                    "secids": ",".join(
                        symbol.eastmoney_secid for symbol in batch
                    ),
                    "fields": SIGNAL_FIELDS,
                },
            )
            data = payload.get("data")
            raw_rows = data.get("diff") if isinstance(data, dict) else None
            if not isinstance(raw_rows, list):
                raise MalformedProviderResponse(
                    "eastmoney candidate signal rows must be a list"
                )
            for raw in raw_rows:
                snapshot = self._map_row(raw)
                if snapshot is None:
                    warnings.append("eastmoney skipped malformed candidate signal row")
                    continue
                snapshots[snapshot.qualified] = snapshot

        missing = [
            symbol.qualified
            for symbol in unique
            if symbol.qualified not in snapshots
        ]
        if missing:
            warnings.append(
                f"eastmoney missing candidate signals: {', '.join(missing[:10])}"
            )
        if unique and not snapshots:
            raise SourceUnavailable("eastmoney returned no candidate signals")
        result = ProviderResult(
            source=self.name,
            as_of=self._now(),
            data=snapshots,
            warnings=tuple(dict.fromkeys(warnings)),
        )
        self._candidate_cache[cache_key] = (
            self._clock() + self._ttl_seconds,
            result,
        )
        return result

    @staticmethod
    def _map_row(raw) -> SignalSnapshot | None:
        if not isinstance(raw, dict):
            return None
        code = str(raw.get("f12") or "").strip()
        name = _text(raw.get("f14"))
        if len(code) != 6 or not code.isdigit() or name is None:
            return None
        try:
            symbol = normalize_symbol(code)
        except ValueError:
            return None
        if (
            symbol.exchange not in {Exchange.SHANGHAI, Exchange.SHENZHEN}
            or symbol.kind is not InstrumentKind.EQUITY
        ):
            return None
        return SignalSnapshot(
            code=code,
            exchange=symbol.exchange.value,
            name=name,
            industry=_text(raw.get("f100")),
            price=_number(raw.get("f2")),
            pct=_number(raw.get("f3")),
            main_net_inflow=_number(raw.get("f62")),
            main_net_ratio=_number(raw.get("f184")),
        )


class EastmoneyRiskSnapshotProvider:
    name = "eastmoney-datacenter"

    def __init__(
        self,
        *,
        client: EastmoneyClient | None = None,
        page_size: int = 500,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not 1 <= page_size <= 5_000:
            raise ValueError("page_size must be between 1 and 5000")
        self._client = client or EastmoneyClient()
        self._owns_client = client is None
        self._page_size = page_size
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._dragon_cache: dict[
            tuple[date, date], ProviderResult[dict[str, DragonTigerSummary]]
        ] = {}
        self._targeted_dragon_cache: dict[
            tuple[date, date, tuple[str, ...]],
            ProviderResult[dict[str, DragonTigerSummary]],
        ] = {}
        self._unlock_cache: dict[
            date, ProviderResult[dict[str, UnlockSummary]]
        ] = {}

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_dragon_tiger(
        self,
        start_date: date,
        end_date: date,
    ) -> ProviderResult[dict[str, DragonTigerSummary]]:
        if start_date > end_date:
            raise ValueError("start_date cannot be after end_date")
        cache_key = (start_date, end_date)
        if cache_key in self._dragon_cache:
            return self._dragon_cache[cache_key]

        rows = self._fetch_datacenter(
            report_name=DRAGON_TIGER_REPORT,
            filter_value=(
                f"(TRADE_DATE>='{start_date.isoformat()}')"
                f"(TRADE_DATE<='{end_date.isoformat()}')"
            ),
            sort_columns="TRADE_DATE,BILLBOARD_NET_AMT",
            sort_types="-1,-1",
        )
        events: dict[str, dict[date, _DragonTigerEvent]] = {}
        reasons: dict[str, list[str]] = {}
        warnings: list[str] = []
        for raw in rows:
            raw_code = str(raw.get("SECURITY_CODE") or "").strip()
            key = _qualified_equity(raw_code)
            trading_date = _date(raw.get("TRADE_DATE"))
            net_buy = _number(raw.get("BILLBOARD_NET_AMT"))
            if key is None:
                if len(raw_code) == 6 and raw_code.isdigit():
                    continue
                warnings.append("eastmoney skipped malformed dragon tiger row")
                continue
            if trading_date is None or net_buy is None:
                warnings.append("eastmoney skipped malformed dragon tiger row")
                continue
            event = _DragonTigerEvent(
                trading_date=trading_date,
                net_buy=net_buy,
                turnover=_number(raw.get("TURNOVERRATE")),
            )
            existing = events.setdefault(key, {}).get(trading_date)
            if existing is None or abs(event.net_buy) > abs(existing.net_buy):
                events[key][trading_date] = event
            reason = _text(raw.get("EXPLANATION"))
            if reason and reason not in reasons.setdefault(key, []):
                reasons[key].append(reason)

        summaries: dict[str, DragonTigerSummary] = {}
        for key, daily_events in events.items():
            ordered = sorted(
                daily_events.values(),
                key=lambda event: event.trading_date,
                reverse=True,
            )
            latest = ordered[0]
            net_buy = sum(event.net_buy for event in ordered)
            anomaly = (
                len(ordered) >= 3 and net_buy < 0
            ) or (
                latest.net_buy < 0
                and latest.turnover is not None
                and latest.turnover >= 20
            )
            summaries[key] = DragonTigerSummary(
                latest_date=latest.trading_date,
                appearances_20d=len(ordered),
                net_buy=net_buy,
                turnover=latest.turnover,
                reasons=reasons.get(key, []),
                anomaly=anomaly,
            )

        result = ProviderResult(
            source=self.name,
            as_of=self._now(),
            data=summaries,
            warnings=tuple(dict.fromkeys(warnings)),
        )
        self._dragon_cache[cache_key] = result
        return result

    def fetch_dragon_tiger_for(
        self,
        start_date: date,
        end_date: date,
        symbols: list[AStockSymbol],
    ) -> ProviderResult[dict[str, DragonTigerSummary]]:
        requested = tuple(sorted({symbol.qualified for symbol in symbols}))
        cache_key = (start_date, end_date, requested)
        cached = self._targeted_dragon_cache.get(cache_key)
        if cached is not None:
            return cached

        aggregate = self.fetch_dragon_tiger(start_date, end_date)
        rows: dict[str, DragonTigerSummary] = {}
        warnings = list(aggregate.warnings)
        for key in requested:
            summary = aggregate.data.get(key)
            if summary is None:
                continue
            code = key.split(".", 1)[0]
            try:
                institutional_net = self._fetch_institutional_net(
                    code,
                    summary.latest_date,
                )
            except ProviderError as error:
                institutional_net = None
                warnings.append(f"{code} 龙虎榜机构席位不可用: {error}")
            rows[key] = summary.model_copy(
                update={"institutional_net": institutional_net}
            )

        result = ProviderResult(
            source=self.name,
            as_of=aggregate.as_of,
            data=rows,
            warnings=tuple(dict.fromkeys(warnings)),
        )
        self._targeted_dragon_cache[cache_key] = result
        return result

    def _fetch_institutional_net(self, code: str, trading_date: date) -> float:
        filter_value = (
            f"(TRADE_DATE='{trading_date.isoformat()}')"
            f'(SECURITY_CODE="{code}")'
        )
        buy_rows = self._fetch_datacenter(
            report_name=DRAGON_TIGER_BUY_REPORT,
            filter_value=filter_value,
            sort_columns="BUY",
            sort_types="-1",
        )
        sell_rows = self._fetch_datacenter(
            report_name=DRAGON_TIGER_SELL_REPORT,
            filter_value=filter_value,
            sort_columns="SELL",
            sort_types="-1",
        )
        institutional_buy = sum(
            _number(row.get("BUY")) or 0
            for row in buy_rows
            if str(row.get("OPERATEDEPT_CODE") or "") == "0"
        )
        institutional_sell = sum(
            _number(row.get("SELL")) or 0
            for row in sell_rows
            if str(row.get("OPERATEDEPT_CODE") or "") == "0"
        )
        return institutional_buy - institutional_sell

    def fetch_unlocks(
        self,
        trade_date: date,
    ) -> ProviderResult[dict[str, UnlockSummary]]:
        if trade_date in self._unlock_cache:
            return self._unlock_cache[trade_date]
        end_date = trade_date + timedelta(days=90)
        rows = self._fetch_datacenter(
            report_name=UNLOCK_REPORT,
            filter_value=(
                f"(FREE_DATE>='{trade_date.isoformat()}')"
                f"(FREE_DATE<='{end_date.isoformat()}')"
            ),
            sort_columns="FREE_DATE",
            sort_types="1",
        )
        grouped: dict[str, list[tuple[date, float, dict]]] = {}
        warnings: list[str] = []
        for raw in rows:
            raw_code = str(raw.get("SECURITY_CODE") or "").strip()
            key = _qualified_equity(raw_code)
            free_date = _date(raw.get("FREE_DATE"))
            ratio = _number(raw.get("FREE_RATIO"))
            if key is None:
                if len(raw_code) == 6 and raw_code.isdigit():
                    continue
                warnings.append("eastmoney skipped malformed unlock row")
                continue
            if free_date is None or ratio is None or ratio < 0:
                warnings.append("eastmoney skipped malformed unlock row")
                continue
            grouped.setdefault(key, []).append((free_date, ratio, raw))

        summaries: dict[str, UnlockSummary] = {}
        for key, events in grouped.items():
            next_date = min(event[0] for event in events)
            max_event = max(events, key=lambda event: (event[1], -event[0].toordinal()))
            raw = max_event[2]
            summaries[key] = UnlockSummary(
                next_date=next_date,
                ratio=max_event[1],
                max_ratio_date=max_event[0],
                shares=(
                    _number(raw.get("FREE_SHARES_NUM"))
                    or _number(raw.get("ABLE_FREE_SHARES"))
                    or _number(raw.get("FREE_SHARES"))
                ),
                stock_type=(
                    _text(raw.get("LIMITED_STOCK_TYPE"))
                    or _text(raw.get("FREE_SHARES_TYPE"))
                ),
            )

        result = ProviderResult(
            source=self.name,
            as_of=self._now(),
            data=summaries,
            warnings=tuple(dict.fromkeys(warnings)),
        )
        self._unlock_cache[trade_date] = result
        return result

    def _fetch_datacenter(
        self,
        *,
        report_name: str,
        filter_value: str,
        sort_columns: str,
        sort_types: str,
    ) -> list[dict]:
        rows: list[dict] = []
        page_number = 1
        pages = 1
        while page_number <= pages:
            payload = self._client.get_json(
                EASTMONEY_DATACENTER_URL,
                params={
                    "reportName": report_name,
                    "columns": "ALL",
                    "filter": filter_value,
                    "pageNumber": str(page_number),
                    "pageSize": str(self._page_size),
                    "sortColumns": sort_columns,
                    "sortTypes": sort_types,
                    "source": "WEB",
                    "client": "WEB",
                },
            )
            result = payload.get("result")
            if result is None:
                return rows
            if not isinstance(result, dict):
                raise MalformedProviderResponse(
                    "eastmoney datacenter result must be an object"
                )
            raw_rows = result.get("data") or []
            if not isinstance(raw_rows, list):
                raise MalformedProviderResponse(
                    "eastmoney datacenter rows must be a list"
                )
            rows.extend(raw for raw in raw_rows if isinstance(raw, dict))
            try:
                pages = max(1, int(result.get("pages") or 1))
            except (TypeError, ValueError):
                pages = 1
            page_number += 1
        return rows
