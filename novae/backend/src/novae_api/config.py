from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from novae_api import __version__

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_prefix="NOVAE_",
        extra="ignore",
    )

    app_name: str = "NOVAE API"
    version: str = __version__
    environment: str = "development"
    api_prefix: str = "/api/novae/v1"
    api_host: str = "127.0.0.1"
    api_port: int = 8770
    database_path: Path = BACKEND_ROOT.parent / "data" / "novae.db"
    owner_passcode_prefix: str = "mfm"
    session_cookie_name: str = "novae_session"
    session_ttl_hours: int = 24
    session_cookie_secure: bool = False
    auth_max_failures: int = 5
    auth_failure_window_seconds: int = 600
    member_identity_secret: SecretStr | None = None
    model_api_allowed_hosts: tuple[str, ...] = ("api.openai.com",)
    codex_model: str = "gpt-5.5"
    analysis_timeout_seconds: float = Field(default=180.0, gt=0, le=600)
    news_base_url: str = "http://127.0.0.1:8000"
    news_page_size: int = 100
    news_max_pages: int = 50
    news_stale_after_minutes: int = 120
    global_market_timeout_seconds: float = Field(default=12.0, gt=0, le=60)
    fred_api_key: SecretStr | None = None
    alpaca_api_key_id: SecretStr | None = None
    alpaca_api_secret_key: SecretStr | None = None
    jquants_api_key: SecretStr | None = None
    auction_runtime_enabled: bool = False
    auction_strategy_version: str = "auction-board-v1.0.0"
    auction_candidate_limit: int = Field(default=80, ge=1, le=100)
    quant_runtime_enabled: bool = False
    quant_strategy_version: str = "a-stock-enhanced-v1.0.0"
    quant_shadow_mode: bool = True
    collector_enabled: bool = False
    collector_id: str = Field(default="novae-windows-1", min_length=3, max_length=64)
    collector_hmac_secret: SecretStr | None = None
    collector_hmac_secret_file: Path | None = None
    collector_clock_skew_seconds: int = Field(default=300, ge=30, le=900)

    @field_validator("database_path", mode="before")
    @classmethod
    def resolve_database_path(cls, value: str | Path) -> Path:
        path = Path(value)
        if path.is_absolute():
            return path
        return (BACKEND_ROOT / path).resolve()

    @field_validator("model_api_allowed_hosts")
    @classmethod
    def normalize_model_api_allowed_hosts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(
            host.strip().lower().rstrip(".") for host in value if host.strip()
        )

    @field_validator("collector_hmac_secret", mode="before")
    @classmethod
    def normalize_collector_secret(cls, value: str | SecretStr | None):
        if value is None:
            return None
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        normalized = raw.strip()
        return normalized or None

    @field_validator("collector_hmac_secret_file", mode="before")
    @classmethod
    def resolve_collector_secret_file(cls, value: str | Path | None) -> Path | None:
        if value is None or value == "":
            return None
        path = Path(value)
        if path.is_absolute():
            return path
        return (BACKEND_ROOT / path).resolve()

    @model_validator(mode="after")
    def validate_collector_secret_source(self) -> "Settings":
        configured = sum(
            source is not None
            for source in (self.collector_hmac_secret, self.collector_hmac_secret_file)
        )
        if configured > 1:
            raise ValueError("configure only one collector secret source")
        if self.collector_enabled and configured != 1:
            raise ValueError("enabled collector requires exactly one secret source")
        return self

    @property
    def personal_api_enabled(self) -> bool:
        if self.member_identity_secret is None:
            return False
        return bool(self.member_identity_secret.get_secret_value().strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
