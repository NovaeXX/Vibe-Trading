param(
    [int]$StablePort = 7893,
    [string]$TaskName = 'Codex Proxy Guard'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$installRoot = Join-Path $env:LOCALAPPDATA 'CodexProxyGuard'
New-Item -ItemType Directory -Force -Path $installRoot | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'ProxyGuard.ps1') -Destination $installRoot -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'ProxyGuard.Core.psm1') -Destination $installRoot -Force

Import-Module (Join-Path $installRoot 'ProxyGuard.Core.psm1') -Force
$dotEnvPath = Join-Path (Join-Path $env:USERPROFILE '.codex') '.env'
if (Test-Path -LiteralPath $dotEnvPath) {
    Copy-Item -LiteralPath $dotEnvPath -Destination "$dotEnvPath.proxy-guard-backup" -Force
}
Set-CodexProxyConfiguration -StablePort $StablePort | Out-Null

$scriptPath = Join-Path $installRoot 'ProxyGuard.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument (
    "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$scriptPath`" -StablePort $StablePort"
)
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([timespan]::Zero) `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Output "Installed $TaskName at $installRoot using stable port $StablePort"
