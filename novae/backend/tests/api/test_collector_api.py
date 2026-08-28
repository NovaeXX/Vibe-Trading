from datetime import datetime, timezone
import hashlib
import hmac
import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from novae_api.api.routes.collector import router
from novae_api.models.collector import (
    CollectorLevel2Plan,
    CollectorPlan,
    CollectorSubscriptionPlan,
)
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.database import Database


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)
BATCH_ID = "12345678-1234-4234-8234-1234567890ab"
NONCE = "0123456789abcdef0123456789abcdef"


def payload() -> dict:
    return {
        "schemaVersion": 1,
        "batchId": BATCH_ID,
        "collectorId": "novae-windows-1",
        "dataset": "quote",
        "capturedAt": NOW.isoformat(),
        "pluginVersion": "0.2.5",
        "provenance": {
            "source": "tonghuasun_plugin",
            "sourceTimestamp": NOW.isoformat(),
            "receivedAt": NOW.isoformat(),
            "freshness": "fresh",
            "traceId": "trace-api",
        },
        "items": [{"fullCode": "SH.600000", "price": 10.5}],
    }


def headers(body: bytes, *, nonce: str = NONCE) -> dict[str, str]:
    timestamp = str(int(NOW.timestamp()))
    canonical = f"{timestamp}\n{nonce}\n{hashlib.sha256(body).hexdigest()}"
    signature = hmac.new(b"secret", canonical.encode(), hashlib.sha256).hexdigest()
    return {
        "X-NOVAE-Collector-Id": "novae-windows-1",
        "X-NOVAE-Timestamp": timestamp,
        "X-NOVAE-Nonce": nonce,
        "X-NOVAE-Signature": signature,
    }


def build_client(tmp_path, *, enabled: bool = True) -> TestClient:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    application = FastAPI()
    application.include_router(router, prefix="/api/novae/v1")
    application.state.collector_batch_store = CollectorBatchStore(database)
    application.state.collector_settings = SimpleNamespace(
        collector_enabled=enabled,
        collector_id="novae-windows-1",
        collector_hmac_secret=SecretStr("secret"),
        collector_hmac_secret_file=None,
        collector_clock_skew_seconds=300,
    )
    application.state.utc_now = lambda: NOW
    return TestClient(application)


def test_signed_batch_is_accepted_and_stored(tmp_path) -> None:
    client = build_client(tmp_path)
    body = json.dumps(payload(), separators=(",", ":")).encode()

    response = client.post(
        "/api/novae/v1/collector/batches", content=body, headers=headers(body)
    )

    assert response.status_code == 202
    assert response.json() == {"accepted": True, "batchId": BATCH_ID}


def test_signed_plan_exposes_priority_and_real_level2_without_wencai(tmp_path) -> None:
    client = build_client(tmp_path)
    subscriptions = CollectorSubscriptionPlan(
        maxCodes=100,
        codes=["600000.SH"],
        groups=[],
        droppedCodes=[],
    )

    class FakePlanService:
        def build(self) -> CollectorPlan:
            return CollectorPlan(
                strategyVersion="a-stock-enhanced-v2.0.0",
                generatedAt=NOW,
                catalogDue=False,
                closeSnapshotCodes=["600000.SH"],
                candleCodes=["600000.SH"],
                candleMode="incremental2",
                minuteCandleCodes=["600000.SH"],
                auctionCodes=["600000.SH"],
                realtime=subscriptions,
                level2=CollectorLevel2Plan(
                    **subscriptions.model_dump(by_alias=True)
                ),
            )

    client.app.state.collector_plan_service = FakePlanService()
    response = client.get(
        "/api/novae/v1/collector/plan",
        headers=headers(b"", nonce="abcdef0123456789abcdef0123456789"),
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["strategyVersion"] == "a-stock-enhanced-v2.0.0"
    assert payload["minuteCandleCodes"] == ["600000.SH"]
    assert payload["level2"] == {
        "maxCodes": 100,
        "codes": ["600000.SH"],
        "groups": [],
        "droppedCodes": [],
        "capabilities": ["orders", "cancels", "trades"],
        "fallbackAllowed": False,
    }
    assert "wencaiQueries" not in payload


def test_receiver_is_disabled_by_default(tmp_path) -> None:
    client = build_client(tmp_path, enabled=False)
    body = json.dumps(payload()).encode()

    response = client.post(
        "/api/novae/v1/collector/batches", content=body, headers=headers(body)
    )

    assert response.status_code == 503


def test_invalid_signature_and_replay_have_distinct_statuses(tmp_path) -> None:
    client = build_client(tmp_path)
    body = json.dumps(payload()).encode()
    signed = headers(body)
    invalid = {**signed, "X-NOVAE-Signature": "0" * 64}

    unauthorized = client.post(
        "/api/novae/v1/collector/batches", content=body, headers=invalid
    )
    accepted = client.post(
        "/api/novae/v1/collector/batches", content=body, headers=signed
    )
    replayed = client.post(
        "/api/novae/v1/collector/batches", content=body, headers=signed
    )

    assert unauthorized.status_code == 401
    assert unauthorized.json()["detail"] == {
        "code": "collector_authentication_failed",
        "collectorId": "novae-windows-1",
        "batchId": "",
    }
    assert accepted.status_code == 202
    assert replayed.status_code == 409
    assert replayed.json()["detail"]["batchId"] == BATCH_ID


def test_collector_identity_must_match_header_and_payload(tmp_path) -> None:
    client = build_client(tmp_path)
    mismatched = {**payload(), "collectorId": "unexpected-collector"}
    body = json.dumps(mismatched).encode()

    response = client.post(
        "/api/novae/v1/collector/batches", content=body, headers=headers(body)
    )

    assert response.status_code == 401


def test_security_master_batch_is_dispatched_to_publication_service(tmp_path) -> None:
    client = build_client(tmp_path)

    class FakeSecurityMasterService:
        def __init__(self) -> None:
            self.accepted = []

        def accept(self, batch) -> None:
            self.accepted.append(batch)

    service = FakeSecurityMasterService()
    client.app.state.security_master_service = service
    catalog = {
        **payload(),
        "dataset": "security_master",
        "groupId": "87654321-4321-4321-8321-ba0987654321",
        "partition": "USHA",
        "contentSha256": "0" * 64,
        "partitionReport": {"USHA": {"complete": True}},
    }
    body = json.dumps(catalog).encode()

    response = client.post(
        "/api/novae/v1/collector/batches", content=body, headers=headers(body)
    )

    assert response.status_code == 202
    assert [batch.batch_id for batch in service.accepted] == [BATCH_ID]
