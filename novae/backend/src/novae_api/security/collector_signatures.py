from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re

from novae_api.storage.collector_batches import CollectorBatchStore


_NONCE_PATTERN = re.compile(r"^[a-f0-9]{32}$")
_SIGNATURE_PATTERN = re.compile(r"^[a-f0-9]{64}$")


class CollectorAuthenticationError(ValueError):
    pass


class CollectorReplayError(ValueError):
    pass


def _headers_lower(headers: Mapping[str, str]) -> dict[str, str]:
    return {key.lower(): value for key, value in headers.items()}


def verify_collector_request(
    headers: Mapping[str, str],
    body: bytes,
    *,
    secret: str,
    nonce_store: CollectorBatchStore,
    now: datetime,
    clock_skew_seconds: int = 300,
) -> str:
    normalized = _headers_lower(headers)
    collector_id = normalized.get("x-novae-collector-id", "")
    timestamp_text = normalized.get("x-novae-timestamp", "")
    nonce = normalized.get("x-novae-nonce", "")
    signature = normalized.get("x-novae-signature", "")

    if not collector_id or not timestamp_text.isdecimal():
        raise CollectorAuthenticationError("invalid collector headers")
    if not _NONCE_PATTERN.fullmatch(nonce):
        raise CollectorAuthenticationError("invalid collector nonce")
    if not _SIGNATURE_PATTERN.fullmatch(signature):
        raise CollectorAuthenticationError("invalid collector signature")

    try:
        timestamp = datetime.fromtimestamp(int(timestamp_text), tz=timezone.utc)
    except (OverflowError, OSError, ValueError) as error:
        raise CollectorAuthenticationError("invalid collector timestamp") from error
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if abs((now.astimezone(timezone.utc) - timestamp).total_seconds()) > clock_skew_seconds:
        raise CollectorAuthenticationError("collector timestamp outside allowed window")

    body_hash = hashlib.sha256(body).hexdigest()
    canonical = f"{timestamp_text}\n{nonce}\n{body_hash}"
    expected = hmac.new(
        secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise CollectorAuthenticationError("invalid collector signature")

    expires_at = timestamp + timedelta(seconds=clock_skew_seconds)
    if not nonce_store.claim_nonce(
        collector_id, nonce, expires_at=expires_at, now=now
    ):
        raise CollectorReplayError("collector nonce was already used")
    return collector_id
