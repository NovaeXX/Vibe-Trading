from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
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
    news_base_url: str = "http://127.0.0.1:8000"
    news_page_size: int = 100
    news_max_pages: int = 50
    news_stale_after_minutes: int = 120

    @field_validator("database_path", mode="before")
    @classmethod
    def resolve_database_path(cls, value: str | Path) -> Path:
        path = Path(value)
        if path.is_absolute():
            return path
        return (BACKEND_ROOT / path).resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()
