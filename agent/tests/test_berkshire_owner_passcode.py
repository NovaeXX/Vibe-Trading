from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import api_server


def _config(api_key: str) -> api_server.UserLLMRunConfig:
    return api_server.UserLLMRunConfig(
        provider="openrouter",
        model_name="deepseek/deepseek-v4-pro",
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
    )


def test_owner_passcode_uses_shanghai_date(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BERKSHIRE_OWNER_PASSCODE_PREFIX", "mfm")
    monkeypatch.setenv("BERKSHIRE_OWNER_PASSCODE_TIMEZONE", "Asia/Shanghai")

    now = datetime(2026, 7, 4, 9, 30, tzinfo=ZoneInfo("Asia/Shanghai"))

    assert api_server._berkshire_owner_passcode_for_today(now) == "mfm20260704"
    assert api_server._is_berkshire_owner_passcode("mfm20260704", now)
    assert not api_server._is_berkshire_owner_passcode("mfm20260703", now)


def test_owner_passcode_resolves_to_server_provider_key(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(api_server, "_berkshire_owner_passcode_for_today", lambda now=None: "mfm20260704")
    monkeypatch.setattr(api_server, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setenv("OPENROUTER_API_KEY", "server-openrouter-real-key")

    runtime_config = api_server._build_user_llm_runtime_config(_config("mfm20260704"))

    assert runtime_config["api_key"] == "server-openrouter-real-key"
    assert runtime_config["credential_source"] == "server_owner_passcode"


def test_owner_passcode_requires_server_provider_key(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(api_server, "_berkshire_owner_passcode_for_today", lambda now=None: "mfm20260704")
    monkeypatch.setattr(api_server, "ENV_PATH", tmp_path / ".env")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    with pytest.raises(api_server.HTTPException) as excinfo:
        api_server._build_user_llm_runtime_config(_config("mfm20260704"))

    assert excinfo.value.status_code == 400
    assert "服务器尚未配置" in str(excinfo.value.detail)


def test_expired_owner_passcode_is_not_treated_as_user_key(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(api_server, "_berkshire_owner_passcode_for_today", lambda now=None: "mfm20260704")
    monkeypatch.setattr(api_server, "ENV_PATH", tmp_path / ".env")

    with pytest.raises(api_server.HTTPException) as excinfo:
        api_server._build_user_llm_runtime_config(_config("mfm20260703"))

    assert excinfo.value.status_code == 400
    assert "授权访问码已过期或不正确" in str(excinfo.value.detail)


def test_user_api_key_still_uses_browser_supplied_key(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(api_server, "_berkshire_owner_passcode_for_today", lambda now=None: "mfm20260704")
    monkeypatch.setattr(api_server, "ENV_PATH", tmp_path / ".env")

    runtime_config = api_server._build_user_llm_runtime_config(_config("sk-user-real-key-123"))

    assert runtime_config["api_key"] == "sk-user-real-key-123"
    assert runtime_config["credential_source"] == "user_api_key"
