import json
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def default_plugin_home() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "TonghuasunCodex"
    return Path.home() / "AppData" / "Local" / "TonghuasunCodex"


class CollectorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NOVAE_COLLECTOR_",
        extra="ignore",
    )

    collector_id: str = Field(default="novae-windows-1", min_length=3, max_length=64)
    cloud_base_url: AnyHttpUrl
    cloud_secret: SecretStr
    plugin_home: Path = Field(default_factory=default_plugin_home)
    spool_path: Path = Path("data/collector-spool.db")
    upload_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    max_batch_items: int = Field(default=500, ge=1, le=5000)
    allow_insecure_cloud: bool = False
    environment: Literal["production", "test"] = "production"
    plugin_base_url: AnyHttpUrl | None = Field(default=None, exclude=True)
    plugin_token: SecretStr | None = Field(default=None, exclude=True)
    plugin_version: str = Field(default="unknown", exclude=True)

    @model_validator(mode="after")
    def discover_and_validate(self) -> "CollectorSettings":
        cloud_secret = self.cloud_secret.get_secret_value().strip()
        if not cloud_secret:
            raise ValueError("cloud secret cannot be blank")
        self.cloud_secret = SecretStr(cloud_secret)
        if self.allow_insecure_cloud and self.environment != "test":
            raise ValueError("insecure cloud override is allowed only in automated tests")
        if self.cloud_base_url.scheme != "https" and not (
            self.allow_insecure_cloud and self.environment == "test"
        ):
            raise ValueError("cloud_base_url must use HTTPS")

        config_path = self.plugin_home / "config.json"
        endpoint_path = self.plugin_home / "runtime" / "endpoint.json"
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            endpoint = json.loads(endpoint_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("Tonghuashun plugin discovery files are unavailable") from error

        token = str(config.get("localAccessToken") or "").strip()
        base_url = str(endpoint.get("baseUrl") or "").strip()
        parsed = urlparse(base_url)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"127.0.0.1", "localhost"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port is None
        ):
            raise ValueError("plugin URL must be an HTTP loopback address")
        if not token:
            raise ValueError("plugin local access token is unavailable")

        self.plugin_base_url = AnyHttpUrl(base_url)
        self.plugin_token = SecretStr(token)
        self.plugin_version = str(endpoint.get("pluginVersion") or "unknown")[:32]
        return self
