param([int]$StablePort = 7893)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'ProxyGuard.Core.psm1') -Force

$upstream = Get-ProxyUpstreamPort -StablePort $StablePort
if ($null -eq $upstream) {
    throw 'No usable upstream proxy was detected.'
}
if (-not (Test-HttpProxy -Port $upstream)) {
    throw "Detected upstream proxy $upstream failed its health check."
}

$temporary = Join-Path $env:TEMP "codex-proxy-guard-$PID.env"
try {
    [System.IO.File]::WriteAllLines($temporary, @('EXISTING_VALUE=keep', 'HTTP_PROXY=http://old'), [System.Text.UTF8Encoding]::new($false))
    Set-DotEnvProxy -Path $temporary -ProxyUrl "http://127.0.0.1:$StablePort" -NoProxy 'localhost,127.0.0.1,::1'
    $content = Get-Content -LiteralPath $temporary -Encoding UTF8
    if ('EXISTING_VALUE=keep' -notin $content) { throw 'Existing dot-env values were not preserved.' }
    if ((@($content | Where-Object { $_ -like 'HTTP_PROXY=*' })).Count -ne 1) { throw 'HTTP_PROXY was not replaced exactly once.' }
    if ("HTTP_PROXY=http://127.0.0.1:$StablePort" -notin $content) { throw 'Stable proxy endpoint was not written.' }
}
finally {
    Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue
}

Write-Output "Proxy guard core checks passed; upstream is 127.0.0.1:$upstream"
