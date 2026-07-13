from collections.abc import Sequence
from datetime import datetime, timezone

from novae_api.models.market import Quote
from novae_api.models.signals import SignalSnapshot
from novae_api.providers.astock.symbols import AStockSymbol, normalize_symbol
from novae_api.providers.base import (
    AllProvidersFailed,
    ProviderError,
    ProviderResult,
    QuoteProvider,
)


class AStockMarketRouter:
    def __init__(self, *, board_providers: Sequence, sentiment_provider) -> None:
        self._board_providers = tuple(board_providers)
        self._sentiment_provider = sentiment_provider

    def fetch_boards(self, kind, *, limit: int):
        warnings: list[str] = []
        for provider in self._board_providers:
            try:
                result = provider.fetch_boards(kind, limit=limit)
            except ProviderError as error:
                warnings.append(f"{provider.name}: {error}")
                continue
            except Exception as error:
                warnings.append(f"{provider.name}: unexpected failure: {error}")
                continue
            if not result.data:
                warnings.append(f"{provider.name}: returned no board rows")
                continue
            return ProviderResult(
                source=result.source,
                as_of=result.as_of,
                data=result.data,
                warnings=tuple([*warnings, *result.warnings]),
            )
        raise AllProvidersFailed("; ".join(warnings) or "no board provider returned data")

    def fetch_sentiment(self, trade_date):
        return self._sentiment_provider.fetch_sentiment(trade_date)


class AStockRouter:
    def __init__(
        self,
        *,
        primary_quote_providers: Sequence[QuoteProvider],
        eastmoney: QuoteProvider | None,
    ) -> None:
        self._primary_quote_providers = tuple(primary_quote_providers)
        self._eastmoney = eastmoney

    def fetch_quotes(
        self,
        raw_symbols: Sequence[str | AStockSymbol],
    ) -> ProviderResult[dict[str, Quote]]:
        symbols: dict[str, AStockSymbol] = {}
        for raw in raw_symbols:
            symbol = normalize_symbol(raw)
            symbols.setdefault(symbol.qualified, symbol)
        if not symbols:
            return ProviderResult(
                source="none",
                as_of=datetime.now(timezone.utc),
                data={},
            )

        unresolved = dict(symbols)
        quotes: dict[str, Quote] = {}
        warnings: list[str] = []
        used_sources: list[str] = []
        timestamps: list[datetime] = []

        for provider in self._primary_quote_providers:
            if not unresolved:
                break
            self._collect(
                provider,
                unresolved,
                quotes,
                warnings,
                used_sources,
                timestamps,
            )

        if unresolved and self._eastmoney is not None:
            self._collect(
                self._eastmoney,
                unresolved,
                quotes,
                warnings,
                used_sources,
                timestamps,
            )

        if not quotes:
            detail = "; ".join(warnings) or "no provider returned data"
            raise AllProvidersFailed(detail)
        if unresolved:
            warnings.append(f"unresolved quotes: {', '.join(sorted(unresolved))}")
        return ProviderResult(
            source="+".join(used_sources),
            as_of=max(timestamps) if timestamps else datetime.now(timezone.utc),
            data=quotes,
            warnings=tuple(warnings),
        )

    @staticmethod
    def _collect(
        provider: QuoteProvider,
        unresolved: dict[str, AStockSymbol],
        quotes: dict[str, Quote],
        warnings: list[str],
        used_sources: list[str],
        timestamps: list[datetime],
    ) -> None:
        try:
            result = provider.fetch_quotes(list(unresolved.values()))
        except ProviderError as error:
            warnings.append(f"{provider.name}: {error}")
            return
        except Exception as error:
            warnings.append(f"{provider.name}: unexpected failure: {error}")
            return

        accepted = False
        for key, quote in result.data.items():
            if key not in unresolved:
                continue
            quotes[key] = quote
            unresolved.pop(key)
            accepted = True
        warnings.extend(result.warnings)
        if accepted:
            if result.source not in used_sources:
                used_sources.append(result.source)
            timestamps.append(result.as_of)


class AStockSignalRouter:
    def __init__(self, *, providers: Sequence) -> None:
        if not providers:
            raise ValueError("at least one signal provider is required")
        self._providers = tuple(providers)

    def fetch(
        self,
        symbols: list[AStockSymbol],
    ) -> ProviderResult[dict[str, SignalSnapshot]]:
        unique = {
            symbol.qualified: symbol
            for symbol in dict.fromkeys(symbols)
        }
        if not unique:
            return ProviderResult(
                source="none",
                as_of=datetime.now(timezone.utc),
                data={},
            )

        unresolved = dict(unique)
        snapshots: dict[str, SignalSnapshot] = {}
        warnings: list[str] = []
        used_sources: list[str] = []
        timestamps: list[datetime] = []
        for provider in self._providers:
            if not unresolved:
                break
            try:
                result = provider.fetch(list(unresolved.values()))
            except ProviderError as error:
                warnings.append(f"{provider.name}: {error}")
                continue
            except Exception as error:
                warnings.append(f"{provider.name}: unexpected failure: {error}")
                continue

            accepted = False
            for key, snapshot in result.data.items():
                if key not in unresolved:
                    continue
                snapshots[key] = snapshot
                unresolved.pop(key)
                accepted = True
            warnings.extend(result.warnings)
            if accepted:
                used_sources.append(result.source)
                timestamps.append(result.as_of)

        if not snapshots:
            detail = "; ".join(warnings) or "no signal provider returned data"
            raise AllProvidersFailed(detail)
        if unresolved:
            warnings.append(
                f"unresolved signals: {', '.join(sorted(unresolved)[:10])}"
            )
        return ProviderResult(
            source="+".join(dict.fromkeys(used_sources)),
            as_of=max(timestamps) if timestamps else datetime.now(timezone.utc),
            data=snapshots,
            warnings=tuple(dict.fromkeys(warnings)),
        )
