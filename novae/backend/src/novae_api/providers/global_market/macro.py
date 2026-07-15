from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import csv
import logging
from math import isfinite
import re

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
FRED_SECRET_PATTERN = re.compile(r"([?&]api_key=)[^&\s\"]+")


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


MACRO_FACTORS = {
    "brent": MacroFactor("brent", "布伦特原油", "DCOILBRENTEU", "美元/桶"),
    "vix": MacroFactor("vix", "恐慌指数", "VIXCLS", "点"),
    "broad-dollar": MacroFactor("broad-dollar", "广义美元指数", "DTWEXBGS", "点"),
    "treasury-2y": MacroFactor("treasury-2y", "美国 2 年期国债收益率", "DGS2", "%"),
    "treasury-10y": MacroFactor("treasury-10y", "美国 10 年期国债收益率", "DGS10", "%"),
    "natural-gas": MacroFactor("natural-gas", "美国天然气现货", "DHHNGSP", "美元/百万英热"),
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
