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
TENCENT_GLOBAL_QUOTE_URL = "https://qt.gtimg.cn/q="
TOKYO_TZ = ZoneInfo("Asia/Tokyo")
SEOUL_TZ = ZoneInfo("Asia/Seoul")
NEW_YORK_TZ = ZoneInfo("America/New_York")
TENCENT_MARKET_CONFIG = {
    MarketCode.US: ("us", "USD", NEW_YORK_TZ),
    MarketCode.JP: ("jp", "JPY", TOKYO_TZ),
    MarketCode.KR: ("kr", "KRW", SEOUL_TZ),
}


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) and parsed >= 0 else None


def _change_pct(value: float, previous: float | None) -> float | None:
    if previous in (None, 0):
        return None
    change = (value / previous - 1) * 100
    return change if isfinite(change) else None


def _signed_number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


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


def _tencent_timestamp(value: object, market_timezone: ZoneInfo) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y%m%d%H%M%S"):
        try:
            return datetime.strptime(value.strip(), pattern).replace(tzinfo=market_timezone)
        except ValueError:
            continue
    return None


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


class TencentGlobalQuoteProvider:
    """免密获取美、日、韩市场快照；闭市时返回最近收盘数据。"""

    name = "tencent_global"

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        timeout: float = 12.0,
        now: Callable[[], datetime] | None = None,
        batch_size: int = 40,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self._client = client or httpx.Client(
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
            follow_redirects=False,
        )
        self._owns_client = client is None
        self._timeout = timeout
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._batch_size = batch_size

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def quotes(self, instruments: Sequence[InstrumentId]) -> dict[str, ObservationValue]:
        requested: dict[str, tuple[InstrumentId, str, ZoneInfo]] = {}
        query_symbols: dict[str, str] = {}
        for instrument in instruments:
            config = TENCENT_MARKET_CONFIG.get(instrument.market)
            if config is None:
                continue
            prefix, unit, market_timezone = config
            symbol = instrument.symbol.strip().upper()
            provider_symbol = f"{prefix}{symbol}"
            requested[provider_symbol.lower()] = (instrument, unit, market_timezone)
            query_symbols[provider_symbol.lower()] = provider_symbol
        if not requested:
            return {}

        now = self._now()
        result: dict[str, ObservationValue] = {}
        provider_symbols = list(query_symbols.values())
        for start in range(0, len(provider_symbols), self._batch_size):
            chunk = provider_symbols[start : start + self._batch_size]
            chunk_keys = {provider_symbol.lower() for provider_symbol in chunk}
            try:
                response = self._client.get(
                    TENCENT_GLOBAL_QUOTE_URL + ",".join(chunk),
                    timeout=self._timeout,
                    follow_redirects=False,
                )
                response.raise_for_status()
                body = response.content.decode("gbk")
            except httpx.TimeoutException:
                self._mark_failed(result, requested, chunk_keys, "腾讯国际行情请求超时")
                continue
            except (httpx.HTTPError, UnicodeDecodeError):
                self._mark_failed(result, requested, chunk_keys, "腾讯国际行情暂不可用")
                continue

            returned: set[str] = set()
            for line in body.split(";"):
                if "=" not in line or '"' not in line:
                    continue
                provider_symbol = line.split("=", 1)[0].rsplit("_", 1)[-1].strip().lower()
                request_record = requested.get(provider_symbol)
                if request_record is None or provider_symbol not in chunk_keys:
                    continue
                returned.add(provider_symbol)
                instrument, unit, market_timezone = request_record
                try:
                    values = line.split('"', 2)[1].split("~")
                except IndexError:
                    values = []
                if len(values) <= 30:
                    result[instrument_key(instrument)] = _unavailable(
                        instrument,
                        self.name,
                        "腾讯国际行情响应字段不完整",
                    )
                    continue

                price = _number(values[3])
                previous = _number(values[4])
                as_of = _tencent_timestamp(values[30], market_timezone)
                change_pct = _change_pct(price, previous) if price is not None else None
                if change_pct is None and len(values) > 32:
                    change_pct = _signed_number(values[32])
                availability = (
                    timed_availability(
                        as_of,
                        now,
                        live_minutes=5,
                        delayed_minutes=4 * 24 * 60,
                    )
                    if as_of is not None
                    else DataAvailability.UNAVAILABLE
                )
                if (
                    price is None
                    or price <= 0
                    or change_pct is None
                    or availability is DataAvailability.UNAVAILABLE
                ):
                    result[instrument_key(instrument)] = _unavailable(
                        instrument,
                        self.name,
                        "腾讯国际行情缺少有效价格、涨跌幅或时间",
                    )
                    continue

                result[instrument_key(instrument)] = ObservationValue(
                    id=instrument_key(instrument),
                    name=values[1].strip() or instrument.symbol,
                    value=price,
                    change_pct=change_pct,
                    unit=unit,
                    stamp=DataStamp(
                        source=self.name,
                        as_of=as_of,
                        availability=availability,
                        delay_minutes=delay_minutes(as_of, now),
                        message="腾讯国际行情；非交易时段显示最近收盘价",
                    ),
                )

            missing = chunk_keys - returned
            self._mark_failed(result, requested, missing, "腾讯国际行情未返回该标的")
        return result

    def _mark_failed(
        self,
        result: dict[str, ObservationValue],
        requested: dict[str, tuple[InstrumentId, str, ZoneInfo]],
        provider_symbols: Sequence[str] | set[str],
        message: str,
    ) -> None:
        for provider_symbol in provider_symbols:
            instrument = requested[provider_symbol][0]
            result[instrument_key(instrument)] = _unavailable(instrument, self.name, message)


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
        self._client = client or httpx.Client(timeout=timeout, follow_redirects=False)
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
                follow_redirects=False,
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
            candidates = (
                (_number(latest_trade.get("p")), _timestamp(latest_trade.get("t"))),
                (_number(minute_bar.get("c")), _timestamp(minute_bar.get("t"))),
                (_number(daily_bar.get("c")), _timestamp(daily_bar.get("t"))),
            )
            price_record = next(
                ((price, as_of) for price, as_of in candidates if price is not None and as_of is not None),
                None,
            )
            if price_record is None:
                result[instrument_key(instrument)] = _unavailable(
                    instrument,
                    self.name,
                    "Alpaca IEX 响应缺少价格或时间",
                )
                continue
            price, as_of = price_record
            previous = _number(previous_bar.get("c"))
            change_pct = _change_pct(price, previous)
            availability = timed_availability(
                as_of,
                now,
                live_minutes=5,
                delayed_minutes=20,
            )
            if change_pct is None or availability is DataAvailability.UNAVAILABLE:
                result[instrument_key(instrument)] = _unavailable(
                    instrument,
                    self.name,
                    "Alpaca IEX 响应缺少有效涨跌幅或时间异常",
                )
                continue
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
                    availability=availability,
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
        self._client = client or httpx.Client(timeout=timeout, follow_redirects=False)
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
        return self._fetch_batch(requested)

    def _fetch_batch(
        self,
        requested: Sequence[InstrumentId],
    ) -> dict[str, ObservationValue]:
        now = self._now()
        requested_by_symbol = {
            instrument.symbol.strip().upper(): instrument for instrument in requested
        }
        closes: dict[str, list[tuple[datetime, float]]] = {
            symbol: [] for symbol in requested_by_symbol
        }
        latest_date = self._latest_completed_date(now)
        recent_dates = self._weekdays_back(latest_date, 2)
        request_count = 0
        matched_recent_rows = 0

        for trade_date in recent_dates:
            rows, error = self._fetch_date(trade_date)
            request_count += 1
            if error is not None:
                return self._failed_batch(requested, error)
            matched_recent_rows += self._collect_rows(rows, closes)
            if self._has_two_closes(closes):
                break

        if not self._has_two_closes(closes):
            if matched_recent_rows == 0:
                fallback_start = self._previous_weekday(latest_date - timedelta(days=84))
                remaining_dates = self._weekdays_back(fallback_start, 5 - request_count)
            else:
                next_date = self._previous_weekday(recent_dates[-1] - timedelta(days=1))
                remaining_dates = self._weekdays_back(next_date, 5 - request_count)

            for trade_date in remaining_dates:
                rows, error = self._fetch_date(trade_date)
                request_count += 1
                if error is not None:
                    return self._failed_batch(requested, error)
                self._collect_rows(rows, closes)
                if self._has_two_closes(closes):
                    break

        result: dict[str, ObservationValue] = {}
        for symbol, instrument in requested_by_symbol.items():
            values = sorted(closes[symbol], key=lambda item: item[0], reverse=True)
            if not values:
                result[instrument_key(instrument)] = _unavailable(
                    instrument,
                    self.name,
                    "J-Quants 响应缺少有效收盘价",
                )
                continue
            as_of, price = values[0]
            previous = values[1][1] if len(values) > 1 else None
            change_pct = _change_pct(price, previous)
            if change_pct is None:
                result[instrument_key(instrument)] = _unavailable(
                    instrument,
                    self.name,
                    "J-Quants 响应缺少可比交易日",
                )
                continue
            delay = delay_minutes(as_of, now)
            availability = DataAvailability.DELAYED if delay <= 5 * 24 * 60 else DataAvailability.STALE
            result[instrument_key(instrument)] = ObservationValue(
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
        return result

    def _fetch_date(self, trade_date) -> tuple[list[object], str | None]:
        try:
            response = self._client.get(
                JQUANTS_DAILY_URL,
                params={"date": trade_date.strftime("%Y%m%d")},
                headers={"x-api-key": self._api_key.get_secret_value()},
                timeout=self._timeout,
                follow_redirects=False,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException:
            return [], "J-Quants 请求超时"
        except (httpx.HTTPError, ValueError):
            return [], "J-Quants 数据源暂不可用"
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return [], "J-Quants 响应缺少日线数据"
        return rows, None

    @staticmethod
    def _collect_rows(
        rows: Sequence[object],
        closes: dict[str, list[tuple[datetime, float]]],
    ) -> int:
        matched = 0
        for row in rows:
            if not isinstance(row, dict):
                continue
            code = str(row.get("Code", "")).strip().upper()
            if len(code) == 5 and code.endswith("0"):
                code = code[:-1]
            if code not in closes:
                continue
            close = _number(row.get("AdjC"))
            if close is None:
                close = _number(row.get("C"))
            try:
                trade_date = datetime.strptime(str(row.get("Date")), "%Y-%m-%d").date()
            except ValueError:
                continue
            if close is not None:
                closes[code].append(
                    (datetime.combine(trade_date, time(15, 30), tzinfo=TOKYO_TZ), close),
                )
                matched += 1
        return matched

    @staticmethod
    def _has_two_closes(closes: dict[str, list[tuple[datetime, float]]]) -> bool:
        return bool(closes) and all(len(values) >= 2 for values in closes.values())

    @classmethod
    def _weekdays_back(cls, start, count: int):
        dates = []
        current = cls._previous_weekday(start)
        while len(dates) < count:
            dates.append(current)
            current = cls._previous_weekday(current - timedelta(days=1))
        return dates

    @staticmethod
    def _previous_weekday(value):
        while value.weekday() >= 5:
            value -= timedelta(days=1)
        return value

    @classmethod
    def _latest_completed_date(cls, now: datetime):
        local_now = now.astimezone(TOKYO_TZ)
        candidate = local_now.date()
        if local_now.time() < time(17, 0):
            candidate -= timedelta(days=1)
        return cls._previous_weekday(candidate)

    def _failed_batch(
        self,
        requested: Sequence[InstrumentId],
        message: str,
    ) -> dict[str, ObservationValue]:
        return {
            instrument_key(instrument): _unavailable(instrument, self.name, message)
            for instrument in requested
        }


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
