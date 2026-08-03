import socket
from collections.abc import Callable, Sequence
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from novae_api.models.auction import TradePrint
from novae_api.models.market import Quote
from novae_api.providers.astock.symbols import AStockSymbol, Exchange
from novae_api.providers.base import ProviderResult, SourceUnavailable

TDX_SERVERS: tuple[tuple[str, int], ...] = (
    ("180.153.18.170", 7709),
    ("180.153.18.171", 7709),
    ("218.85.139.19", 7709),
    ("218.85.139.20", 7709),
    ("58.23.131.163", 7709),
    ("60.191.117.167", 7709),
    ("115.238.56.198", 7709),
    ("202.108.253.130", 7709),
    ("124.160.88.183", 7709),
)
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def probe_server(ip: str, port: int, *, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def tdx_client(
    *,
    market: str = "std",
    factory: Callable[..., Any] | None = None,
    probe: Callable[[str, int], bool] = probe_server,
    servers: Sequence[tuple[str, int]] = TDX_SERVERS,
    allow_factory_fallback: bool = True,
):
    if factory is None:
        try:
            from mootdx.quotes import Quotes
        except ImportError as error:
            raise SourceUnavailable("mootdx is not installed") from error
        factory = Quotes.factory

    for server in servers:
        if not probe(*server):
            continue
        try:
            candidate = factory(market=market, server=server)
        except Exception:
            continue
        if _has_market_data(candidate):
            return candidate
    if allow_factory_fallback:
        try:
            candidate = factory(market=market)
            if _has_market_data(candidate):
                return candidate
        except Exception:
            pass
    raise SourceUnavailable(
        "all mootdx quote servers failed the real-market data probe"
    )


def _number(value) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first_value(row: dict, keys: Sequence[str]):
    for key in keys:
        if key in row and row[key] not in (None, ""):
            return row[key]
    return None


def _records(raw) -> list[dict]:
    if raw is None:
        return []
    if hasattr(raw, "to_dict"):
        records = raw.to_dict("records")
        return records if isinstance(records, list) else []
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    if isinstance(raw, dict):
        return [raw]
    return []


def _has_market_data(client) -> bool:
    try:
        raw = client.bars(
            symbol="600519",
            frequency=9,
            start=0,
            offset=1,
        )
    except Exception:
        return False
    return bool(_records(raw))


class MootdxQuoteProvider:
    name = "mootdx"

    def __init__(self, *, client_factory: Callable[[], Any] = tdx_client) -> None:
        self._client_factory = client_factory
        self._client = None

    def _get_client(self):
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    def fetch_quotes(
        self,
        symbols: list[AStockSymbol],
    ) -> ProviderResult[dict[str, Quote]]:
        supported = [
            symbol
            for symbol in symbols
            if symbol.exchange in {Exchange.SHANGHAI, Exchange.SHENZHEN}
        ]
        if not supported:
            raise SourceUnavailable("mootdx has no supported symbols in this request")
        try:
            raw = self._get_client().quotes(symbol=[symbol.code for symbol in supported])
        except Exception as error:
            raise SourceUnavailable(f"mootdx quote request failed: {error}") from error

        requested = {symbol.code: symbol for symbol in supported}
        quotes: dict[str, Quote] = {}
        warnings: list[str] = []
        for index, row in enumerate(_records(raw)):
            code = str(_first_value(row, ("code", "symbol")) or "").strip()
            if not code and index < len(supported):
                code = supported[index].code
            symbol = requested.get(code)
            if symbol is None:
                continue

            price = _number(_first_value(row, ("price", "close")))
            previous_close = _number(
                _first_value(row, ("last_close", "pre_close", "previous_close"))
            )
            pct = _number(_first_value(row, ("pct", "change_pct", "percent")))
            if pct is None and price is not None and previous_close not in (None, 0):
                pct = (price / previous_close - 1) * 100
            name = str(_first_value(row, ("name", "stock_name")) or code).strip()
            if name == code:
                warnings.append(f"mootdx missing name: {symbol.qualified}")
            quotes[symbol.qualified] = Quote(
                code=symbol.code,
                exchange=symbol.exchange.value,
                name=name,
                price=price if price is not None and price > 0 else None,
                previous_close=(
                    previous_close
                    if previous_close is not None and previous_close > 0
                    else None
                ),
                open=_number(row.get("open")),
                high=_number(row.get("high")),
                low=_number(row.get("low")),
                pct=pct,
                volume=_number(_first_value(row, ("volume", "vol"))),
                amount=_number(row.get("amount")),
                timestamp=datetime.now(timezone.utc),
            )

        if not quotes:
            raise SourceUnavailable("mootdx returned no usable quotes")
        missing = sorted(
            symbol.qualified for symbol in supported if symbol.qualified not in quotes
        )
        if missing:
            warnings.append(f"mootdx missing quotes: {', '.join(missing)}")
        return ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=quotes,
            warnings=tuple(warnings),
        )

    def fetch_transactions(
        self,
        symbol: AStockSymbol,
        trade_date: date,
    ) -> ProviderResult[list[TradePrint]]:
        if symbol.exchange not in {Exchange.SHANGHAI, Exchange.SHENZHEN}:
            raise SourceUnavailable("mootdx has no transactions for this symbol")
        try:
            raw = self._get_client().transaction(
                symbol=symbol.code,
                date=trade_date.strftime("%Y%m%d"),
            )
        except Exception as error:
            self._client = None
            raise SourceUnavailable(
                f"mootdx transaction request failed: {error}"
            ) from error

        directions = {0: "buy", 1: "sell", 2: "neutral"}
        trades: list[TradePrint] = []
        for row in _records(raw):
            price = _number(row.get("price"))
            volume = _number(_first_value(row, ("vol", "volume")))
            timestamp = self._trade_timestamp(trade_date, row.get("time"))
            if price is None or price <= 0 or volume is None or volume <= 0 or timestamp is None:
                continue
            direction_value = _number(row.get("buyorsell"))
            direction = directions.get(
                int(direction_value) if direction_value is not None else -1,
                "unknown",
            )
            trades.append(
                TradePrint(
                    symbol=symbol.qualified,
                    timestamp=timestamp,
                    price=price,
                    volume=volume,
                    direction=direction,
                )
            )
        as_of = max((trade.timestamp for trade in trades), default=datetime.now(timezone.utc))
        return ProviderResult(
            source=self.name,
            as_of=as_of,
            data=trades,
            warnings=("mootdx returned no transaction prints",) if not trades else (),
        )

    @staticmethod
    def _trade_timestamp(trade_date: date, value) -> datetime | None:
        if value in (None, ""):
            return None
        raw = str(value).split(".", 1)[0].replace(":", "").zfill(6)
        if len(raw) != 6 or not raw.isdigit():
            return None
        try:
            return datetime(
                trade_date.year,
                trade_date.month,
                trade_date.day,
                int(raw[:2]),
                int(raw[2:4]),
                int(raw[4:]),
                tzinfo=SHANGHAI_TZ,
            )
        except ValueError:
            return None
