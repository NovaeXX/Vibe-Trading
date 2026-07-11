from novae_api.config import BACKEND_ROOT, Settings


def test_relative_database_path_is_resolved_from_backend_root(monkeypatch) -> None:
    monkeypatch.setenv("NOVAE_DATABASE_PATH", "../data/test-novae.db")

    settings = Settings(_env_file=None)

    assert settings.database_path == (BACKEND_ROOT / "../data/test-novae.db").resolve()
