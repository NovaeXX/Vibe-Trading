from collections.abc import Callable
from datetime import datetime, timezone
import hashlib
import hmac
import secrets

import httpx

from novae_collector.config import CollectorSettings
from novae_collector.models import CollectorBatch
from novae_collector.spool import Spool, StoredBatch


class CollectorConfigurationError(RuntimeError):
    pass


class CollectorUploadRejected(RuntimeError):
    pass


class BatchUploader:
    def __init__(
        self,
        settings: CollectorSettings,
        *,
        client: httpx.Client | None = None,
        spool: Spool | None = None,
        clock: Callable[[], datetime] | None = None,
        nonce_factory: Callable[[], str] | None = None,
    ) -> None:
        self.settings = settings
        self.client = client or httpx.Client(
            base_url=str(settings.cloud_base_url),
            timeout=settings.upload_timeout_seconds,
        )
        self.spool = spool or Spool(settings.spool_path)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.nonce_factory = nonce_factory or (lambda: secrets.token_hex(16))

    def _headers(self, body: bytes, *, now: datetime) -> dict[str, str]:
        timestamp = str(int(now.timestamp()))
        nonce = self.nonce_factory()
        canonical = f"{timestamp}\n{nonce}\n{hashlib.sha256(body).hexdigest()}"
        signature = hmac.new(
            self.settings.cloud_secret.get_secret_value().encode("utf-8"),
            canonical.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return {
            "Content-Type": "application/json",
            "X-NOVAE-Collector-Id": self.settings.collector_id,
            "X-NOVAE-Timestamp": timestamp,
            "X-NOVAE-Nonce": nonce,
            "X-NOVAE-Signature": signature,
        }

    def _attempt(self, stored: StoredBatch, *, now: datetime) -> bool:
        try:
            response = self.client.post(
                "/api/novae/v1/collector/batches",
                content=stored.payload,
                headers=self._headers(stored.payload, now=now),
            )
        except httpx.RequestError:
            self.spool.mark_failed(stored.batch_id, now=now)
            return False

        if response.status_code == 202:
            self.spool.ack(stored.batch_id)
            return True
        if response.status_code == 401:
            raise CollectorConfigurationError("cloud rejected collector credentials")
        if response.status_code == 409 or response.status_code >= 500:
            self.spool.mark_failed(stored.batch_id, now=now)
            return False
        raise CollectorUploadRejected(
            f"cloud rejected collector batch with HTTP {response.status_code}"
        )

    def fetch_plan(self) -> dict | None:
        """Read the cloud-owned collection plan with the same HMAC identity."""
        now = self.clock()
        try:
            response = self.client.get(
                "/api/novae/v1/collector/plan",
                headers=self._headers(b"", now=now),
            )
        except httpx.RequestError:
            return None
        if response.status_code == 200:
            payload = response.json()
            if not isinstance(payload, dict):
                raise CollectorUploadRejected("cloud returned an invalid collector plan")
            return payload
        if response.status_code == 401:
            raise CollectorConfigurationError("cloud rejected collector credentials")
        if response.status_code == 409 or response.status_code >= 500:
            return None
        raise CollectorUploadRejected(
            f"cloud rejected collector plan with HTTP {response.status_code}"
        )

    def send(self, batch: CollectorBatch) -> bool:
        stored = self.enqueue(batch)
        self.flush()
        return self.spool.get(stored.batch_id) is None

    def enqueue(self, batch: CollectorBatch) -> StoredBatch:
        """Durably queue a batch without blocking the realtime receive loop."""
        if batch.collector_id != self.settings.collector_id:
            raise CollectorConfigurationError(
                "collector batch identity does not match uploader configuration"
            )
        now = self.clock()
        return self.spool.enqueue(batch, now=now)

    def flush(self, *, limit: int = 100) -> int:
        now = self.clock()
        accepted = 0
        for stored in self.spool.due(now=now, limit=limit):
            completed = self._attempt(stored, now=now)
            accepted += int(completed)
            if not completed:
                break
        return accepted
