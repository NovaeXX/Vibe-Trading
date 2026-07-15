from datetime import datetime, timedelta, timezone

from novae_api.models.global_observation import DataAvailability
from novae_api.providers.global_market.base import timed_availability


def test_future_timestamp_is_not_classified_as_live() -> None:
    now = datetime(2026, 7, 15, 2, 30, tzinfo=timezone.utc)

    availability = timed_availability(
        now + timedelta(minutes=10),
        now,
        live_minutes=5,
        delayed_minutes=20,
    )

    assert availability is DataAvailability.UNAVAILABLE
