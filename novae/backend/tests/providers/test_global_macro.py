import logging
from datetime import datetime, timezone

import httpx
import pytest
from pydantic import SecretStr

from novae_api.models.global_observation import DataAvailability
from novae_api.providers.global_market.macro import MACRO_FACTORS, FredMacroProvider


NOW = datetime(2026, 7, 15, 2, 30, tzinfo=timezone.utc)


def test_macro_catalog_excludes_natural_gas() -> None:
    assert "natural-gas" not in MACRO_FACTORS


def test_fred_normalizes_latest_values_and_change_percent() -> None:
    payloads = {
        "VIXCLS": {
            "observations": [
                {"date": "2026-07-13", "value": "16.50"},
                {"date": "2026-07-14", "value": "15.90"},
            ],
        },
        "DCOILBRENTEU": {
            "observations": [
                {"date": "2026-07-13", "value": "85.00"},
                {"date": "2026-07-14", "value": "86.70"},
            ],
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["api_key"] == "fred-secret"
        return httpx.Response(200, json=payloads[request.url.params["series_id"]])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = FredMacroProvider(
            api_key=SecretStr("fred-secret"),
            client=client,
            now=lambda: NOW,
        )
        result = provider.snapshot(["vix", "brent"])

    assert result["vix"].value == 15.9
    assert result["vix"].change_pct == pytest.approx((15.9 / 16.5 - 1) * 100)
    assert result["brent"].value == 86.7
    assert result["brent"].change_pct == pytest.approx((86.7 / 85.0 - 1) * 100)
    assert result["vix"].stamp.availability is DataAvailability.DELAYED
    assert result["vix"].stamp.as_of == datetime(2026, 7, 14, tzinfo=timezone.utc)


def test_fred_without_key_uses_public_csv_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/graph/fredgraph.csv"
        assert request.url.params["id"] == "VIXCLS"
        assert "api_key" not in request.url.params
        return httpx.Response(
            200,
            text=(
                "observation_date,VIXCLS\n"
                "2026-07-13,16.50\n"
                "2026-07-14,15.90\n"
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = FredMacroProvider(client=client, now=lambda: NOW).snapshot(["vix"])

    assert result["vix"].value == 15.9
    assert result["vix"].change_pct == pytest.approx((15.9 / 16.5 - 1) * 100)
    assert result["vix"].stamp.availability is DataAvailability.DELAYED
    assert "免密" in (result["vix"].stamp.message or "")


def test_fred_timeout_and_malformed_rows_do_not_create_fake_values() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["series_id"] == "VIXCLS":
            raise httpx.ReadTimeout("timeout", request=request)
        return httpx.Response(
            200,
            json={"observations": [{"date": "2026-07-14", "value": "NaN"}]},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = FredMacroProvider(
            api_key=SecretStr("fred-secret"),
            client=client,
            now=lambda: NOW,
        ).snapshot(["vix", "brent"])

    assert result["vix"].stamp.availability is DataAvailability.UNAVAILABLE
    assert result["brent"].stamp.availability is DataAvailability.UNAVAILABLE
    assert result["vix"].value is None
    assert result["brent"].value is None


def test_fred_rejects_boolean_values_and_nonfinite_changes() -> None:
    payloads = {
        "VIXCLS": {"observations": [{"date": "2026-07-14", "value": True}]},
        "DCOILBRENTEU": {
            "observations": [
                {"date": "2026-07-13", "value": "1e-308"},
                {"date": "2026-07-14", "value": "1e308"},
            ],
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payloads[request.url.params["series_id"]])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = FredMacroProvider(
            api_key=SecretStr("fred-secret"),
            client=client,
            now=lambda: NOW,
        ).snapshot(["vix", "brent"])

    assert result["vix"].stamp.availability is DataAvailability.UNAVAILABLE
    assert result["brent"].stamp.availability is DataAvailability.UNAVAILABLE


def test_fred_does_not_follow_redirects_or_write_api_key_to_http_logs(caplog) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(307, headers={"location": "https://redirect.invalid/data"})
        return httpx.Response(200, json={"observations": []})

    caplog.set_level(logging.INFO, logger="httpx")
    with httpx.Client(
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    ) as client:
        result = FredMacroProvider(
            api_key=SecretStr("fred-secret"),
            client=client,
            now=lambda: NOW,
        ).snapshot(["vix"])

    assert result["vix"].stamp.availability is DataAvailability.UNAVAILABLE
    assert len(seen) == 1
    assert "fred-secret" not in caplog.text
