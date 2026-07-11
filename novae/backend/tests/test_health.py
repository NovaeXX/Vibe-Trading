from datetime import datetime

from fastapi.testclient import TestClient

from novae_api.main import app


def test_health_returns_versioned_utc_status() -> None:
    response = TestClient(app).get("/api/novae/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["version"] == "0.1.0"
    assert datetime.fromisoformat(payload["time"]).tzinfo is not None
