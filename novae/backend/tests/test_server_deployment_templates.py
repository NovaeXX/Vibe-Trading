from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
GUIDE = ROOT / "SERVER_DEPLOYMENT_GUIDE.md"
SERVICE = ROOT / "deploy/server-templates/app-api.service.template"


def test_sqlite_backups_are_root_managed_outside_application_writable_paths() -> None:
    guide = GUIDE.read_text(encoding="utf-8")
    service = SERVICE.read_text(encoding="utf-8")

    assert "/var/backups/<slug>" in guide
    assert "/var/lib/<slug>/backups" not in guide
    assert "install -d -o root -g root -m 700 /var/backups/<slug>" in guide
    assert 'chown root:root "$SNAPSHOT"' in guide

    read_write_paths = next(
        line for line in service.splitlines() if line.startswith("ReadWritePaths=")
    )
    assert "/var/backups" not in read_write_paths