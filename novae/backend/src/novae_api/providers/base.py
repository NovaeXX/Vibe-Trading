from dataclasses import dataclass
from datetime import datetime
from typing import Generic, Protocol, TypeVar

from novae_api.models.market import Quote

DataT = TypeVar("DataT")


class ProviderError(RuntimeError):
    """Base class for an expected upstream provider failure."""


class SourceUnavailable(ProviderError):
    pass


class SourceTimeout(ProviderError):
    pass


class SourceRateLimited(ProviderError):
    pass


class ProviderCircuitOpen(ProviderError):
    pass


class MalformedProviderResponse(ProviderError):
    pass


class AllProvidersFailed(ProviderError):
    pass


@dataclass(frozen=True, slots=True)
class ProviderResult(Generic[DataT]):
    source: str
    as_of: datetime
    data: DataT
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("provider source cannot be empty")
        if self.as_of.tzinfo is None or self.as_of.utcoffset() is None:
            raise ValueError("provider as_of must include timezone")


class QuoteProvider(Protocol):
    name: str

    def fetch_quotes(self, symbols) -> ProviderResult[dict[str, Quote]]: ...
