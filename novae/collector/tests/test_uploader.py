from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from novae_collector.config import CollectorSettings
from novae_collector.models import CollectorBatch, SourceProvenance
from novae_collector.spool import Spool
from novae_collector.uploader import BatchUploader, CollectorConfigurationError


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)
BATCH_ID = "12345678-1234-4234-8234-1234567890ab"


def write_plugin_config(home) -> None:
    (home / "runtime").mkdir(parents=True)
    (home / "config.json").write_text(
        json.dumps({"localAccessToken": "plugin-token"}), encoding="utf-8"
    )
    (home / "runtime" / "endpoint.json").write_text(
        json.dumps(
            {"baseUrl": "http://127.0.0.1:17180", "pluginVersion": "0.2.5"}
        ),
        encoding="utf-8",
    )


def settings(tmp_path) -> CollectorSettings:
    write_plugin_config(tmp_path)
    return CollectorSettings(
        plugin_home=tmp_path,
        cloud_base_url="https://novae.example.com",
        cloud_secret="cloud-secret",
        spool_path=tmp_path / "spool.db",
    )


def batch() -> CollectorBatch:
    return CollectorBatch(
        batchId=BATCH_ID,
        collectorId="novae-windows-1",
        dataset="quote",
        capturedAt=NOW,
        pluginVersion="0.2.5",
        provenance=SourceProvenance(
            source="tonghuasun_plugin",
            sourceTimestamp=NOW,
            receivedAt=NOW,
            freshness="fresh",
            traceId="trace-1",
        ),
        items=[{"fullCode": "SH.600000", "price": 10.5}],
    )


def test_retry_keeps_batch_id_but_rotates_nonce(tmp_path) -> None:
    requests = []
    statuses = iter([503, 202])

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(next(statuses))

    current = [NOW]
    spool = Spool(tmp_path / "spool.db")
    uploader = BatchUploader(
        settings(tmp_path),
        client=httpx.Client(
            base_url="https://novae.example.com",
            transport=httpx.MockTransport(handler),
        ),
        spool=spool,
        clock=lambda: current[0],
    )

    assert uploader.send(batch()) is False
    current[0] += timedelta(seconds=1)
    assert uploader.flush() == 1

    first, second = requests
    assert json.loads(first.content)["batchId"] == json.loads(second.content)["batchId"]
    assert first.content == second.content
    assert first.headers["X-NOVAE-Nonce"] != second.headers["X-NOVAE-Nonce"]
    assert spool.get(BATCH_ID) is None


def test_signature_covers_exact_uploaded_bytes(tmp_path) -> None:
    request_seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        request_seen.append(request)
        return httpx.Response(202)

    uploader = BatchUploader(
        settings(tmp_path),
        client=httpx.Client(
            base_url="https://novae.example.com",
            transport=httpx.MockTransport(handler),
        ),
        spool=Spool(tmp_path / "spool.db"),
        clock=lambda: NOW,
        nonce_factory=lambda: "0123456789abcdef0123456789abcdef",
    )

    assert uploader.send(batch()) is True

    request = request_seen[0]
    assert request.headers["X-NOVAE-Collector-Id"] == "novae-windows-1"
    assert len(request.headers["X-NOVAE-Signature"]) == 64
    assert b"plugin-token" not in request.content
    assert b"cloud-secret" not in request.content


def test_fetch_plan_uses_signed_empty_body_and_never_leaks_secrets(tmp_path) -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"realtime": {"codes": []}})

    uploader = BatchUploader(
        settings(tmp_path),
        client=httpx.Client(
            base_url="https://novae.example.com",
            transport=httpx.MockTransport(handler),
        ),
        spool=Spool(tmp_path / "spool.db"),
        clock=lambda: NOW,
        nonce_factory=lambda: "0123456789abcdef0123456789abcdef",
    )

    assert uploader.fetch_plan() == {"realtime": {"codes": []}}
    request = requests[0]
    assert request.method == "GET"
    assert request.url.path == "/api/novae/v1/collector/plan"
    assert request.content == b""
    assert len(request.headers["X-NOVAE-Signature"]) == 64
    assert "cloud-secret" not in str(request.headers)


def test_unauthorized_upload_is_terminal_configuration_error(tmp_path) -> None:
    uploader = BatchUploader(
        settings(tmp_path),
        client=httpx.Client(
            base_url="https://novae.example.com",
            transport=httpx.MockTransport(lambda request: httpx.Response(401)),
        ),
        spool=Spool(tmp_path / "spool.db"),
        clock=lambda: NOW,
    )

    with pytest.raises(CollectorConfigurationError):
        uploader.send(batch())


def test_uploader_rejects_batch_from_another_collector_before_network(tmp_path) -> None:
    requests = []
    uploader = BatchUploader(
        settings(tmp_path),
        client=httpx.Client(
            base_url="https://novae.example.com",
            transport=httpx.MockTransport(
                lambda request: requests.append(request) or httpx.Response(202)
            ),
        ),
        spool=Spool(tmp_path / "spool.db"),
        clock=lambda: NOW,
    )
    mismatched = batch().model_copy(update={"collector_id": "other-collector"})

    with pytest.raises(CollectorConfigurationError, match="identity"):
        uploader.send(mismatched)

    assert requests == []


def test_failed_older_batch_blocks_newer_batch_to_preserve_order(tmp_path) -> None:
    requests = []
    current = [NOW]
    uploader = BatchUploader(
        settings(tmp_path),
        client=httpx.Client(
            base_url="https://novae.example.com",
            transport=httpx.MockTransport(
                lambda request: requests.append(json.loads(request.content))
                or httpx.Response(503)
            ),
        ),
        spool=Spool(tmp_path / "spool.db"), clock=lambda: current[0],
    )
    first = batch()
    second = batch().model_copy(update={
        "batch_id": "22345678-1234-4234-8234-1234567890ab",
        "captured_at": NOW + timedelta(milliseconds=1),
    })
    assert uploader.send(first) is False
    assert uploader.send(second) is False
    assert [item["batchId"] for item in requests] == [first.batch_id]
