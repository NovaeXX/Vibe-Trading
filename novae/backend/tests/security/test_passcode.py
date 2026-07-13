from datetime import datetime
from zoneinfo import ZoneInfo

from novae_api.security.passcode import OwnerPasscodeVerifier


def test_owner_passcode_uses_current_shanghai_date() -> None:
    now = datetime(2026, 7, 13, 23, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    verifier = OwnerPasscodeVerifier(prefix="mfm", now=lambda: now)

    assert verifier.verify("mfm20260713") is True
    assert verifier.verify("mfm20260712") is False
    assert verifier.verify("") is False


def test_blank_prefix_disables_owner_passcode() -> None:
    now = datetime(2026, 7, 13, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    verifier = OwnerPasscodeVerifier(prefix="", now=lambda: now)

    assert verifier.verify("20260713") is False
