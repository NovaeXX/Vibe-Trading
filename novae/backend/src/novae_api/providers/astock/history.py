from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta, timezone
from threading import RLock
from typing import Protocol
from zoneinfo import ZoneInfo

import httpx

from novae_api.models.market import KlineBar
from novae_api.providers.astock.mootdx import (
    _first_value,
    _number,
    _records,
    tdx_client,
)
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import (
    AllProvidersFailed,
    ProviderError,
    ProviderResult,
    SourceTimeout,
    SourceUnavailable,
)

BAIDU_KLINE_URL = "https://finance.pae.baidu.com/selfselect/getstockquotation"
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class DailyKlineProvider(Protocol):
    name: str

    def fetch_daily(
        self,
        symbol: AStockSymbol,
        *,
        limit: int,
    ) -> ProviderResult[list[KlineBar]]: ...


def _daily_timestamp(value) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, datetime.min.time()).replace(hour=15)
    else:
        raw = str(value or "").strip()
        if not raw:
            return None
        parsed = None
        for pattern in ("%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y%m%d"):
            try:
                parsed = datetime.strptime(raw, pattern)
                break
            except ValueError:
                continue
        if parsed is None:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=SHANGHAI_TZ)
    if parsed.hour == 0 and parsed.minute == 0:
        parsed = parsed.replace(hour=15)
    return parsed


def _bar_from_mapping(row: dict) -> KlineBar | None:
    timestamp = _daily_timestamp(_first_value(row, ("datetime", "date", "time")))
    open_price = _number(row.get("open"))
    close = _number(row.get("close"))
    high = _number(row.get("high"))
    low = _number(row.get("low"))
    volume = _number(_first_value(row, ("volume", "vol")))
    if (
        timestamp is None
        or open_price is None
        or close is None
        or high is None
        or low is None
        or volume is None
        or min(open_price, close, high, low) <= 0
        or volume < 0
    ):
        return None
    try:
        return KlineBar(
            timestamp=timestamp,
            open=open_price,
            high=high,
            low=low,
            close=close,
            volume=volume,
            amount=_number(row.get("amount")),
        )
    except ValueError:
        return None


class MootdxKlineProvider:
    name = "mootdx"

    def __init__(self, *, client_factory: Callable[[], object] = tdx_client) -> None:
        self._client_factory = client_factory
        self._client = None

    def _get_client(self):
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    def fetch_daily(
        self,
        symbol: AStockSymbol,
        *,
        limit: int = 260,
    ) -> ProviderResult[list[KlineBar]]:
        if not 20 <= limit <= 800:
            raise ValueError("daily kline limit must be between 20 and 800")
        try:
            raw = self._get_client().bars(
                symbol=symbol.code,
                frequency=9,
                start=0,
                offset=limit,
            )
        except Exception as error:
            raise SourceUnavailable(f"mootdx daily kline request failed: {error}") from error
        bars = [bar for row in _records(raw) if (bar := _bar_from_mapping(row)) is not None]
        bars.sort(key=lambda bar: bar.timestamp)
        if not bars:
            raise SourceUnavailable(f"mootdx returned no daily kline: {symbol.qualified}")
        return ProviderResult(
            source=self.name,
            as_of=bars[-1].timestamp,
            data=bars[-limit:],
        )


class MootdxMinuteKlineProvider:
    name = "mootdx"

    def __init__(self, *, client_factory: Callable[[], object] = tdx_client) -> None:
        self._client_factory = client_factory
        self._client = None

    def _get_client(self):
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    def fetch_many(
        self,
        symbols: Sequence[AStockSymbol],
        *,
        limit: int = 260,
    ) -> ProviderResult[dict[str, list[KlineBar]]]:
        if not 20 <= limit <= 800:
            raise ValueError("minute kline limit must be between 20 and 800")
        requested = list(dict.fromkeys(symbols))
        if not requested:
            return ProviderResult(
                source=self.name,
                as_of=datetime.now(timezone.utc),
                data={},
            )
        rows: dict[str, list[KlineBar]] = {}
        warnings: list[str] = []
        times: list[datetime] = []
        client = self._get_client()
        for symbol in requested:
            try:
                raw = client.bars(
                    symbol=symbol.code,
                    frequency=8,
                    start=0,
                    offset=limit,
                )
            except Exception as error:
                warnings.append(f"{symbol.qualified}: {error}")
                continue
            bars = [
                bar
                for item in _records(raw)
                if (bar := _bar_from_mapping(item)) is not None
            ]
            bars.sort(key=lambda bar: bar.timestamp)
            if not bars:
                warnings.append(f"{symbol.qualified}: mootdx returned no minute kline")
                continue
            rows[symbol.qualified] = bars[-limit:]
            times.append(bars[-1].timestamp)
        if not rows:
            detail = warnings[0] if warnings else "no usable minute kline"
            raise SourceUnavailable(f"mootdx minute kline unavailable: {detail}")
        return ProviderResult(
            source=self.name,
            as_of=max(times),
            data=rows,
            warnings=tuple(warnings),
        )


class BaiduKlineProvider:
    name = "baidu"

    def __init__(self, *, client: httpx.Client | None = None, timeout: float = 10.0) -> None:
        self._client = client or httpx.Client(
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "application/vnd.finance-web.v1+json",
                "Origin": "https://gushitong.baidu.com",
                "Referer": "https://gushitong.baidu.com/",
            },
            timeout=timeout,
        )
        self._owns_client = client is None
        self._timeout = timeout

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_daily(
        self,
        symbol: AStockSymbol,
        *,
        limit: int = 260,
    ) -> ProviderResult[list[KlineBar]]:
        if not 20 <= limit <= 800:
            raise ValueError("daily kline limit must be between 20 and 800")
        try:
            response = self._client.get(
                BAIDU_KLINE_URL,
                params={
                    "all": "1",
                    "isIndex": "false",
                    "isBk": "false",
                    "isBlock": "false",
                    "isFutures": "false",
                    "isStock": "true",
                    "newFormat": "1",
                    "group": "quotation_kline_ab",
                    "finClientType": "pc",
                    "code": symbol.code,
                    "start_time": "",
                    "ktype": "1",
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as error:
            raise SourceTimeout("baidu daily kline request timed out") from error
        except (httpx.HTTPError, ValueError) as error:
            raise SourceUnavailable(f"baidu daily kline request failed: {error}") from error
        if str(payload.get("ResultCode")) != "0":
            raise SourceUnavailable("baidu daily kline returned upstream error")
        market_data = (payload.get("Result") or {}).get("newMarketData") or {}
        keys = market_data.get("keys") or []
        raw_rows = str(market_data.get("marketData") or "").split(";")
        bars: list[KlineBar] = []
        for raw in raw_rows:
            if not raw.strip():
                continue
            values = raw.split(",")
            row = dict(zip(keys, values, strict=False))
            bar = _bar_from_mapping(row)
            if bar is not None:
                bars.append(bar)
        bars.sort(key=lambda bar: bar.timestamp)
        if not bars:
            raise SourceUnavailable(f"baidu returned no daily kline: {symbol.qualified}")
        return ProviderResult(
            source=self.name,
            as_of=bars[-1].timestamp,
            data=bars[-limit:],
        )


class AStockHistoryRouter:
    def __init__(
        self,
        providers: Sequence[DailyKlineProvider],
        *,
        ttl_seconds: int = 600,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not providers:
            raise ValueError("at least one history provider is required")
        self._providers = list(providers)
        self._ttl = timedelta(seconds=ttl_seconds)
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._cache: dict[
            tuple[str, int],
            tuple[datetime, ProviderResult[list[KlineBar]]],
        ] = {}
        self._lock = RLock()

    def fetch_daily(
        self,
        symbol: AStockSymbol,
        *,
        limit: int = 260,
        force_refresh: bool = False,
    ) -> ProviderResult[list[KlineBar]]:
        key = (symbol.qualified, limit)
        with self._lock:
            cached = self._cache.get(key)
            now = self._now()
            if not force_refresh and cached is not None and now - cached[0] <= self._ttl:
                return cached[1]

            failures: list[str] = []
            for provider in self._providers:
                try:
                    result = provider.fetch_daily(symbol, limit=limit)
                except ProviderError as error:
                    failures.append(f"{provider.name}: {error}")
                    continue
                if failures:
                    result = ProviderResult(
                        source=result.source,
                        as_of=result.as_of,
                        data=result.data,
                        warnings=tuple((*failures, *result.warnings)),
                    )
                self._cache[key] = (now, result)
                return result
        raise AllProvidersFailed("; ".join(failures) or "daily kline providers failed")
