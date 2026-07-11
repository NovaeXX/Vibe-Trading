from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx

from novae_api.models.market import Quote
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import (
    MalformedProviderResponse,
    ProviderResult,
    SourceTimeout,
    SourceUnavailable,
)

TENCENT_QUOTE_URL = "https://qt.gtimg.cn/q="
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def _optional_float(value: str | None) -> float | None:
    if value is None or value.strip() in {"", "-", "--", "~"}:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _scaled(value: str | None, multiplier: float) -> float | None:
    number = _optional_float(value)
    return number * multiplier if number is not None else None


def _positive_price(value: str | None) -> float | None:
    number = _optional_float(value)
    return number if number is not None and number > 0 else None


def _quote_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y%m%d%H%M%S").replace(tzinfo=SHANGHAI_TZ)
    except ValueError:
        return None


class TencentQuoteProvider:
    name = "tencent"

    def __init__(self, *, client: httpx.Client | None = None, timeout: float = 10.0) -> None:
        self._client = client or httpx.Client(
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
        )
        self._owns_client = client is None
        self._timeout = timeout

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_quotes(
        self,
        symbols: list[AStockSymbol],
    ) -> ProviderResult[dict[str, Quote]]:
        if not symbols:
            return ProviderResult(
                source=self.name,
                as_of=datetime.now(timezone.utc),
                data={},
            )

        requested = {symbol.tencent: symbol for symbol in symbols}
        url = TENCENT_QUOTE_URL + ",".join(requested)
        try:
            response = self._client.get(url, timeout=self._timeout)
            response.raise_for_status()
        except httpx.TimeoutException as error:
            raise SourceTimeout("tencent quote request timed out") from error
        except httpx.HTTPError as error:
            raise SourceUnavailable(f"tencent quote request failed: {error}") from error

        try:
            text = response.content.decode("gbk")
        except UnicodeDecodeError as error:
            raise MalformedProviderResponse("tencent response is not valid GBK") from error

        quotes: dict[str, Quote] = {}
        timestamps: list[datetime] = []
        for line in text.split(";"):
            if "=" not in line or '"' not in line:
                continue
            provider_symbol = line.split("=", 1)[0].rsplit("_", 1)[-1].strip().lower()
            symbol = requested.get(provider_symbol)
            if symbol is None:
                continue
            try:
                values = line.split('"', 2)[1].split("~")
            except IndexError:
                continue
            if len(values) < 53 or not values[1].strip():
                continue

            timestamp = _quote_time(values[30])
            if timestamp is not None:
                timestamps.append(timestamp)
            quotes[symbol.qualified] = Quote(
                code=symbol.code,
                exchange=symbol.exchange.value,
                name=values[1].strip(),
                price=_positive_price(values[3]),
                previous_close=_positive_price(values[4]),
                open=_positive_price(values[5]),
                volume=_scaled(values[6], 100),
                pct=_optional_float(values[32]),
                high=_positive_price(values[33]),
                low=_positive_price(values[34]),
                amount=_scaled(values[37], 10_000),
                turnover=_optional_float(values[38]),
                pe_ttm=_optional_float(values[39]),
                amplitude=_optional_float(values[43]),
                market_cap=_scaled(values[44], 100_000_000),
                float_market_cap=_scaled(values[45], 100_000_000),
                pb=_optional_float(values[46]),
                limit_up=_positive_price(values[47]),
                limit_down=_positive_price(values[48]),
                volume_ratio=_optional_float(values[49]),
                pe_static=_optional_float(values[52]),
                timestamp=timestamp,
            )

        if not quotes:
            raise SourceUnavailable("tencent returned no usable quotes")

        missing = sorted(symbol.qualified for symbol in symbols if symbol.qualified not in quotes)
        warnings = (f"tencent missing quotes: {', '.join(missing)}",) if missing else ()
        as_of = max(timestamps) if timestamps else datetime.now(timezone.utc)
        return ProviderResult(
            source=self.name,
            as_of=as_of,
            data=quotes,
            warnings=warnings,
        )
