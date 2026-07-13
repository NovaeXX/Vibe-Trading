import hmac
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class OwnerPasscodeVerifier:
    def __init__(
        self,
        *,
        prefix: str,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._prefix = prefix.strip()
        self._now = now or (lambda: datetime.now(SHANGHAI_TZ))

    def verify(self, credential: str) -> bool:
        if not self._prefix or not credential:
            return False
        current = self._now()
        if current.tzinfo is None or current.utcoffset() is None:
            current = current.replace(tzinfo=SHANGHAI_TZ)
        expected = f"{self._prefix}{current.astimezone(SHANGHAI_TZ):%Y%m%d}"
        return hmac.compare_digest(credential.strip(), expected)
