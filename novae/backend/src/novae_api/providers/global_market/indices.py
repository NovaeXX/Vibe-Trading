from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from zoneinfo import ZoneInfo

import httpx

from novae_api.models.global_observation import (
    DataAvailability,
    DataStamp,
    ObservationValue,
)
from novae_api.models.instruments import MarketCode
from novae_api.providers.global_market.base import delay_minutes, timed_availability


TENCENT_INDEX_URL = "https://qt.gtimg.cn/q="
SINA_INDEX_URL = "https://hq.sinajs.cn/list="
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
TOKYO_TZ = ZoneInfo("Asia/Tokyo")
NEW_YORK_TZ = ZoneInfo("America/New_York")


@dataclass(frozen=True, slots=True)
class MarketIndexFactor:
    id: str
    name: str
    market: MarketCode
    unit: str


MARKET_INDEX_FACTORS = {
    "nikkei-225": MarketIndexFactor("nikkei-225", "日经225", MarketCode.JP, "点"),
    "kospi": MarketIndexFactor("kospi", "韩国综合", MarketCode.KR, "点"),
    "ftse-a50": MarketIndexFactor("ftse-a50", "富时A50", MarketCode.A, "点"),
    "hang-seng-tech": MarketIndexFactor("hang-seng-tech", "恒生科技", MarketCode.A, "点"),
    "yinn": MarketIndexFactor("yinn", "富时中国3倍做多", MarketCode.US, "美元"),
    "nasdaq-golden-dragon": MarketIndexFactor(
        "nasdaq-golden-dragon",
        "纳斯达克金龙中国",
        MarketCode.US,
        "点",
    ),
    "nasdaq-composite": MarketIndexFactor(
        "nasdaq-composite",
        "纳斯达克综合",
        MarketCode.US,
        "点",
    ),
    "sp500": MarketIndexFactor("sp500", "标普500", MarketCode.US, "点"),
    "shanghai": MarketIndexFactor("shanghai", "上证指数", MarketCode.A, "点"),
    "shenzhen": MarketIndexFactor("shenzhen", "深证成指", MarketCode.A, "点"),
    "star50": MarketIndexFactor("star50", "科创50", MarketCode.A, "点"),
    "chinext": MarketIndexFactor("chinext", "创业板指", MarketCode.A, "点"),
}

TENCENT_FACTORS = {
    "hang-seng-tech": ("hkHSTECH", SHANGHAI_TZ),
    "yinn": ("usYINN", NEW_YORK_TZ),
    "nasdaq-golden-dragon": ("usHXC", NEW_YORK_TZ),
    "nasdaq-composite": ("usIXIC", NEW_YORK_TZ),
    "sp500": ("usINX", NEW_YORK_TZ),
    "shanghai": ("sh000001", SHANGHAI_TZ),
    "shenzhen": ("sz399001", SHANGHAI_TZ),
    "star50": ("sh000688", SHANGHAI_TZ),
    "chinext": ("sz399006", SHANGHAI_TZ),
}
SINA_FACTORS = {
    "ftse-a50": "hf_CHA50CFD",
    "nikkei-225": "int_nikkei",
}
YAHOO_FACTORS = {
    "nikkei-225": "%5EN225",
    "kospi": "%5EKS11",
}


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) and parsed > 0 else None


def _signed_number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _change_pct(value: float | None, previous: float | None) -> float | None:
    if value is None or previous in (None, 0):
        return None
    result = (value / previous - 1) * 100
    return result if isfinite(result) else None


def _provider_timestamp(value: object, market_timezone: ZoneInfo) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    for pattern in (
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y%m%d%H%M%S",
    ):
        try:
            return datetime.strptime(value.strip(), pattern).replace(tzinfo=market_timezone)
        except ValueError:
            continue
    return None


def _availability(as_of: datetime, now: datetime) -> DataAvailability:
    return timed_availability(
        as_of,
        now,
        live_minutes=15,
        delayed_minutes=5 * 24 * 60,
    )


def _unavailable(factor: MarketIndexFactor, source: str, message: str) -> ObservationValue:
    return ObservationValue(
        id=factor.id,
        name=factor.name,
        value=None,
        change_pct=None,
        market=factor.market,
        unit=factor.unit,
        stamp=DataStamp(
            source=source,
            as_of=None,
            availability=DataAvailability.UNAVAILABLE,
            message=message,
        ),
    )


def _value(
    factor: MarketIndexFactor,
    *,
    value: float,
    change_pct: float,
    source: str,
    as_of: datetime,
    now: datetime,
    message: str,
) -> ObservationValue:
    availability = _availability(as_of, now)
    if availability is DataAvailability.UNAVAILABLE:
        return _unavailable(factor, source, "行情时间异常")
    return ObservationValue(
        id=factor.id,
        name=factor.name,
        value=value,
        change_pct=change_pct,
        market=factor.market,
        unit=factor.unit,
        stamp=DataStamp(
            source=source,
            as_of=as_of,
            availability=availability,
            delay_minutes=delay_minutes(as_of, now),
            message=message,
        ),
    )


class MarketIndexProvider:
    name = "global_market_indices"

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        timeout: float = 12.0,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._client = client or httpx.Client(
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
            follow_redirects=False,
        )
        self._owns_client = client is None
        self._timeout = timeout
        self._now = now or (lambda: datetime.now(timezone.utc))

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def snapshot(self, factor_ids: Sequence[str]) -> dict[str, ObservationValue]:
        requested: list[str] = []
        for factor_id in dict.fromkeys(factor_ids):
            if factor_id not in MARKET_INDEX_FACTORS:
                raise ValueError(f"unknown market index: {factor_id}")
            requested.append(factor_id)

        result: dict[str, ObservationValue] = {}
        self._fetch_tencent([item for item in requested if item in TENCENT_FACTORS], result)
        self._fetch_sina([item for item in requested if item in SINA_FACTORS], result)
        yahoo_ids = [
            item
            for item in requested
            if item in YAHOO_FACTORS
            and (
                item not in result
                or result[item].stamp.availability is DataAvailability.UNAVAILABLE
            )
        ]
        self._fetch_yahoo(yahoo_ids, result)
        for factor_id in requested:
            result.setdefault(
                factor_id,
                _unavailable(
                    MARKET_INDEX_FACTORS[factor_id],
                    self.name,
                    "市场指数数据源未返回该指标",
                ),
            )
        return result

    def _fetch_tencent(
        self,
        factor_ids: Sequence[str],
        result: dict[str, ObservationValue],
    ) -> None:
        if not factor_ids:
            return
        by_symbol = {
            TENCENT_FACTORS[factor_id][0].lower(): factor_id
            for factor_id in factor_ids
        }
        try:
            response = self._client.get(
                TENCENT_INDEX_URL + ",".join(
                    TENCENT_FACTORS[factor_id][0] for factor_id in factor_ids
                ),
                timeout=self._timeout,
                follow_redirects=False,
            )
            response.raise_for_status()
            body = response.content.decode("gbk")
        except (httpx.HTTPError, UnicodeDecodeError):
            for factor_id in factor_ids:
                result[factor_id] = _unavailable(
                    MARKET_INDEX_FACTORS[factor_id],
                    "tencent",
                    "腾讯市场指数暂不可用",
                )
            return

        now = self._now()
        returned: set[str] = set()
        for line in body.split(";"):
            if "=" not in line or '"' not in line:
                continue
            provider_symbol = line.split("=", 1)[0].rsplit("_", 1)[-1].strip().lower()
            factor_id = by_symbol.get(provider_symbol)
            if factor_id is None:
                continue
            returned.add(factor_id)
            factor = MARKET_INDEX_FACTORS[factor_id]
            try:
                values = line.split('"', 2)[1].split("~")
            except IndexError:
                values = []
            value = _number(values[3]) if len(values) > 3 else None
            previous = _number(values[4]) if len(values) > 4 else None
            change = _signed_number(values[32]) if len(values) > 32 else None
            if change is None:
                change = _change_pct(value, previous)
            timezone_value = TENCENT_FACTORS[factor_id][1]
            as_of = _provider_timestamp(values[30], timezone_value) if len(values) > 30 else None
            if value is None or change is None or as_of is None:
                result[factor_id] = _unavailable(
                    factor,
                    "tencent",
                    "腾讯市场指数响应字段不完整",
                )
                continue
            result[factor_id] = _value(
                factor,
                value=value,
                change_pct=change,
                source="tencent",
                as_of=as_of,
                now=now,
                message="腾讯市场指数；非交易时段显示最近收盘值",
            )
        for factor_id in set(factor_ids) - returned:
            result[factor_id] = _unavailable(
                MARKET_INDEX_FACTORS[factor_id],
                "tencent",
                "腾讯市场指数未返回该指标",
            )

    def _fetch_sina(
        self,
        factor_ids: Sequence[str],
        result: dict[str, ObservationValue],
    ) -> None:
        if not factor_ids:
            return
        by_symbol = {SINA_FACTORS[factor_id]: factor_id for factor_id in factor_ids}
        try:
            response = self._client.get(
                SINA_INDEX_URL + ",".join(by_symbol),
                headers={
                    "Referer": "https://finance.sina.com.cn",
                    "User-Agent": "Mozilla/5.0",
                },
                timeout=self._timeout,
                follow_redirects=False,
            )
            response.raise_for_status()
            body = response.content.decode("gbk")
        except (httpx.HTTPError, UnicodeDecodeError):
            for factor_id in factor_ids:
                result[factor_id] = _unavailable(
                    MARKET_INDEX_FACTORS[factor_id],
                    "sina",
                    "新浪市场指数暂不可用",
                )
            return

        now = self._now()
        returned: set[str] = set()
        for line in body.splitlines():
            if "=" not in line or '"' not in line:
                continue
            symbol = line.split("=", 1)[0].removeprefix("var hq_str_").strip()
            factor_id = by_symbol.get(symbol)
            if factor_id is None:
                continue
            returned.add(factor_id)
            factor = MARKET_INDEX_FACTORS[factor_id]
            try:
                values = line.split('"', 2)[1].split(",")
            except IndexError:
                values = []
            if factor_id == "ftse-a50":
                value = _number(values[0]) if values else None
                previous = _number(values[7]) if len(values) > 7 else None
                change = _change_pct(value, previous)
                as_of = (
                    _provider_timestamp(f"{values[12]} {values[6]}", SHANGHAI_TZ)
                    if len(values) > 12
                    else None
                )
            else:
                value = _number(values[1]) if len(values) > 1 else None
                change = _signed_number(values[3]) if len(values) > 3 else None
                as_of = now
            if value is None or change is None or as_of is None:
                result[factor_id] = _unavailable(
                    factor,
                    "sina",
                    "新浪市场指数响应字段不完整",
                )
                continue
            result[factor_id] = _value(
                factor,
                value=value,
                change_pct=change,
                source="sina",
                as_of=as_of,
                now=now,
                message="新浪公开市场指数；非交易时段显示最近收盘值",
            )
        for factor_id in set(factor_ids) - returned:
            result[factor_id] = _unavailable(
                MARKET_INDEX_FACTORS[factor_id],
                "sina",
                "新浪市场指数未返回该指标",
            )

    def _fetch_yahoo(
        self,
        factor_ids: Sequence[str],
        result: dict[str, ObservationValue],
    ) -> None:
        now = self._now()
        for factor_id in factor_ids:
            factor = MARKET_INDEX_FACTORS[factor_id]
            try:
                response = self._client.get(
                    YAHOO_CHART_URL.format(symbol=YAHOO_FACTORS[factor_id]),
                    params={"range": "5d", "interval": "1d"},
                    timeout=self._timeout,
                    follow_redirects=False,
                )
                response.raise_for_status()
                payload = response.json()
                rows = payload.get("chart", {}).get("result")
                meta = rows[0].get("meta") if isinstance(rows, list) and rows else None
            except (httpx.HTTPError, ValueError, AttributeError):
                meta = None
            value = _number(meta.get("regularMarketPrice")) if isinstance(meta, dict) else None
            previous = _number(meta.get("chartPreviousClose")) if isinstance(meta, dict) else None
            timestamp = _number(meta.get("regularMarketTime")) if isinstance(meta, dict) else None
            change = _change_pct(value, previous)
            as_of = datetime.fromtimestamp(timestamp, tz=timezone.utc) if timestamp is not None else None
            if value is None or change is None or as_of is None:
                result[factor_id] = _unavailable(
                    factor,
                    "yahoo",
                    "Yahoo Finance 市场指数响应字段不完整",
                )
                continue
            result[factor_id] = _value(
                factor,
                value=value,
                change_pct=change,
                source="yahoo",
                as_of=as_of,
                now=now,
                message="Yahoo Finance 公开市场指数；仅作为日韩指数回退源",
            )
