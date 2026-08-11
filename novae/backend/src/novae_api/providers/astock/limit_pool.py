from datetime import date, datetime, timezone

from novae_api.models.auction import LimitPoolItem, LimitPoolKind, LimitPoolSnapshot
from novae_api.providers.astock.eastmoney import (
    EASTMONEY_LIMIT_POOL_BASE_URL,
    LIMIT_POOL_TOKEN,
    EastmoneyClient,
)
from novae_api.providers.astock.symbols import is_mvp_security, normalize_symbol
from novae_api.providers.base import MalformedProviderResponse, ProviderResult, SourceUnavailable


def _number(value) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _integer(value) -> int | None:
    number = _number(value)
    return int(number) if number is not None else None


def _scaled_price(value) -> float | None:
    number = _number(value)
    return number / 1000 if number is not None and number > 0 else None


def _format_time(value) -> str | None:
    if value in (None, ""):
        return None
    raw = str(value).split(".", 1)[0].zfill(6)
    if len(raw) != 6 or not raw.isdigit():
        return None
    return f"{raw[:2]}:{raw[2:4]}:{raw[4:]}"


def _board_stat(raw: dict) -> str | None:
    value = raw.get("zttj")
    if not isinstance(value, dict):
        return None
    days = _integer(value.get("days"))
    count = _integer(value.get("ct"))
    if days is None or count is None or days < 1 or count < 1 or count > days:
        return None
    return f"{days}天{count}板"


class EastmoneyLimitPoolProvider:
    name = "eastmoney-limit-pool"
    _ENDPOINTS = (
        (LimitPoolKind.LIMIT_UP, "getTopicZTPool", "fbt:asc"),
        (LimitPoolKind.BROKEN, "getTopicZBPool", "fbt:asc"),
        (LimitPoolKind.LIMIT_DOWN, "getTopicDTPool", "fund:asc"),
        (LimitPoolKind.PREVIOUS_LIMIT_UP, "getYesterdayZTPool", "zs:desc"),
    )

    def __init__(self, *, client: EastmoneyClient | None = None) -> None:
        self._client = client or EastmoneyClient()
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_snapshot(self, trade_date: date) -> ProviderResult[LimitPoolSnapshot]:
        pools: dict[LimitPoolKind, list[LimitPoolItem]] = {}
        for kind, endpoint, sort in self._ENDPOINTS:
            raw_rows = self._fetch(endpoint, sort, trade_date)
            pools[kind] = [
                item
                for raw in raw_rows
                if (item := self._map_item(kind, raw)) is not None
            ]
        return ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=LimitPoolSnapshot(
                trade_date=trade_date,
                limit_up=pools[LimitPoolKind.LIMIT_UP],
                broken=pools[LimitPoolKind.BROKEN],
                limit_down=pools[LimitPoolKind.LIMIT_DOWN],
                previous_limit_up=pools[LimitPoolKind.PREVIOUS_LIMIT_UP],
            ),
        )

    def _fetch(self, endpoint: str, sort: str, trade_date: date) -> list[dict]:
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

    @staticmethod
    def _map_item(kind: LimitPoolKind, raw: dict) -> LimitPoolItem | None:
        code = str(raw.get("c") or "").strip()
        name = str(raw.get("n") or "").strip()
        try:
            symbol = normalize_symbol(code)
        except ValueError:
            return None
        if not name or not is_mvp_security(symbol, name=name):
            return None
        first_key = "yfbt" if kind is LimitPoolKind.PREVIOUS_LIMIT_UP else "fbt"
        days_key = "ylbc" if kind is LimitPoolKind.PREVIOUS_LIMIT_UP else "lbc"
        return LimitPoolItem(
            kind=kind,
            code=symbol.code,
            exchange=symbol.exchange.value,
            name=name,
            price=_scaled_price(raw.get("p")),
            limit_price=_scaled_price(raw.get("ztp")),
            pct=_number(raw.get("zdp")),
            amount=_number(raw.get("amount")),
            float_cap=_number(raw.get("ltsz")),
            turnover=_number(raw.get("hs")),
            limit_days=_integer(raw.get(days_key)),
            first_seal=_format_time(raw.get(first_key)),
            last_seal=_format_time(raw.get("lbt")),
            seal_fund=_number(raw.get("fund")),
            break_times=_integer(
                raw.get("zbc") if "zbc" in raw else raw.get("oc")
            ),
            amplitude=_number(raw.get("zf")),
            speed=_number(raw.get("zs")),
            industry=str(raw.get("hybk") or "").strip() or None,
            board_stat=_board_stat(raw),
        )
