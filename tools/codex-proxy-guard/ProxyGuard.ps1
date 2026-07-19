param(
    [int]$StablePort = 7893,
    [int]$ProbeIntervalSeconds = 3,
    [string]$LogPath = (Join-Path $env:LOCALAPPDATA 'CodexProxyGuard\proxy-guard.log')
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'ProxyGuard.Core.psm1') -Force

function Write-GuardLog([string]$Message) {
    $directory = Split-Path -Parent $LogPath
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
    if ((Test-Path -LiteralPath $LogPath) -and (Get-Item -LiteralPath $LogPath).Length -gt 1MB) {
        Move-Item -LiteralPath $LogPath -Destination "$LogPath.previous" -Force
    }
    Add-Content -LiteralPath $LogPath -Value "$(Get-Date -Format o) $Message" -Encoding UTF8
}

$mutex = [System.Threading.Mutex]::new($false, 'Local\CodexProxyGuard')
if (-not $mutex.WaitOne(0)) {
    exit 0
}

$listener = $null
$connections = [System.Collections.ArrayList]::new()
try {
    Set-CodexProxyConfiguration -StablePort $StablePort | Out-Null
    $listener = [System.Net.Sockets.TcpListener]::new(
        [System.Net.IPAddress]::Loopback,
        $StablePort
    )
    $listener.Start(64)
    Write-GuardLog "stable proxy listening on 127.0.0.1:$StablePort"

    $upstreamPort = $null
    $nextProbe = [datetime]::MinValue
    while ($true) {
        if ([datetime]::UtcNow -ge $nextProbe) {
            $detected = Get-ProxyUpstreamPort -StablePort $StablePort
            if ($detected -ne $upstreamPort) {
                $upstreamPort = $detected
                if ($null -eq $upstreamPort) {
                    Write-GuardLog 'no usable upstream proxy detected'
                }
                else {
                    Write-GuardLog "upstream proxy changed to 127.0.0.1:$upstreamPort"
                }
            }
            $nextProbe = [datetime]::UtcNow.AddSeconds($ProbeIntervalSeconds)
        }

        while ($listener.Pending()) {
            $client = $listener.AcceptTcpClient()
            if ($null -eq $upstreamPort) {
                $client.Dispose()
                continue
            }
            try {
                $upstream = [System.Net.Sockets.TcpClient]::new()
                $upstream.Connect('127.0.0.1', $upstreamPort)
                $clientStream = $client.GetStream()
                $upstreamStream = $upstream.GetStream()
                [void]$connections.Add([pscustomobject]@{
                    Client = $client
                    Upstream = $upstream
                    ToUpstream = $clientStream.CopyToAsync($upstreamStream)
                    ToClient = $upstreamStream.CopyToAsync($clientStream)
                })
            }
            catch {
                $client.Dispose()
                Write-GuardLog "connection failed: $($_.Exception.Message)"
            }
        }

        foreach ($connection in @($connections)) {
            if ($connection.ToUpstream.IsCompleted -or $connection.ToClient.IsCompleted) {
                $connection.Client.Dispose()
                $connection.Upstream.Dispose()
                [void]$connections.Remove($connection)
            }
        }
        Start-Sleep -Milliseconds 100
    }
}
catch {
    Write-GuardLog "fatal: $($_.Exception.Message)"
    throw
}
finally {
    foreach ($connection in @($connections)) {
        $connection.Client.Dispose()
        $connection.Upstream.Dispose()
    }
    if ($null -ne $listener) {
        $listener.Stop()
    }
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
