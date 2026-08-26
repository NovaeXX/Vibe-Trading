from pathlib import Path


def test_api_service_loads_backend_from_the_active_release() -> None:
    service = Path(__file__).parents[2] / "deploy" / "novae-api.service"
    contents = service.read_text(encoding="utf-8")

    assert "Environment=PYTHONPATH=/opt/novae/backend/src" in contents


def test_quant_timers_use_local_shadow_commands_and_shanghai_schedule() -> None:
    deploy = Path(__file__).parents[2] / "deploy"
    open_service = (deploy / "novae-quant-open.service").read_text(encoding="utf-8")
    close_service = (deploy / "novae-quant-close.service").read_text(encoding="utf-8")
    open_timer = (deploy / "novae-quant-open.timer").read_text(encoding="utf-8")
    close_timer = (deploy / "novae-quant-close.timer").read_text(encoding="utf-8")

    assert "novae_api.commands.quant_phase open" in open_service
    assert "novae_api.commands.quant_phase day-end" in close_service
    assert "novae_api.commands.quant_phase close" in close_service
    assert "09:29:00 Asia/Shanghai" in open_timer
    assert "15:10:00 Asia/Shanghai" in close_timer
    assert "Persistent=true" in open_timer
    assert "Persistent=true" in close_timer


def test_quant_environment_and_health_contract_are_documented() -> None:
    deploy = Path(__file__).parents[2] / "deploy"
    environment = (deploy / "novae.env.production.example").read_text(encoding="utf-8")
    health = (deploy / "check-novae-health.sh").read_text(encoding="utf-8")

    assert "NOVAE_COLLECTOR_HMAC_SECRET_FILE=/etc/novae/collector.secret" in environment
    assert "NOVAE_QUANT_RUNTIME_ENABLED=true" in environment
    assert "NOVAE_QUANT_SHADOW_MODE=true" in environment
    assert "/api/novae/v1/quant/health" in health
    assert "sourceHealth" in health


def test_windows_collector_scripts_are_scoped_and_preserve_local_data() -> None:
    windows = Path(__file__).parents[2] / "deploy" / "windows"
    install = (windows / "install-collector.ps1").read_text(encoding="utf-8")
    uninstall = (windows / "uninstall-collector.ps1").read_text(encoding="utf-8")

    assert "NOVAE-Tonghuasun-Collector" in install
    assert "New-ScheduledTaskTrigger -AtLogOn" in install
    assert "RestartCount 999" in install
    assert "NOVAE_COLLECTOR_CLOUD_SECRET" in install
    assert "Get-Command 'pwsh.exe'" in install
    assert "-Execute $pwshPath" in install
    assert "-Execute 'powershell.exe'" not in install
    assert "Unregister-ScheduledTask" in uninstall
    assert "Remove-Item" not in uninstall
