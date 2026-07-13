import time
from collections.abc import Callable
from datetime import datetime, timezone

from novae_api.models.signals import SignalSnapshot
from novae_api.providers.astock.eastmoney import (
    EASTMONEY_BOARD_URL,
    EastmoneyClient,
)
from novae_api.providers.astock.symbols import Exchange, InstrumentKind, normalize_symbol
from novae_api.providers.base import (
    MalformedProviderResponse,
    ProviderResult,
    SourceUnavailable,
)

ASTOCK_FILTER = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
SIGNAL_FIELDS = "f2,f3,f12,f14,f62,f100,f184"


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


class EastmoneySignalSnapshotProvider:
    name = "eastmoney-push2"

    def __init__(
        self,
        *,
        client: EastmoneyClient | None = None,
        page_size: int = 500,
        ttl_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not 1 <= page_size <= 5_000:
            raise ValueError("page_size must be between 1 and 5000")
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be positive")
        self._client = client or EastmoneyClient()
        self._owns_client = client is None
        self._page_size = page_size
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._cached_result: ProviderResult[dict[str, SignalSnapshot]] | None = None
        self._cache_expires_at = 0.0

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch(
        self,
        *,
        force_refresh: bool = False,
    ) -> ProviderResult[dict[str, SignalSnapshot]]:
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
