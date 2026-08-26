[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$CollectorRoot,
    [Parameter(Mandatory = $true)]
    [string]$CollectorVenvPath,
    [Parameter(Mandatory = $true)]
    [string]$EnvFile,
    [switch]$RunCollector
)

$ErrorActionPreference = 'Stop'
$taskName = 'NOVAE-Tonghuasun-Collector'

function Resolve-ExistingPath([string]$Path, [string]$Label) {
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "$Label 不存在：$Path"
    }
    return (Resolve-Path -LiteralPath $Path).Path
}

function Import-CollectorEnvironment([string]$Path) {
    $required = @(
        'NOVAE_COLLECTOR_CLOUD_BASE_URL',
        'NOVAE_COLLECTOR_CLOUD_SECRET'
    )
    $loaded = @{}
    foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
        if ($line -match '^\s*(NOVAE_COLLECTOR_[A-Z0-9_]+)\s*=\s*(.*)\s*$') {
            $name = $Matches[1]
            $value = $Matches[2].Trim()
            if (($value.StartsWith('"') -and $value.EndsWith('"')) -or
                ($value.StartsWith("'") -and $value.EndsWith("'"))) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            [Environment]::SetEnvironmentVariable($name, $value, 'Process')
            $loaded[$name] = $value
        }
    }
    foreach ($name in $required) {
        if (-not $loaded.ContainsKey($name) -or [string]::IsNullOrWhiteSpace($loaded[$name])) {
            throw "环境文件缺少必填项：$name"
        }
    }
    if (-not $loaded['NOVAE_COLLECTOR_CLOUD_BASE_URL'].StartsWith('https://')) {
        throw 'NOVAE_COLLECTOR_CLOUD_BASE_URL 必须使用 HTTPS'
    }
}

function Quote-TaskArgument([string]$Value) {
    if ($Value.Contains('"')) {
        throw '任务参数路径不能包含双引号'
    }
    return '"' + $Value + '"'
}

$collectorRootPath = Resolve-ExistingPath $CollectorRoot 'Collector 目录'
$venvPath = Resolve-ExistingPath $CollectorVenvPath 'Collector 虚拟环境'
$envFilePath = Resolve-ExistingPath $EnvFile 'Collector 环境文件'
$pythonPath = Join-Path $venvPath 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw "Collector Python 不存在：$pythonPath"
}
Import-CollectorEnvironment $envFilePath

$logRoot = Join-Path $env:LOCALAPPDATA 'NOVAECollector\logs'
New-Item -ItemType Directory -Path $logRoot -Force | Out-Null

if ($RunCollector) {
    $logPath = Join-Path $logRoot ("collector-{0}.log" -f (Get-Date -Format 'yyyyMMdd'))
    Push-Location $collectorRootPath
    try {
        & $pythonPath -m novae_collector.main run *>> $logPath
        exit $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}

& $pythonPath -c 'import novae_collector' | Out-Null
$pwshPath = (Get-Command 'pwsh.exe' -ErrorAction Stop).Source
$arguments = @(
    '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden',
    '-ExecutionPolicy', 'Bypass', '-File', (Quote-TaskArgument $PSCommandPath),
    '-CollectorRoot', (Quote-TaskArgument $collectorRootPath),
    '-CollectorVenvPath', (Quote-TaskArgument $venvPath),
    '-EnvFile', (Quote-TaskArgument $envFilePath), '-RunCollector'
) -join ' '
$action = New-ScheduledTaskAction `
    -Execute $pwshPath `
    -Argument $arguments `
    -WorkingDirectory $collectorRootPath
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -StartWhenAvailable

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -User $env:USERNAME `
    -Force | Out-Null

Write-Host "已注册当前用户任务：$taskName"
Write-Host "日志目录：$logRoot"
Write-Host '任务只在用户登录且 Windows 未睡眠时运行。'
