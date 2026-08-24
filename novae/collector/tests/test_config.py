import json

import pytest
from pydantic import ValidationError

from novae_collector.config import CollectorSettings
from novae_collector.models import CollectorBatch, SourceProvenance


def write_plugin_config(home, *, token: str, base_url: str) -> None:
    (home / "runtime").mkdir(parents=True)
    (home / "config.json").write_text(
        json.dumps({"localAccessToken": token}), encoding="utf-8"
    )
    (home / "runtime" / "endpoint.json").write_text(
        json.dumps({"baseUrl": base_url, "pluginVersion": "0.2.5"}),
        encoding="utf-8",
    )


def test_discovery_keeps_plugin_token_out_of_batch(tmp_path) -> None:
    write_plugin_config(
        tmp_path, token="plugin-local-token", base_url="http://127.0.0.1:17180"
    )
    config = CollectorSettings(
        plugin_home=tmp_path,
        cloud_base_url="https://novae.example.com",
        cloud_secret="cloud-secret",
    )
    batch = CollectorBatch(
        batchId="12345678-1234-4234-8234-1234567890ab",
        collectorId=config.collector_id,
        dataset="quote",
        capturedAt="2026-08-25T01:30:00Z",
        pluginVersion=config.plugin_version,
        provenance=SourceProvenance(
            source="tonghuasun_plugin",
            sourceTimestamp="2026-08-25T01:30:00Z",
            receivedAt="2026-08-25T01:30:01Z",
            freshness="fresh",
            traceId="trace-1",
        ),
        items=[],
    )

    assert config.plugin_token.get_secret_value() == "plugin-local-token"
    assert "plugin-local-token" not in batch.model_dump_json(by_alias=True)
    assert "plugin-local-token" not in str(config)


def test_rejects_non_loopback_plugin_url(tmp_path) -> None:
    write_plugin_config(
        tmp_path, token="token", base_url="http://192.168.1.20:17180"
    )

    with pytest.raises(ValidationError, match="loopback"):
        CollectorSettings(
            plugin_home=tmp_path,
            cloud_base_url="https://novae.example.com",
            cloud_secret="cloud-secret",
        )


def test_production_rejects_insecure_cloud_override(tmp_path) -> None:
    write_plugin_config(tmp_path, token="token", base_url="http://localhost:17180")

    with pytest.raises(ValidationError, match="automated tests"):
        CollectorSettings(
            plugin_home=tmp_path,
            cloud_base_url="http://cloud.example.com",
            cloud_secret="cloud-secret",
            allow_insecure_cloud=True,
            environment="production",
        )


def test_test_environment_can_use_http_fake_cloud(tmp_path) -> None:
    write_plugin_config(tmp_path, token="token", base_url="http://localhost:17180")

    settings = CollectorSettings(
        plugin_home=tmp_path,
        cloud_base_url="http://cloud.test",
        cloud_secret="cloud-secret",
        allow_insecure_cloud=True,
        environment="test",
    )

    assert str(settings.cloud_base_url) == "http://cloud.test/"


def test_cloud_secret_cannot_be_blank(tmp_path) -> None:
    write_plugin_config(tmp_path, token="token", base_url="http://localhost:17180")

    with pytest.raises(ValidationError, match="cloud secret"):
        CollectorSettings(
            plugin_home=tmp_path,
            cloud_base_url="https://novae.example.com",
            cloud_secret="   ",
        )
