import logging
from datetime import datetime, timezone

import httpx
import pytest
from pydantic import SecretStr

from novae_api.models.global_observation import DataAvailability
from novae_api.providers.global_market.macro import (
    MACRO_FACTORS,
    CompositeMacroProvider,
    FredMacroProvider,
    SinaMacroProvider,
)


NOW = datetime(2026, 7, 15, 2, 30, tzinfo=timezone.utc)


def test_macro_catalog_excludes_natural_gas() -> None:
    assert "natural-gas" not in MACRO_FACTORS


def test_sina_normalizes_dollar_gold_and_silver() -> None:
    body = (
        'var hq_str_DINIW="02:12:44,100.40,100.41,100.92,0,100.94,101.02,100.39,100.40,美元指数,2026-07-15";\n'
        'var hq_str_hf_XAU="4066.54,,4066.54,4066.89,4073.96,4017.33,02:13:00,4052.64,4052.44,0,0,0,2026-07-15,伦敦金";\n'
        'var hq_str_hf_XAG="57.96,,57.96,58.02,59.04,56.59,02:13:00,58.67,58.68,0,0,0,2026-07-15,伦敦银";'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert "%2C" not in str(request.url)
        assert request.url.path == "/list=DINIW,hf_XAU,hf_XAG"
        return httpx.Response(200, content=body.encode("gb18030"))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = SinaMacroProvider(client=client, now=lambda: NOW).snapshot(
            ("dollar-index", "gold", "silver"),
        )

    assert result["dollar-index"].name == "美元指数"
    assert result["dollar-index"].value == 100.40
    assert result["dollar-index"].change_pct == pytest.approx((100.40 / 100.92 - 1) * 100)
    assert result["gold"].value == 4066.54
    assert result["gold"].change_pct == pytest.approx((4066.54 / 4052.64 - 1) * 100)
    assert result["silver"].value == 57.96
    assert result["silver"].change_pct == pytest.approx((57.96 / 58.67 - 1) * 100)
    assert result["gold"].stamp.as_of is not None
    assert result["gold"].stamp.as_of.isoformat() == "2026-07-15T02:13:00+08:00"


def test_composite_macro_routes_each_factor_to_its_source() -> None:
    class StubProvider:
        def __init__(self) -> None:
            self.calls: list[tuple[str, ...]] = []

        def snapshot(self, factor_ids: tuple[str, ...]) -> dict[str, object]:
            self.calls.append(factor_ids)
            return {factor_id: factor_id for factor_id in factor_ids}

    fred = StubProvider()
    sina = StubProvider()
    provider = CompositeMacroProvider(fred=fred, sina=sina)

    result = provider.snapshot(("vix", "gold", "brent", "dollar-index", "silver"))

    assert fred.calls == [("vix", "brent")]
    assert sina.calls == [("gold", "dollar-index", "silver")]
    assert set(result) == {"vix", "gold", "brent", "dollar-index", "silver"}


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
