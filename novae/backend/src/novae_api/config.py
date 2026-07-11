from functools import lru_cache
from pathlib import Path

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
