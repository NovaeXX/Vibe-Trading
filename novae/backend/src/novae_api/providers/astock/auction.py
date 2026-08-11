from collections.abc import Sequence
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from novae_api.models.auction import FinalAuctionSnapshot
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import ProviderError, ProviderResult, QuoteProvider

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
# Batch quote sources can stamp the last pre-freeze snapshot a few seconds early.
# Keep the source timestamp and accept only a narrow, explicit grace window.
FINAL_WINDOW_START = time(9, 24, 30)
FINAL_WINDOW_END = time(9, 29, 59, 999999)


class AuctionQuoteProvider:
    name = "auction-quotes"

    def __init__(self, *, quote_providers: Sequence[QuoteProvider]) -> None:
        if not quote_providers:
            raise ValueError("at least one auction quote provider is required")
        self._quote_providers = tuple(quote_providers)

    def fetch_final(
        self,
        symbols: list[AStockSymbol],
        trade_date: date,
    ) -> ProviderResult[dict[str, FinalAuctionSnapshot]]:
        unresolved = {symbol.qualified: symbol for symbol in symbols}
        snapshots: dict[str, FinalAuctionSnapshot] = {}
        snapshot_quality: dict[str, int] = {}
        warnings: list[str] = []
        source_names: list[str] = []
        as_of_values: list[datetime] = []

        for provider in self._quote_providers:
            if not unresolved:
                break
            try:
                result = provider.fetch_quotes(list(unresolved.values()))
            except ProviderError as error:
                warnings.append(f"{provider.name} final auction unavailable: {error}")
                continue
            source_names.append(result.source)
            as_of_values.append(result.as_of)
            warnings.extend(result.warnings)
            for qualified, quote in result.data.items():
                if qualified not in unresolved:
                    continue
                timestamp = quote.timestamp
                if timestamp is None or not self._in_final_window(timestamp, trade_date):
                    warnings.append(
                        f"{qualified} outside final auction window: "
                        f"{timestamp.isoformat() if timestamp else 'missing timestamp'}"
                    )
                    continue
                required = {
                    "price": quote.price,
                    "previous_close": quote.previous_close,
                    "limit_up": quote.limit_up,
                }
                missing = [key for key, value in required.items() if value is None]
                if missing:
                    warnings.append(
                        f"{qualified} missing final auction fields: {', '.join(missing)}"
                    )
                    continue
                volume = quote.volume if quote.volume is not None and quote.volume > 0 else None
                amount = quote.amount if quote.amount is not None and quote.amount > 0 else None
                quality = int(volume is not None) + int(amount is not None)
                candidate = FinalAuctionSnapshot(
                    trade_date=trade_date,
                    source_timestamp=timestamp,
                    price=quote.price,
                    previous_close=quote.previous_close,
                    limit_up=quote.limit_up,
                    volume=volume,
                    amount=amount,
                    source=result.source,
                )
                if quality > snapshot_quality.get(qualified, -1):
                    snapshots[qualified] = candidate
                    snapshot_quality[qualified] = quality
                if quality == 2:
                    unresolved.pop(qualified, None)
                else:
                    missing_flow = [
                        field
                        for field, value in (("volume", volume), ("amount", amount))
                        if value is None
                    ]
                    warnings.append(
                        f"{qualified} missing auction flow: {', '.join(missing_flow)}"
                    )

        missing_symbols = sorted(key for key in unresolved if key not in snapshots)
        if missing_symbols:
            warnings.append(
                "unresolved final auction quotes: " + ", ".join(missing_symbols)
            )
        return ProviderResult(
            source="+".join(dict.fromkeys(source_names)) or self.name,
            as_of=max(as_of_values) if as_of_values else datetime.now(timezone.utc),
            data=snapshots,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    @staticmethod
    def _in_final_window(timestamp: datetime, trade_date: date) -> bool:
        local = timestamp.astimezone(SHANGHAI_TZ)
        return (
            local.date() == trade_date
            and FINAL_WINDOW_START <= local.time() <= FINAL_WINDOW_END
        )
