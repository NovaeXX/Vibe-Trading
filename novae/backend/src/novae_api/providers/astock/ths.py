from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import httpx
from pydantic import Field

from novae_api.models.common import ContractModel
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderResult, SourceTimeout, SourceUnavailable

THS_HOT_URL = "http://zx.10jqka.com.cn/event/api/getharden/date/{date}/orderby/date/orderway/desc/charset/GBK/"
THS_POPULARITY_URL = "https://dq.10jqka.com.cn/fuyao/hot_list_data/out/hot_list/v1/stock"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
)
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class HotReason(ContractModel):
    code: str = Field(min_length=6, max_length=6)
    exchange: str
    name: str = Field(min_length=1)
    reason: str | None = None
    price: float | None = None
    pct: float | None = None
    turnover: float | None = None
    amount: float | None = None
    large_order_net: float | None = None


class ThsPopularityItem(ContractModel):
    code: str = Field(min_length=6, max_length=6)
    exchange: str
    name: str = Field(min_length=1)
    rank: int = Field(ge=1)
    heat: float | None = Field(default=None, ge=0)
    rank_change: int | None = None
    pct: float | None = None
    popularity_tag: str | None = None
    concepts: list[str] = Field(default_factory=list)


def _number(value) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class ThsProvider:
    name = "ths"

    def __init__(self, *, client: httpx.Client | None = None, timeout: float = 10.0) -> None:
        self._client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        self._owns_client = client is None
        self._timeout = timeout

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_hot_reasons(
        self,
        trading_date: date | None = None,
    ) -> ProviderResult[list[HotReason]]:
        target_date = trading_date or datetime.now(SHANGHAI_TZ).date()
        try:
            response = self._client.get(
                THS_HOT_URL.format(date=target_date.isoformat()),
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as error:
            raise SourceTimeout("ths hot-reason request timed out") from error
        except (httpx.HTTPError, ValueError) as error:
            raise SourceUnavailable(f"ths hot-reason request failed: {error}") from error

        if str(payload.get("errocode", 0)) != "0":
            raise SourceUnavailable(
                f"ths hot-reason upstream error: {payload.get('errormsg', '')}"
            )
        rows: list[HotReason] = []
        for raw in payload.get("data") or []:
            if not isinstance(raw, dict):
                continue
            try:
                symbol = normalize_symbol(str(raw.get("code") or ""))
            except ValueError:
                continue
            name = str(raw.get("name") or "").strip()
            if not name:
                continue
            reason = str(raw.get("reason") or "").strip() or None
            rows.append(
                HotReason(
                    code=symbol.code,
                    exchange=symbol.exchange.value,
                    name=name,
                    reason=reason,
                    price=_number(raw.get("close")),
                    pct=_number(raw.get("zhangfu")),
                    turnover=_number(raw.get("huanshou")),
                    amount=_number(raw.get("chengjiaoe")),
                    large_order_net=_number(raw.get("ddejingliang")),
                )
            )
        return ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=rows,
        )

    def fetch_popularity(
        self,
        period: str = "day",
    ) -> ProviderResult[list[ThsPopularityItem]]:
        if period not in {"hour", "day"}:
            raise ValueError("THS popularity period must be hour or day")
        try:
            response = self._client.get(
                THS_POPULARITY_URL,
                params={
                    "stock_type": "a",
                    "type": period,
                    "list_type": "normal",
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as error:
            raise SourceTimeout("ths popularity request timed out") from error
        except (httpx.HTTPError, ValueError) as error:
            raise SourceUnavailable(f"ths popularity request failed: {error}") from error
        if not isinstance(payload, dict) or str(payload.get("status_code")) != "0":
            raise SourceUnavailable(
                f"ths popularity upstream error: {payload.get('status_msg', '') if isinstance(payload, dict) else 'invalid payload'}"
            )
        data = payload.get("data")
        raw_rows = data.get("stock_list") if isinstance(data, dict) else None
        if not isinstance(raw_rows, list):
            raise SourceUnavailable("ths popularity payload has no stock list")

        rows: list[ThsPopularityItem] = []
        for raw in raw_rows:
            if not isinstance(raw, dict):
                continue
            try:
                symbol = normalize_symbol(str(raw.get("code") or ""))
                rank = int(raw.get("order"))
            except (TypeError, ValueError):
                continue
            name = str(raw.get("name") or "").strip()
            if not name:
                continue
            tag = raw.get("tag") if isinstance(raw.get("tag"), dict) else {}
            concepts = tag.get("concept_tag")
            rows.append(
                ThsPopularityItem(
                    code=symbol.code,
                    exchange=symbol.exchange.value,
                    name=name,
                    rank=rank,
                    heat=_number(raw.get("rate")),
                    rank_change=(
                        int(raw["hot_rank_chg"])
                        if raw.get("hot_rank_chg") not in (None, "")
                        else None
                    ),
                    pct=_number(raw.get("rise_and_fall")),
                    popularity_tag=str(tag.get("popularity_tag") or "").strip() or None,
                    concepts=[
                        str(item).strip()
                        for item in concepts
                        if str(item).strip()
                    ]
                    if isinstance(concepts, list)
                    else [],
                )
            )
        rows.sort(key=lambda item: (item.rank, item.code))
        return ProviderResult(
            source="ths_popularity",
            as_of=datetime.now(timezone.utc),
            data=rows,
        )
