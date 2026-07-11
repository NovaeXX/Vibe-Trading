from dataclasses import dataclass
from enum import Enum
from typing import Any


class Capability(str, Enum):
    QUOTES = "quotes"
    KLINES = "klines"
    MARKET_SECTORS = "market_sectors"
    FUND_FLOW = "fund_flow"
    ANNOUNCEMENTS = "announcements"
    HOT_REASONS = "hot_reasons"


@dataclass(frozen=True, slots=True)
class ProviderRegistration:
    name: str
    priority: int
    provider: Any


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[Capability, list[ProviderRegistration]] = {}

    def register(
        self,
        capability: Capability,
        provider: Any,
        *,
        priority: int,
    ) -> None:
        name = getattr(provider, "name", provider.__class__.__name__)
        registrations = self._providers.setdefault(capability, [])
        if any(item.name == name for item in registrations):
            raise ValueError(f"provider {name!r} is already registered for {capability.value}")
        registrations.append(
            ProviderRegistration(name=name, priority=priority, provider=provider)
        )
        registrations.sort(key=lambda item: item.priority)

    def providers_for(self, capability: Capability) -> tuple[Any, ...]:
        return tuple(item.provider for item in self._providers.get(capability, ()))
