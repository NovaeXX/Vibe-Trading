from collections.abc import Callable, Sequence
from datetime import datetime, time, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo

import httpx
from pydantic import SecretStr

from novae_api.models.global_observation import (
    DataAvailability,
    DataStamp,
    ObservationValue,
)
from novae_api.models.instruments import InstrumentId, MarketCode
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.global_market.base import (
    delay_minutes,
    instrument_key,
    timed_availability,
)


ALPACA_SNAPSHOTS_URL = "https://data.alpaca.markets/v2/stocks/snapshots"
JQUANTS_DAILY_URL = "https://api.jquants.com/v2/equities/bars/daily"
TOKYO_TZ = ZoneInfo("Asia/Tokyo")


def _number(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) and parsed >= 0 else None


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _unavailable(instrument: InstrumentId, source: str, message: str) -> ObservationValue:
    return ObservationValue(
        id=instrument_key(instrument),
        name=instrument.symbol,
        value=None,
        change_pct=None,
        stamp=DataStamp(
            source=source,
            as_of=None,
            availability=DataAvailability.UNAVAILABLE,
            message=message,
        ),
    )


class UnavailableMarketQuoteProvider:
    def __init__(self, *, market: MarketCode, source: str, message: str) -> None:
        self.market = market
        self.name = source
        self._message = message

    def quotes(self, instruments: Sequence[InstrumentId]) -> dict[str, ObservationValue]:
        return {
            instrument_key(instrument): _unavailable(instrument, self.name, self._message)
            for instrument in instruments
            if instrument.market is self.market
        }


class AlpacaIexQuoteProvider:
    name = "alpaca_iex"

    def __init__(
        self,
        *,
        api_key_id: SecretStr | None = None,
        api_secret_key: SecretStr | None = None,
        client: httpx.Client | None = None,
        timeout: float = 12.0,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._api_key_id = api_key_id
        self._api_secret_key = api_secret_key
        self._client = client or httpx.Client(timeout=timeout, follow_redirects=True)
        self._owns_client = client is None
        self._timeout = timeout
        self._now = now or (lambda: datetime.now(timezone.utc))

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def quotes(self, instruments: Sequence[InstrumentId]) -> dict[str, ObservationValue]:
        requested = {
            instrument.symbol.strip().upper(): instrument
            for instrument in instruments
            if instrument.market is MarketCode.US
        }
        if not requested:
            return {}
        if not self._credentials_ready:
            return {
                instrument_key(instrument): _unavailable(
                    instrument,
                    self.name,
                    "未配置 Alpaca 市场数据凭据",
                )
                for instrument in requested.values()
            }

        try:
            response = self._client.get(
                ALPACA_SNAPSHOTS_URL,
                params={"symbols": ",".join(requested), "feed": "iex"},
                headers={
                    "APCA-API-KEY-ID": self._api_key_id.get_secret_value(),
                    "APCA-API-SECRET-KEY": self._api_secret_key.get_secret_value(),
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException:
            return self._failed(requested, "Alpaca IEX 请求超时")
        except (httpx.HTTPError, ValueError):
            return self._failed(requested, "Alpaca IEX 数据源暂不可用")

        snapshots = payload.get("snapshots", payload) if isinstance(payload, dict) else {}
        now = self._now()
        result: dict[str, ObservationValue] = {}
        for symbol, instrument in requested.items():
            raw = snapshots.get(symbol) if isinstance(snapshots, dict) else None
            if not isinstance(raw, dict):
                result[instrument_key(instrument)] = _unavailable(
                    instrument,
                    self.name,
                    "Alpaca IEX 未返回该标的",
                )
                continue
            latest_trade = raw.get("latestTrade") if isinstance(raw.get("latestTrade"), dict) else {}
            minute_bar = raw.get("minuteBar") if isinstance(raw.get("minuteBar"), dict) else {}
            daily_bar = raw.get("dailyBar") if isinstance(raw.get("dailyBar"), dict) else {}
            previous_bar = raw.get("prevDailyBar") if isinstance(raw.get("prevDailyBar"), dict) else {}
            price = _number(latest_trade.get("p"))
            if price is None:
                price = _number(minute_bar.get("c"))
            if price is None:
                price = _number(daily_bar.get("c"))
            as_of = _timestamp(latest_trade.get("t")) or _timestamp(minute_bar.get("t")) or _timestamp(daily_bar.get("t"))
            if price is None or as_of is None:
                result[instrument_key(instrument)] = _unavailable(
                    instrument,
                    self.name,
                    "Alpaca IEX 响应缺少价格或时间",
                )
                continue
            previous = _number(previous_bar.get("c"))
            change_pct = (price / previous - 1) * 100 if previous not in (None, 0) else None
            delay = delay_minutes(as_of, now)
            result[instrument_key(instrument)] = ObservationValue(
                id=instrument_key(instrument),
                name=symbol,
                value=price,
                change_pct=change_pct,
                unit="USD",
                stamp=DataStamp(
                    source=self.name,
                    as_of=as_of,
                    availability=timed_availability(
                        as_of,
                        now,
                        live_minutes=5,
                        delayed_minutes=20,
                    ),
                    delay_minutes=delay,
                    message="IEX 单一交易所报价，覆盖面低于 SIP",
                ),
            )
        return result

    @property
    def _credentials_ready(self) -> bool:
        return bool(
            self._api_key_id
            and self._api_key_id.get_secret_value().strip()
            and self._api_secret_key
            and self._api_secret_key.get_secret_value().strip()
        )

    def _failed(self, requested: dict[str, InstrumentId], message: str) -> dict[str, ObservationValue]:
        return {
            instrument_key(instrument): _unavailable(instrument, self.name, message)
            for instrument in requested.values()
        }


class JQuantsDailyQuoteProvider:
    name = "jquants"

    def __init__(
        self,
        *,
        api_key: SecretStr | None = None,
        client: httpx.Client | None = None,
        timeout: float = 12.0,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._api_key = api_key
        self._client = client or httpx.Client(timeout=timeout, follow_redirects=True)
        self._owns_client = client is None
        self._timeout = timeout
        self._now = now or (lambda: datetime.now(timezone.utc))

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def quotes(self, instruments: Sequence[InstrumentId]) -> dict[str, ObservationValue]:
        requested_by_key: dict[str, InstrumentId] = {}
        for instrument in instruments:
            if instrument.market is MarketCode.JP:
                requested_by_key.setdefault(instrument_key(instrument), instrument)
        requested = tuple(requested_by_key.values())
        if not requested:
            return {}
        if self._api_key is None or not self._api_key.get_secret_value().strip():
            return {
                instrument_key(instrument): _unavailable(
                    instrument,
                    self.name,
                    "未配置 J-Quants API Key",
                )
                for instrument in requested
            }
        return {
            instrument_key(instrument): self._fetch(instrument)
            for instrument in requested
        }

    def _fetch(self, instrument: InstrumentId) -> ObservationValue:
        now = self._now()
        try:
            response = self._client.get(
                JQUANTS_DAILY_URL,
                params={
                    "code": instrument.symbol,
                    "from": (now.date() - timedelta(days=14)).isoformat(),
                    "to": now.date().isoformat(),
                },
                headers={"x-api-key": self._api_key.get_secret_value()},
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException:
            return _unavailable(instrument, self.name, "J-Quants 请求超时")
        except (httpx.HTTPError, ValueError):
            return _unavailable(instrument, self.name, "J-Quants 数据源暂不可用")

        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return _unavailable(instrument, self.name, "J-Quants 响应缺少日线数据")
        closes: list[tuple[datetime, float]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            close = _number(row.get("AdjC"))
            if close is None:
                close = _number(row.get("C"))
            try:
                trade_date = datetime.strptime(str(row.get("Date")), "%Y-%m-%d").date()
            except ValueError:
                continue
            if close is not None:
                closes.append((datetime.combine(trade_date, time(15, 30), tzinfo=TOKYO_TZ), close))
        closes.sort(key=lambda item: item[0], reverse=True)
        if not closes:
            return _unavailable(instrument, self.name, "J-Quants 响应缺少有效收盘价")

        as_of, price = closes[0]
        previous = closes[1][1] if len(closes) > 1 else None
        change_pct = (price / previous - 1) * 100 if previous not in (None, 0) else None
        delay = delay_minutes(as_of, now)
        availability = DataAvailability.DELAYED if delay <= 5 * 24 * 60 else DataAvailability.STALE
        return ObservationValue(
            id=instrument_key(instrument),
            name=instrument.symbol,
            value=price,
            change_pct=change_pct,
            unit="JPY",
            stamp=DataStamp(
                source=self.name,
                as_of=as_of,
                availability=availability,
                delay_minutes=delay,
                message="日线收盘价；免费方案可能延迟 12 周",
            ),
        )


class AStockGlobalQuoteProvider:
    name = "a_stock_router"

    def __init__(self, *, router, now: Callable[[], datetime] | None = None) -> None:
        self._router = router
        self._now = now or (lambda: datetime.now(timezone.utc))

    def quotes(self, instruments: Sequence[InstrumentId]) -> dict[str, ObservationValue]:
        requested = {
            instrument.symbol: instrument
            for instrument in instruments
            if instrument.market is MarketCode.A
        }
        if not requested:
            return {}
        try:
            provider_result = self._router.fetch_quotes(list(requested))
        except Exception:
            return {
                instrument_key(instrument): _unavailable(
                    instrument,
                    self.name,
                    "A 股行情主链路暂不可用",
                )
                for instrument in requested.values()
            }

        now = self._now()
        result: dict[str, ObservationValue] = {}
        for symbol, instrument in requested.items():
            qualified = normalize_symbol(symbol).qualified
            quote = provider_result.data.get(qualified)
            if quote is None or quote.price is None:
                result[instrument_key(instrument)] = _unavailable(
                    instrument,
                    provider_result.source,
                    "A 股行情未返回该标的",
                )
                continue
            as_of = quote.timestamp or provider_result.as_of
            delay = delay_minutes(as_of, now)
            message = "；".join(provider_result.warnings) or None
            result[instrument_key(instrument)] = ObservationValue(
                id=instrument_key(instrument),
                name=quote.name,
                value=quote.price,
                change_pct=quote.pct,
                unit="CNY",
                stamp=DataStamp(
                    source=provider_result.source,
                    as_of=as_of,
                    availability=timed_availability(
                        as_of,
                        now,
                        live_minutes=2,
                        delayed_minutes=4 * 24 * 60,
                    ),
                    delay_minutes=delay,
                    message=message,
                ),
            )
        return result
