import httpx
import pytest

from novae_api.providers.astock.eastmoney import (
    CircuitBreaker,
    EastmoneyClient,
    EastmoneyThrottle,
)
from novae_api.providers.base import ProviderCircuitOpen, SourceTimeout


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_eastmoney_clients_share_serial_minimum_interval() -> None:
    clock = FakeClock()
    throttle = EastmoneyThrottle(
        min_interval=1.0,
        jitter=lambda: 0.0,
        clock=clock.monotonic,
        sleep=clock.sleep,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        first = EastmoneyClient(client=http_client, throttle=throttle, max_retries=0)
        second = EastmoneyClient(client=http_client, throttle=throttle, max_retries=0)
        first.get_json("https://push2.eastmoney.com/first")
        second.get_json("https://push2.eastmoney.com/second")

    assert clock.sleeps == [1.0]


def test_repeated_timeout_opens_circuit_without_more_http_calls() -> None:
    clock = FakeClock()
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timed out", request=request)

    breaker = CircuitBreaker(
        failure_threshold=2,
        reset_after=30.0,
        clock=clock.monotonic,
    )
    throttle = EastmoneyThrottle(
        min_interval=0,
        jitter=lambda: 0,
        clock=clock.monotonic,
        sleep=clock.sleep,
    )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        client = EastmoneyClient(
            client=http_client,
            throttle=throttle,
            circuit_breaker=breaker,
            max_retries=0,
        )
        with pytest.raises(SourceTimeout):
            client.get_json("https://push2.eastmoney.com/one")
        with pytest.raises(SourceTimeout):
            client.get_json("https://push2.eastmoney.com/two")
        with pytest.raises(ProviderCircuitOpen):
            client.get_json("https://push2.eastmoney.com/three")

    assert calls == 2
