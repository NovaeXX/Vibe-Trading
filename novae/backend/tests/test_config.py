import pytest
from pydantic import ValidationError

from novae_api.config import BACKEND_ROOT, Settings


def test_relative_database_path_is_resolved_from_backend_root(monkeypatch) -> None:
    monkeypatch.setenv("NOVAE_DATABASE_PATH", "../data/test-novae.db")

    settings = Settings(_env_file=None)

    assert settings.database_path == (BACKEND_ROOT / "../data/test-novae.db").resolve()


def test_production_without_member_identity_secret_disables_personal_api(monkeypatch) -> None:
    monkeypatch.setenv("NOVAE_ENVIRONMENT", "production")
    monkeypatch.delenv("NOVAE_MEMBER_IDENTITY_SECRET", raising=False)

    settings = Settings(_env_file=None)

    assert settings.personal_api_enabled is False


def test_persistent_member_identity_secret_enables_personal_api_without_exposure(
    monkeypatch,
) -> None:
    secret = "persistent-member-identity-secret"
    monkeypatch.setenv("NOVAE_ENVIRONMENT", "production")
    monkeypatch.setenv("NOVAE_MEMBER_IDENTITY_SECRET", secret)

    settings = Settings(_env_file=None)

    assert settings.personal_api_enabled is True
    assert secret not in str(settings)
    assert secret not in str(settings.model_dump())


def test_default_model_api_host_allowlist_contains_only_openai() -> None:
    settings = Settings(_env_file=None)

    assert settings.model_api_allowed_hosts == ("api.openai.com",)


def test_default_codex_model_matches_chatgpt_account_support() -> None:
    settings = Settings(_env_file=None)

    assert settings.codex_model == "gpt-5.5"


def test_global_market_credentials_are_optional_and_redacted(monkeypatch) -> None:
    monkeypatch.setenv("NOVAE_FRED_API_KEY", "fred-private-key")
    monkeypatch.setenv("NOVAE_ALPACA_API_KEY_ID", "alpaca-private-id")
    monkeypatch.setenv("NOVAE_ALPACA_API_SECRET_KEY", "alpaca-private-secret")
    monkeypatch.setenv("NOVAE_JQUANTS_API_KEY", "jquants-private-key")

    settings = Settings(_env_file=None)

    assert settings.global_market_timeout_seconds == 12.0
    dumped = str(settings.model_dump())
    assert "fred-private-key" not in dumped
    assert "alpaca-private-id" not in dumped
    assert "alpaca-private-secret" not in dumped
    assert "jquants-private-key" not in dumped


def test_auction_runtime_is_disabled_by_default_in_local_tests() -> None:
    settings = Settings(_env_file=None)

    assert settings.auction_runtime_enabled is False
    assert settings.auction_strategy_version == "auction-board-v1.0.0"
    assert settings.auction_candidate_limit == 80


def test_auction_candidate_limit_is_bounded(monkeypatch) -> None:
    monkeypatch.setenv("NOVAE_AUCTION_CANDIDATE_LIMIT", "500")

    try:
        Settings(_env_file=None)
    except ValueError as error:
        assert "auction_candidate_limit" in str(error)
    else:
        raise AssertionError("candidate limit above 100 must be rejected")


def test_enabled_collector_requires_one_nonempty_secret(monkeypatch) -> None:
    monkeypatch.setenv("NOVAE_COLLECTOR_ENABLED", "true")
    monkeypatch.setenv("NOVAE_COLLECTOR_HMAC_SECRET", "   ")

    with pytest.raises(ValidationError, match="exactly one secret source"):
        Settings(_env_file=None)


def test_collector_rejects_inline_and_file_secrets_together(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("NOVAE_COLLECTOR_HMAC_SECRET", "inline-secret")
    monkeypatch.setenv("NOVAE_COLLECTOR_HMAC_SECRET_FILE", str(tmp_path / "secret"))

    with pytest.raises(ValidationError, match="only one collector secret source"):
        Settings(_env_file=None)
