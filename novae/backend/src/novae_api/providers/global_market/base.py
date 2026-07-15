from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from novae_api.models.global_observation import DataAvailability, ObservationValue
from novae_api.models.instruments import InstrumentId


def instrument_key(instrument: InstrumentId) -> str:
    return f"{instrument.market.value}:{instrument.symbol.strip().upper()}"


def delay_minutes(as_of: datetime, now: datetime) -> int:
    return max(0, int((now - as_of).total_seconds() // 60))


def timed_availability(
    as_of: datetime,
    now: datetime,
    *,
    live_minutes: int,
    delayed_minutes: int,
) -> DataAvailability:
    if (as_of - now).total_seconds() > 5 * 60:
        return DataAvailability.UNAVAILABLE
    age = delay_minutes(as_of, now)
    if age <= live_minutes:
        return DataAvailability.LIVE
    if age <= delayed_minutes:
        return DataAvailability.DELAYED
    return DataAvailability.STALE


class GlobalQuoteProvider(Protocol):
    name: str

    def quotes(self, instruments: Sequence[InstrumentId]) -> dict[str, ObservationValue]: ...


class MacroProvider(Protocol):
    name: str

    def snapshot(self, factor_ids: Sequence[str]) -> dict[str, ObservationValue]: ...
