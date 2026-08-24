from datetime import datetime, timedelta, timezone
import hashlib
import hmac

import pytest

from novae_api.security.collector_signatures import (
    CollectorAuthenticationError,
    CollectorReplayError,
    verify_collector_request,
)
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.database import Database


NOW = datetime(2026, 8, 25, 1, 30, tzinfo=timezone.utc)
NONCE = "0123456789abcdef0123456789abcdef"


def store_at(tmp_path) -> CollectorBatchStore:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return CollectorBatchStore(database)


def signed_headers(
    body: bytes,
    *,
    timestamp: datetime = NOW,
    nonce: str = NONCE,
    secret: str = "secret",
) -> dict[str, str]:
    epoch = str(int(timestamp.timestamp()))
    canonical = f"{epoch}\n{nonce}\n{hashlib.sha256(body).hexdigest()}"
    signature = hmac.new(
        secret.encode(), canonical.encode(), hashlib.sha256
    ).hexdigest()
    return {
        "X-NOVAE-Collector-Id": "novae-windows-1",
        "X-NOVAE-Timestamp": epoch,
        "X-NOVAE-Nonce": nonce,
        "X-NOVAE-Signature": signature,
    }


def test_signature_rejects_replayed_nonce(tmp_path) -> None:
    store = store_at(tmp_path)
    body = b'{"batchId":"batch-1"}'
    headers = signed_headers(body)

    collector_id = verify_collector_request(
        headers, body, secret="secret", nonce_store=store, now=NOW
    )
    with pytest.raises(CollectorReplayError):
        verify_collector_request(
            headers, body, secret="secret", nonce_store=store, now=NOW
        )

    assert collector_id == "novae-windows-1"


def test_invalid_signature_does_not_consume_nonce(tmp_path) -> None:
    store = store_at(tmp_path)
    body = b'{"batchId":"batch-1"}'
    invalid = {**signed_headers(body), "X-NOVAE-Signature": "0" * 64}

    with pytest.raises(CollectorAuthenticationError):
        verify_collector_request(
            invalid, body, secret="secret", nonce_store=store, now=NOW
        )

    verify_collector_request(
        signed_headers(body), body, secret="secret", nonce_store=store, now=NOW
    )


@pytest.mark.parametrize(
    "headers",
    [
        {"X-NOVAE-Collector-Id": "novae-windows-1"},
        signed_headers(b"body", nonce="NOT-LOWERCASE-HEX-00000000000000"),
    ],
)
def test_signature_rejects_missing_or_malformed_headers(tmp_path, headers) -> None:
    with pytest.raises(CollectorAuthenticationError):
        verify_collector_request(
            headers,
            b"body",
            secret="secret",
            nonce_store=store_at(tmp_path),
            now=NOW,
        )


def test_signature_rejects_timestamp_outside_clock_window(tmp_path) -> None:
    body = b"body"
    expired = signed_headers(body, timestamp=NOW - timedelta(seconds=301))

    with pytest.raises(CollectorAuthenticationError, match="timestamp"):
        verify_collector_request(
            expired,
            body,
            secret="secret",
            nonce_store=store_at(tmp_path),
            now=NOW,
            clock_skew_seconds=300,
        )


def test_signature_rejects_timestamp_that_cannot_be_represented(tmp_path) -> None:
    body = b"body"
    malformed = signed_headers(body)
    malformed["X-NOVAE-Timestamp"] = "9" * 100

    with pytest.raises(CollectorAuthenticationError, match="timestamp"):
        verify_collector_request(
            malformed,
            body,
            secret="secret",
            nonce_store=store_at(tmp_path),
            now=NOW,
        )
