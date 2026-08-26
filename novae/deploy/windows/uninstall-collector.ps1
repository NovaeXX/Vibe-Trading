[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$taskName = 'NOVAE-Tonghuasun-Collector'
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($null -eq $task) {
    Write-Host "未找到任务：$taskName"
    exit 0
}

Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
Write-Host "已停止并注销任务：$taskName"
Write-Host '采集队列和日志均已保留。'
