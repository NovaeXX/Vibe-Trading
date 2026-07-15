from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import csv
import logging
from math import isfinite
import re
from zoneinfo import ZoneInfo

import httpx
from pydantic import SecretStr

from novae_api.models.global_observation import (
    DataAvailability,
    DataStamp,
    ObservationValue,
)
from novae_api.providers.global_market.base import delay_minutes


FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
SINA_MACRO_URL = "https://hq.sinajs.cn/list="
FRED_SECRET_PATTERN = re.compile(r"([?&]api_key=)[^&\s\"]+")
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class _FredSecretFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = FRED_SECRET_PATTERN.sub(r"\1[REDACTED]", str(record.msg))
        if isinstance(record.args, tuple):
            cleaned = []
            for value in record.args:
                text = str(value)
                redacted = FRED_SECRET_PATTERN.sub(r"\1[REDACTED]", text)
                cleaned.append(redacted if redacted != text else value)
            record.args = tuple(cleaned)
        return True


HTTPX_LOGGER = logging.getLogger("httpx")
if not any(isinstance(item, _FredSecretFilter) for item in HTTPX_LOGGER.filters):
    HTTPX_LOGGER.addFilter(_FredSecretFilter())


@dataclass(frozen=True, slots=True)
class MacroFactor:
    id: str
    name: str
    series_id: str
    unit: str


@dataclass(frozen=True, slots=True)
class SinaMacroFactor:
    id: str
    name: str
    symbol: str
    unit: str


MACRO_FACTORS = {
    "brent": MacroFactor("brent", "布伦特原油", "DCOILBRENTEU", "美元/桶"),
    "vix": MacroFactor("vix", "恐慌指数", "VIXCLS", "点"),
    "treasury-2y": MacroFactor("treasury-2y", "美国 2 年期国债收益率", "DGS2", "%"),
    "treasury-10y": MacroFactor("treasury-10y", "美国 10 年期国债收益率", "DGS10", "%"),
}
SINA_MACRO_FACTORS = {
    "dollar-index": SinaMacroFactor("dollar-index", "美元指数", "DINIW", "点"),
    "gold": SinaMacroFactor("gold", "黄金", "hf_XAU", "美元/盎司"),
    "silver": SinaMacroFactor("silver", "白银", "hf_XAG", "美元/盎司"),
}


def _unavailable(factor: MacroFactor, message: str) -> ObservationValue:
    return ObservationValue(
        id=factor.id,
        name=factor.name,
        value=None,
        change_pct=None,
        unit=factor.unit,
        stamp=DataStamp(
            source=f"FRED {factor.series_id}",
            as_of=None,
            availability=DataAvailability.UNAVAILABLE,
            message=message,
        ),
    )


def _number(value: object) -> float | None:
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


def _sina_timestamp(date_value: object, time_value: object) -> datetime | None:
    try:
        return datetime.strptime(
            f"{str(date_value).strip()} {str(time_value).strip()}",
            "%Y-%m-%d %H:%M:%S",
        ).replace(tzinfo=SHANGHAI_TZ)
    except ValueError:
        return None


def _sina_unavailable(factor: SinaMacroFactor, message: str) -> ObservationValue:
    return ObservationValue(
        id=factor.id,
        name=factor.name,
        value=None,
        change_pct=None,
        unit=factor.unit,
        stamp=DataStamp(
            source=f"新浪财经 {factor.symbol}",
            as_of=None,
            availability=DataAvailability.UNAVAILABLE,
            message=message,
        ),
    )


class SinaMacroProvider:
    name = "sina_macro"

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        timeout: float = 12.0,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._client = client or httpx.Client(
            headers={
                "Referer": "https://finance.sina.com.cn",
                "User-Agent": "Mozilla/5.0",
            },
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
        requested: list[SinaMacroFactor] = []
        for factor_id in dict.fromkeys(factor_ids):
            try:
                requested.append(SINA_MACRO_FACTORS[factor_id])
            except KeyError as exc:
                raise ValueError(f"unknown Sina macro factor: {factor_id}") from exc
        if not requested:
            return {}

        try:
            response = self._client.get(
                SINA_MACRO_URL + ",".join(item.symbol for item in requested),
                timeout=self._timeout,
                follow_redirects=False,
            )
            response.raise_for_status()
            body = response.content.decode("gb18030")
        except httpx.TimeoutException:
            return {
                factor.id: _sina_unavailable(factor, "新浪宏观行情请求超时")
                for factor in requested
            }
        except (httpx.HTTPError, UnicodeDecodeError):
            return {
                factor.id: _sina_unavailable(factor, "新浪宏观行情暂不可用")
                for factor in requested
            }

        by_symbol = {item.symbol: item for item in requested}
        result: dict[str, ObservationValue] = {}
        now = self._now()
        for line in body.splitlines():
            if "=" not in line or '"' not in line:
                continue
            symbol = line.split("=", 1)[0].removeprefix("var hq_str_").strip()
            factor = by_symbol.get(symbol)
            if factor is None:
                continue
            try:
                values = line.split('"', 2)[1].split(",")
            except IndexError:
                values = []
            if symbol == "DINIW":
                value = _number(values[8]) if len(values) > 8 else None
                previous = _number(values[3]) if len(values) > 3 else None
                as_of = _sina_timestamp(values[10], values[0]) if len(values) > 10 else None
            else:
                value = _number(values[0]) if values else None
                previous = _number(values[7]) if len(values) > 7 else None
                as_of = _sina_timestamp(values[12], values[6]) if len(values) > 12 else None
            change_pct = _change_pct(value, previous)
            if value is None or change_pct is None or as_of is None:
                result[factor.id] = _sina_unavailable(factor, "新浪宏观行情响应字段不完整")
                continue
            age = delay_minutes(as_of, now)
            availability = (
                DataAvailability.LIVE
                if age <= 15
                else DataAvailability.DELAYED
                if age <= 5 * 24 * 60
                else DataAvailability.STALE
            )
            result[factor.id] = ObservationValue(
                id=factor.id,
                name=factor.name,
                value=value,
                change_pct=change_pct,
                unit=factor.unit,
                stamp=DataStamp(
                    source=f"新浪财经 {factor.symbol}",
                    as_of=as_of,
                    availability=availability,
                    delay_minutes=age,
                    message="新浪公开行情；非交易时段显示最近可用值",
                ),
            )

        for factor in requested:
            result.setdefault(
                factor.id,
                _sina_unavailable(factor, "新浪宏观行情未返回该指标"),
            )
        return result


class CompositeMacroProvider:
    name = "fred_sina_macro"

    def __init__(self, *, fred: "FredMacroProvider", sina: SinaMacroProvider) -> None:
        self._fred = fred
        self._sina = sina

    def close(self) -> None:
        self._fred.close()
        self._sina.close()

    def snapshot(self, factor_ids: Sequence[str]) -> dict[str, ObservationValue]:
        requested = tuple(dict.fromkeys(factor_ids))
        unknown = set(requested) - set(MACRO_FACTORS) - set(SINA_MACRO_FACTORS)
        if unknown:
            raise ValueError(f"unknown macro factor: {sorted(unknown)[0]}")
        fred_ids = tuple(item for item in requested if item in MACRO_FACTORS)
        sina_ids = tuple(item for item in requested if item in SINA_MACRO_FACTORS)
        return {
            **self._fred.snapshot(fred_ids),
            **self._sina.snapshot(sina_ids),
        }


class FredMacroProvider:
    name = "fred"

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

    def snapshot(self, factor_ids: Sequence[str]) -> dict[str, ObservationValue]:
        requested: list[MacroFactor] = []
        for factor_id in dict.fromkeys(factor_ids):
            try:
                requested.append(MACRO_FACTORS[factor_id])
            except KeyError as exc:
                raise ValueError(f"unknown macro factor: {factor_id}") from exc

        if self._api_key is None or not self._api_key.get_secret_value().strip():
            return {
                factor.id: self._fetch_factor_csv(factor)
                for factor in requested
            }

        return {factor.id: self._fetch_factor(factor) for factor in requested}

    def _fetch_factor_csv(self, factor: MacroFactor) -> ObservationValue:
        start_date = (self._now() - timedelta(days=45)).date().isoformat()
        try:
            response = self._client.get(
                FRED_CSV_URL,
                params={"id": factor.series_id, "cosd": start_date},
                timeout=self._timeout,
                follow_redirects=False,
            )
            response.raise_for_status()
        except httpx.TimeoutException:
            return _unavailable(factor, "FRED 免密数据请求超时")
        except httpx.HTTPError:
            return _unavailable(factor, "FRED 免密数据源暂不可用")

        observations: list[tuple[datetime, float]] = []
        try:
            rows = csv.DictReader(response.text.splitlines())
            for row in rows:
                number = _number(row.get(factor.series_id))
                observed_date = row.get("observation_date") or row.get("DATE")
                try:
                    observed_at = datetime.strptime(str(observed_date), "%Y-%m-%d").replace(
                        tzinfo=timezone.utc,
                    )
                except ValueError:
                    continue
                if number is not None:
                    observations.append((observed_at, number))
        except (csv.Error, UnicodeError):
            return _unavailable(factor, "FRED 免密响应格式异常")
        return self._build_observation(
            factor,
            observations,
            message="FRED 官方日频数据（免密 CSV）",
        )

    def _fetch_factor(self, factor: MacroFactor) -> ObservationValue:
        try:
            response = self._client.get(
                FRED_OBSERVATIONS_URL,
                params={
                    "series_id": factor.series_id,
                    "api_key": self._api_key.get_secret_value(),
                    "file_type": "json",
                    "sort_order": "desc",
                    "limit": 10,
                },
                timeout=self._timeout,
                follow_redirects=False,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException:
            return _unavailable(factor, "FRED 请求超时")
        except (httpx.HTTPError, ValueError):
            return _unavailable(factor, "FRED 数据源暂不可用")

        rows = payload.get("observations") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return _unavailable(factor, "FRED 响应缺少有效观测值")
        observations: list[tuple[datetime, float]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            number = _number(row.get("value"))
            try:
                observed_at = datetime.strptime(str(row.get("date")), "%Y-%m-%d").replace(
                    tzinfo=timezone.utc,
                )
            except ValueError:
                continue
            if number is not None:
                observations.append((observed_at, number))
        return self._build_observation(
            factor,
            observations,
            message="FRED 日频宏观数据",
        )

    def _build_observation(
        self,
        factor: MacroFactor,
        observations: list[tuple[datetime, float]],
        *,
        message: str,
    ) -> ObservationValue:
        observations.sort(key=lambda item: item[0], reverse=True)
        if not observations:
            return _unavailable(factor, "FRED 响应缺少有效观测值")

        as_of, value = observations[0]
        previous = observations[1][1] if len(observations) > 1 else None
        change_pct = None
        if previous not in (None, 0):
            change_pct = (value / previous - 1) * 100
            if not isfinite(change_pct):
                return _unavailable(factor, "FRED 响应包含无效涨跌幅")
        now = self._now()
        age = delay_minutes(as_of, now)
        availability = DataAvailability.DELAYED if age <= 5 * 24 * 60 else DataAvailability.STALE
        return ObservationValue(
            id=factor.id,
            name=factor.name,
            value=value,
            change_pct=change_pct,
            unit=factor.unit,
            stamp=DataStamp(
                source=f"FRED {factor.series_id}",
                as_of=as_of,
                availability=availability,
                delay_minutes=age,
                message=message,
            ),
        )
