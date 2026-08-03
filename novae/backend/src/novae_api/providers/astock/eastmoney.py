import random
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timezone

import httpx

from novae_api.models.market import (
    BoardKind,
    BoardSnapshot,
    MarketSentiment,
    Quote,
)
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import (
    MalformedProviderResponse,
    ProviderCircuitOpen,
    ProviderResult,
    SourceRateLimited,
    SourceTimeout,
    SourceUnavailable,
)

EASTMONEY_QUOTE_URL = "https://push2.eastmoney.com/api/qt/stock/get"
EASTMONEY_BOARD_URL = "https://push2.eastmoney.com/api/qt/clist/get"
EASTMONEY_SECTOR_URL = "https://push2.eastmoney.com/api/qt/slist/get"
EASTMONEY_LIMIT_POOL_BASE_URL = "https://push2ex.eastmoney.com"
LIMIT_POOL_TOKEN = "7eea3edcaed734bea9cbfc24409ed989"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
)
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class EastmoneyThrottle:
    def __init__(
        self,
        *,
        min_interval: float = 1.0,
        jitter: Callable[[], float] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if min_interval < 0:
            raise ValueError("min_interval cannot be negative")
        self.min_interval = min_interval
        self._jitter = jitter or (lambda: random.uniform(0.1, 0.5))
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_completed_at: float | None = None

    @contextmanager
    def slot(self) -> Iterator[None]:
        with self._lock:
            if self._last_completed_at is not None:
                elapsed = self._clock() - self._last_completed_at
                wait = self.min_interval - elapsed
                if wait > 0:
                    self._sleep(wait + max(0.0, self._jitter()))
            try:
                yield
            finally:
                self._last_completed_at = self._clock()


class CircuitBreaker:
    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        reset_after: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be positive")
        self.failure_threshold = failure_threshold
        self.reset_after = reset_after
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None

    def before_call(self) -> None:
        with self._lock:
            if self._opened_at is None:
                return
            if self._clock() - self._opened_at >= self.reset_after:
                self._opened_at = None
                self._failures = 0
                return
            raise ProviderCircuitOpen("eastmoney circuit is open")

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._opened_at = self._clock()


_SHARED_THROTTLE = EastmoneyThrottle()
_SHARED_CIRCUIT = CircuitBreaker()


class EastmoneyClient:
    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        throttle: EastmoneyThrottle = _SHARED_THROTTLE,
        circuit_breaker: CircuitBreaker = _SHARED_CIRCUIT,
        timeout: float = 15.0,
        max_retries: int = 2,
        trust_env: bool = True,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        self._client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            trust_env=trust_env,
        )
        self._owns_client = client is None
        self._throttle = throttle
        self._circuit = circuit_breaker
        self._timeout = timeout
        self._max_retries = max_retries
        self._sleep = sleep

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def get_json(self, url: str, *, params: dict | None = None) -> dict:
        host = (httpx.URL(url).host or "").lower()
        if host != "eastmoney.com" and not host.endswith(".eastmoney.com"):
            raise ValueError(f"not an Eastmoney URL: {url}")

        self._circuit.before_call()
        for attempt in range(self._max_retries + 1):
            try:
                with self._throttle.slot():
                    response = self._client.get(url, params=params, timeout=self._timeout)
            except httpx.TimeoutException as error:
                if attempt < self._max_retries:
                    self._sleep(0.6 * (2**attempt))
                    continue
                self._circuit.record_failure()
                raise SourceTimeout("eastmoney request timed out") from error
            except httpx.HTTPError as error:
                if attempt < self._max_retries:
                    self._sleep(0.6 * (2**attempt))
                    continue
                self._circuit.record_failure()
                raise SourceUnavailable(f"eastmoney transport failed: {error}") from error

            if response.status_code in RETRYABLE_STATUS and attempt < self._max_retries:
                self._sleep(0.6 * (2**attempt))
                continue
            if response.status_code == 429:
                self._circuit.record_failure()
                raise SourceRateLimited("eastmoney rate limit reached")
            if response.status_code == 403:
                self._circuit.record_failure()
                raise SourceUnavailable("eastmoney rejected this server IP")
            if response.is_error:
                self._circuit.record_failure()
                raise SourceUnavailable(
                    f"eastmoney returned HTTP {response.status_code}"
                )

            try:
                payload = response.json()
            except ValueError as error:
                self._circuit.record_failure()
                raise MalformedProviderResponse("eastmoney returned invalid JSON") from error
            if not isinstance(payload, dict):
                self._circuit.record_failure()
                raise MalformedProviderResponse("eastmoney JSON root must be an object")
            self._circuit.record_success()
            return payload

        raise SourceUnavailable("eastmoney request exhausted retries")


def _number(value) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _positive(value) -> float | None:
    number = _number(value)
    return number if number is not None and number > 0 else None


def _timestamp(value) -> datetime | None:
    number = _number(value)
    if number is None or number <= 0:
        return None
    try:
        return datetime.fromtimestamp(number, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


class EastmoneySectorProvider:
    name = "eastmoney-sector"

    def __init__(self, *, client: EastmoneyClient | None = None) -> None:
        self._client = client or EastmoneyClient(
            circuit_breaker=CircuitBreaker(),
            trust_env=False,
        )
        self._owns_client = client is None
        self._cache: dict[str, str | None] = {}
        self._lock = threading.RLock()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_primary_sector(self, symbol: AStockSymbol) -> str | None:
        with self._lock:
            if symbol.qualified in self._cache:
                return self._cache[symbol.qualified]

        payload = self._client.get_json(
            EASTMONEY_SECTOR_URL,
            params={
                "secid": symbol.eastmoney_secid,
                "spt": "3",
                "pi": "0",
                "pz": "20",
                "po": "1",
                "fields": "f12,f14,f3,f128",
            },
        )
        data = payload.get("data")
        diff = data.get("diff") if isinstance(data, dict) else None
        rows = diff.values() if isinstance(diff, dict) else diff if isinstance(diff, list) else []
        sector = next(
            (
                str(row.get("f14") or "").strip()
                for row in rows
                if isinstance(row, dict) and str(row.get("f14") or "").strip()
            ),
            None,
        )
        with self._lock:
            self._cache[symbol.qualified] = sector
        return sector


class EastmoneyQuoteProvider:
    name = "eastmoney"

    def __init__(self, *, client: EastmoneyClient | None = None) -> None:
        self._client = client or EastmoneyClient()
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_quotes(
        self,
        symbols: list[AStockSymbol],
    ) -> ProviderResult[dict[str, Quote]]:
        quotes: dict[str, Quote] = {}
        timestamps: list[datetime] = []
        warnings: list[str] = []
        fields = ",".join(
            (
                "f43",
                "f44",
                "f45",
                "f46",
                "f47",
                "f48",
                "f51",
                "f52",
                "f57",
                "f58",
                "f60",
                "f86",
                "f116",
                "f117",
                "f162",
                "f167",
                "f168",
                "f170",
            )
        )
        for symbol in symbols:
            payload = self._client.get_json(
                EASTMONEY_QUOTE_URL,
                params={
                    "secid": symbol.eastmoney_secid,
                    "fltt": "2",
                    "invt": "2",
                    "fields": fields,
                },
            )
            data = payload.get("data")
            if not isinstance(data, dict) or not str(data.get("f58") or "").strip():
                warnings.append(f"eastmoney missing quote: {symbol.qualified}")
                continue
            timestamp = _timestamp(data.get("f86"))
            if timestamp is not None:
                timestamps.append(timestamp)
            quotes[symbol.qualified] = Quote(
                code=symbol.code,
                exchange=symbol.exchange.value,
                name=str(data["f58"]).strip(),
                price=_positive(data.get("f43")),
                high=_positive(data.get("f44")),
                low=_positive(data.get("f45")),
                open=_positive(data.get("f46")),
                volume=_number(data.get("f47")),
                amount=_number(data.get("f48")),
                limit_up=_positive(data.get("f51")),
                limit_down=_positive(data.get("f52")),
                previous_close=_positive(data.get("f60")),
                market_cap=_number(data.get("f116")),
                float_market_cap=_number(data.get("f117")),
                pe_ttm=_number(data.get("f162")),
                pb=_number(data.get("f167")),
                turnover=_number(data.get("f168")),
                pct=_number(data.get("f170")),
                timestamp=timestamp,
            )

        if not quotes:
            raise SourceUnavailable("eastmoney returned no usable quotes")
        return ProviderResult(
            source=self.name,
            as_of=max(timestamps) if timestamps else datetime.now(timezone.utc),
            data=quotes,
            warnings=tuple(warnings),
        )


def _integer(value) -> int | None:
    number = _number(value)
    return int(number) if number is not None else None


class EastmoneyMarketProvider:
    name = "eastmoney"

    def __init__(self, *, client: EastmoneyClient | None = None) -> None:
        self._client = client or EastmoneyClient()
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_boards(
        self,
        kind: BoardKind,
        *,
        limit: int = 12,
    ) -> ProviderResult[list[BoardSnapshot]]:
        if not 1 <= limit <= 100:
            raise ValueError("board limit must be between 1 and 100")
        board_type = "2" if kind is BoardKind.INDUSTRY else "3"
        payload = self._client.get_json(
            EASTMONEY_BOARD_URL,
            params={
                "pn": "1",
                "pz": "100",
                "po": "1",
                "np": "1",
                "fltt": "2",
                "invt": "2",
                "fid": "f3",
                "fs": f"m:90+t:{board_type}+f:!50",
                "fields": "f3,f12,f14,f62,f104,f105,f136,f140,f184",
            },
        )
        data = payload.get("data")
        raw_rows = data.get("diff") if isinstance(data, dict) else None
        if not isinstance(raw_rows, list) or not raw_rows:
            raise SourceUnavailable(f"eastmoney returned no {kind.value} boards")

        rows: list[BoardSnapshot] = []
        for raw in raw_rows:
            if not isinstance(raw, dict):
                continue
            code = str(raw.get("f12") or "").strip()
            name = str(raw.get("f14") or "").strip()
            if not code or not name:
                continue
            rows.append(
                BoardSnapshot(
                    rank=len(rows) + 1,
                    kind=kind,
                    code=code,
                    name=name,
                    pct=_number(raw.get("f3")),
                    up_count=_integer(raw.get("f104")),
                    down_count=_integer(raw.get("f105")),
                    leader=str(raw.get("f140") or "").strip() or None,
                    leader_pct=_number(raw.get("f136")),
                    main_net_inflow=_number(raw.get("f62")),
                    main_net_ratio=_number(raw.get("f184")),
                )
            )
            if len(rows) >= limit:
                break
        if not rows:
            raise SourceUnavailable(f"eastmoney returned malformed {kind.value} boards")
        return ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=rows,
        )

    def _fetch_limit_pool(self, endpoint: str, sort: str, trade_date: date) -> list[dict]:
        payload = self._client.get_json(
            f"{EASTMONEY_LIMIT_POOL_BASE_URL}/{endpoint}",
            params={
                "ut": LIMIT_POOL_TOKEN,
                "dpt": "wz.ztzt",
                "Pageindex": "0",
                "pagesize": "10000",
                "sort": sort,
                "date": trade_date.strftime("%Y%m%d"),
            },
        )
        data = payload.get("data")
        if data is None:
            raise SourceUnavailable(f"eastmoney limit pool {endpoint} has no data")
        pool = data.get("pool") if isinstance(data, dict) else None
        if not isinstance(pool, list):
            raise MalformedProviderResponse(
                f"eastmoney limit pool {endpoint} has invalid shape"
            )
        return [row for row in pool if isinstance(row, dict)]

    def fetch_sentiment(
        self,
        trade_date: date,
    ) -> ProviderResult[MarketSentiment]:
        limit_up = self._fetch_limit_pool("getTopicZTPool", "fbt:asc", trade_date)
        broken = self._fetch_limit_pool("getTopicZBPool", "fbt:asc", trade_date)
        limit_down = self._fetch_limit_pool("getTopicDTPool", "fund:asc", trade_date)

        ladder: dict[int, int] = {}
        for row in limit_up:
            streak = _integer(row.get("lbc"))
            if streak is None or streak < 1:
                continue
            ladder[streak] = ladder.get(streak, 0) + 1
        attempts = len(limit_up) + len(broken)
        return ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=MarketSentiment(
                trade_date=trade_date,
                limit_up_count=len(limit_up),
                broken_limit_count=len(broken),
                limit_down_count=len(limit_down),
                break_rate=(round(len(broken) / attempts * 100, 1) if attempts else None),
                max_streak=max(ladder) if ladder else None,
                streak_ladder=dict(sorted(ladder.items())),
            ),
        )
