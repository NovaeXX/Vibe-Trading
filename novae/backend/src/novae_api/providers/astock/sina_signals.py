import csv
import json
import time
from collections.abc import Callable
from datetime import datetime, timezone

import httpx

from novae_api.models.signals import SignalSnapshot
from novae_api.providers.astock.sina import SINA_BOARD_URL, USER_AGENT
from novae_api.providers.astock.symbols import (
    AStockSymbol,
    Exchange,
    InstrumentKind,
    normalize_symbol,
)
from novae_api.providers.base import (
    MalformedProviderResponse,
    ProviderResult,
    SourceTimeout,
    SourceUnavailable,
)

SINA_MONEY_FLOW_URL = (
    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "MoneyFlow.ssl_bkzj_ssggzj"
)
SINA_SECTOR_MEMBERS_URL = (
    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "Market_Center.getHQNodeData"
)


def _number(value) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _percent(value) -> float | None:
    number = _number(value)
    return round(number * 100, 6) if number is not None else None


class SinaSignalSnapshotProvider:
    name = "sina-moneyflow"

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        timeout: float = 30.0,
        ttl_seconds: int = 60,
        industry_ttl_seconds: int = 86_400,
        request_interval_seconds: float = 0.1,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if ttl_seconds < 1 or industry_ttl_seconds < 1:
            raise ValueError("cache TTL must be positive")
        if request_interval_seconds < 0:
            raise ValueError("request interval cannot be negative")
        self._client = client or httpx.Client(
            headers={
                "User-Agent": USER_AGENT,
                "Referer": "https://money.finance.sina.com.cn/moneyflow/",
            },
            timeout=timeout,
            follow_redirects=True,
        )
        self._owns_client = client is None
        self._timeout = timeout
        self._ttl_seconds = ttl_seconds
        self._industry_ttl_seconds = industry_ttl_seconds
        self._request_interval_seconds = request_interval_seconds
        self._clock = clock
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._sleep = sleep
        self._flow_cache: tuple[
            float,
            ProviderResult[dict[str, SignalSnapshot]],
        ] | None = None
        self._industry_cache: tuple[
            float,
            dict[str, str],
            tuple[str, ...],
        ] | None = None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch(
        self,
        symbols: list[AStockSymbol] | None = None,
    ) -> ProviderResult[dict[str, SignalSnapshot]]:
        if symbols is None:
            return self._market_flow()
        unique = {symbol.qualified: symbol for symbol in dict.fromkeys(symbols)}
        if not unique:
            return ProviderResult(source=self.name, as_of=self._now(), data={})

        flow = self._market_flow()
        warnings = list(flow.warnings)
        try:
            industries, industry_warnings = self._industry_map()
            warnings.extend(industry_warnings)
        except (SourceTimeout, SourceUnavailable, MalformedProviderResponse) as error:
            industries = {}
            warnings.append(f"新浪行业归属不可用: {error}")

        rows: dict[str, SignalSnapshot] = {}
        for key in unique:
            snapshot = flow.data.get(key)
            if snapshot is None:
                continue
            rows[key] = snapshot.model_copy(
                update={"industry": industries.get(key)}
            )
        missing = sorted(set(unique) - set(rows))
        if missing:
            warnings.append(f"新浪缺少候选信号: {', '.join(missing[:10])}")
        if not rows:
            raise SourceUnavailable("sina returned no requested signal snapshots")
        return ProviderResult(
            source=self.name,
            as_of=flow.as_of,
            data=rows,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def _market_flow(self) -> ProviderResult[dict[str, SignalSnapshot]]:
        cached = self._flow_cache
        if cached is not None and self._clock() < cached[0]:
            return cached[1]
        response = self._get(
            SINA_MONEY_FLOW_URL,
            params={
                "page": "1",
                "num": "10000",
                "sort": "symbol",
                "asc": "1",
                "bankuai": "",
                "shichang": "",
            },
        )
        try:
            payload = response.json()
        except ValueError as error:
            raise MalformedProviderResponse(
                "sina returned invalid money-flow JSON"
            ) from error
        if not isinstance(payload, list):
            raise MalformedProviderResponse(
                "sina money-flow payload must be a list"
            )

        rows: dict[str, SignalSnapshot] = {}
        for raw in payload:
            snapshot = self._map_flow(raw)
            if snapshot is None:
                continue
            rows[snapshot.qualified] = snapshot
        if not rows:
            raise SourceUnavailable("sina returned no usable money-flow rows")
        result = ProviderResult(
            source=self.name,
            as_of=self._now(),
            data=rows,
        )
        self._flow_cache = (self._clock() + self._ttl_seconds, result)
        return result

    def _industry_map(self) -> tuple[dict[str, str], tuple[str, ...]]:
        cached = self._industry_cache
        if cached is not None and self._clock() < cached[0]:
            return cached[1], cached[2]

        response = self._get(SINA_BOARD_URL, params={"param": "industry"})
        try:
            source = response.content.decode("gb18030")
            payload = json.loads(source.split("=", 1)[1].strip().rstrip(";"))
        except (UnicodeDecodeError, IndexError, json.JSONDecodeError) as error:
            raise MalformedProviderResponse(
                "sina returned invalid industry catalog"
            ) from error
        if not isinstance(payload, dict):
            raise MalformedProviderResponse(
                "sina industry catalog must be an object"
            )

        sectors: list[tuple[str, str, int]] = []
        for key, raw in payload.items():
            if not isinstance(raw, str):
                continue
            fields = next(csv.reader([raw]))
            if len(fields) < 3 or not fields[1].strip():
                continue
            try:
                member_count = max(1, int(float(fields[2])))
            except (TypeError, ValueError):
                member_count = 500
            sectors.append(
                (fields[0].strip() or str(key), fields[1].strip(), member_count)
            )
        if not sectors:
            raise SourceUnavailable("sina returned no industry catalog rows")

        mapping: dict[str, str] = {}
        failed = 0
        page_size = 80
        detail_request_count = 0
        for node, industry, _member_count in sectors:
            sector_failed = False
            for page in range(1, 21):
                if detail_request_count and self._request_interval_seconds:
                    self._sleep(self._request_interval_seconds)
                detail_request_count += 1
                try:
                    detail = self._get(
                        SINA_SECTOR_MEMBERS_URL,
                        params={
                            "page": str(page),
                            "num": str(page_size),
                            "sort": "symbol",
                            "asc": "1",
                            "node": node,
                            "symbol": "",
                            "_s_r_a": "page",
                        },
                    )
                    members = detail.json()
                except (SourceTimeout, SourceUnavailable, ValueError):
                    sector_failed = True
                    break
                if not isinstance(members, list):
                    sector_failed = True
                    break
                for member in members:
                    key = self._qualified_member(member)
                    if key is not None:
                        mapping.setdefault(key, industry)
                if len(members) < page_size:
                    break
            if sector_failed:
                failed += 1

        if not mapping:
            raise SourceUnavailable("sina returned no industry members")
        warnings: tuple[str, ...] = ()
        if failed:
            warnings = (f"新浪行业归属有 {failed} 个板块读取失败",)
        self._industry_cache = (
            self._clock() + self._industry_ttl_seconds,
            mapping,
            warnings,
        )
        return mapping, warnings

    def _get(self, url: str, *, params: dict[str, str]) -> httpx.Response:
        try:
            response = self._client.get(url, params=params, timeout=self._timeout)
            response.raise_for_status()
            return response
        except httpx.TimeoutException as error:
            raise SourceTimeout("sina signal request timed out") from error
        except httpx.HTTPError as error:
            raise SourceUnavailable(f"sina signal request failed: {error}") from error

    @staticmethod
    def _map_flow(raw) -> SignalSnapshot | None:
        if not isinstance(raw, dict):
            return None
        provider_symbol = str(raw.get("symbol") or "").strip().lower()
        name = str(raw.get("name") or "").strip()
        if len(provider_symbol) != 8 or not name:
            return None
        try:
            symbol = normalize_symbol(provider_symbol)
        except ValueError:
            return None
        if (
            symbol.exchange not in {Exchange.SHANGHAI, Exchange.SHENZHEN}
            or symbol.kind is not InstrumentKind.EQUITY
        ):
            return None
        price = _number(raw.get("trade"))
        return SignalSnapshot(
            code=symbol.code,
            exchange=symbol.exchange.value,
            name=name,
            price=price if price is not None and price > 0 else None,
            pct=_percent(raw.get("changeratio")),
            main_net_inflow=_number(raw.get("r0_net")),
            main_net_ratio=_percent(raw.get("r0_ratio")),
        )

    @staticmethod
    def _qualified_member(raw) -> str | None:
        if not isinstance(raw, dict):
            return None
        provider_symbol = str(raw.get("symbol") or "").strip().lower()
        try:
            symbol = normalize_symbol(provider_symbol)
        except ValueError:
            return None
        if (
            symbol.exchange not in {Exchange.SHANGHAI, Exchange.SHENZHEN}
            or symbol.kind is not InstrumentKind.EQUITY
        ):
            return None
        return symbol.qualified
