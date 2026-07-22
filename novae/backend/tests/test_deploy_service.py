from pathlib import Path


def test_api_service_loads_backend_from_the_active_release() -> None:
    service = Path(__file__).parents[2] / "deploy" / "novae-api.service"
    contents = service.read_text(encoding="utf-8")

    assert "Environment=PYTHONPATH=/opt/novae/backend/src" in contents