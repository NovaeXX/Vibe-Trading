Set-StrictMode -Version Latest

function Test-HttpProxy {
    param(
        [Parameter(Mandatory = $true)][int]$Port,
        [int]$TimeoutMs = 3000
    )

    try {
        $request = [System.Net.HttpWebRequest]::Create('http://www.gstatic.com/generate_204')
        $request.Proxy = [System.Net.WebProxy]::new("http://127.0.0.1:$Port")
        $request.Method = 'GET'
        $request.Timeout = $TimeoutMs
        $request.ReadWriteTimeout = $TimeoutMs
        $request.UserAgent = 'CodexProxyGuard/1.0'
        $response = $request.GetResponse()
        try {
            return [int]$response.StatusCode -in 200, 204
        }
        finally {
            $response.Dispose()
        }
    }
    catch {
        return $false
    }
}

function Get-ProxyUpstreamPort {
    param(
        [int]$StablePort = 7893,
        [string[]]$ProcessNames = @(
            'yeshayunCore',
            'mihomo',
            'clash',
            'clash-meta',
            'clash-verge',
            'sing-box',
            'v2ray',
            'xray'
        )
    )

    $processes = foreach ($name in $ProcessNames) {
        Get-Process -Name $name -ErrorAction SilentlyContinue
    }
    $processIds = @($processes | Select-Object -ExpandProperty Id -Unique)
    if ($processIds.Count -eq 0) {
        return $null
    }

    $candidates = foreach ($line in & "$env:SystemRoot\System32\netstat.exe" -ano -p tcp) {
        if ($line -notmatch '^\s*TCP\s+(?<local>\S+):(?<port>\d+)\s+\S+\s+LISTENING\s+(?<pid>\d+)\s*$') {
            continue
        }
        $owner = [int]$Matches.pid
        $port = [int]$Matches.port
        if ($owner -in $processIds -and $port -ne $StablePort) {
            $port
        }
    }

    foreach ($port in @($candidates | Sort-Object)) {
        if (Test-HttpProxy -Port $port) {
            return [int]$port
        }
    }
    return $null
}

function Set-DotEnvProxy {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$ProxyUrl,
        [Parameter(Mandatory = $true)][string]$NoProxy
    )

    $directory = Split-Path -Parent $Path
    if ($directory) {
        New-Item -ItemType Directory -Force -Path $directory | Out-Null
    }
    $existing = if (Test-Path -LiteralPath $Path) {
        @(Get-Content -LiteralPath $Path -Encoding UTF8)
    }
    else {
        @()
    }
    $managed = @('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY')
    $preserved = @($existing | Where-Object {
        $line = $_
        -not ($managed | Where-Object { $line -match "^$([regex]::Escape($_))=" })
    })
    $next = @(
        $preserved
        "HTTP_PROXY=$ProxyUrl"
        "HTTPS_PROXY=$ProxyUrl"
        "ALL_PROXY=$ProxyUrl"
        "NO_PROXY=$NoProxy"
    )
    [System.IO.File]::WriteAllLines($Path, $next, [System.Text.UTF8Encoding]::new($false))
}

function Set-CodexProxyConfiguration {
    param(
        [int]$StablePort = 7893,
        [string]$CodexHome = (Join-Path $env:USERPROFILE '.codex')
    )

    $proxyUrl = "http://127.0.0.1:$StablePort"
    $noProxy = 'localhost,127.0.0.1,::1,36.151.146.124'
    $dotEnvPath = Join-Path $CodexHome '.env'
    Set-DotEnvProxy -Path $dotEnvPath -ProxyUrl $proxyUrl -NoProxy $noProxy
    $environmentKey = 'HKCU:\Environment'
    New-Item -Path $environmentKey -Force | Out-Null
    foreach ($name in 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY') {
        [Environment]::SetEnvironmentVariable($name, $proxyUrl, 'User')
        Set-ItemProperty -Path $environmentKey -Name $name -Value $proxyUrl -Type String
    }
    [Environment]::SetEnvironmentVariable('NO_PROXY', $noProxy, 'User')
    Set-ItemProperty -Path $environmentKey -Name 'NO_PROXY' -Value $noProxy -Type String
    return $dotEnvPath
}

Export-ModuleMember -Function Test-HttpProxy, Get-ProxyUpstreamPort, Set-DotEnvProxy, Set-CodexProxyConfiguration
