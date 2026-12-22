param([switch]$Lan, [switch]$Build)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Push-Location $root
$job = $null
$originalBackend = $env:BACKEND_URL
$originalApi = $env:NEXT_PUBLIC_API_URL
try {
    $env:BACKEND_URL = 'http://127.0.0.1:8277'
    $env:NEXT_PUBLIC_API_URL = '/api/'
    if (!(Test-Path '.venv/Scripts/python.exe') -or !(Test-Path 'frontend/node_modules/next')) {
        throw 'Install the project Python and frontend dependencies first.'
    }
    $workspace = Join-Path $root '.tools/driver-preview'
    New-Item -ItemType Directory -Force -Path $workspace | Out-Null
    $pointer = Join-Path $workspace 'current.txt'
    if ($Build -or !(Test-Path $pointer)) {
        # Build in a separate directory so a running legacy Next server is unaffected.
        $release = Join-Path $workspace ([guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $release | Out-Null
        Copy-Item frontend/src,frontend/public -Recurse -Destination $release
        Copy-Item frontend/*.mjs,frontend/*.json -Destination $release
        New-Item -ItemType Junction -Path (Join-Path $release 'node_modules') -Target (Resolve-Path 'frontend/node_modules') | Out-Null
        Push-Location $release
        try {
            npm.cmd run build
            if ($LASTEXITCODE -ne 0) { throw 'Driver build failed' }
        } finally { Pop-Location }
        Set-Content -LiteralPath $pointer -Value $release
    }
    $release = Get-Content -LiteralPath $pointer -First 1
    if (!(Test-Path (Join-Path $release '.next/BUILD_ID'))) {throw 'Rebuild using -Build.'}
    foreach ($port in 8277,3277) {
        if ([System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $port) {
            throw "Port $port is already in use. Stop the previous preview first."
        }
    }
    $job = Start-Job -ArgumentList $root,$workspace -ScriptBlock {
        param($root,$workspace)
        Set-Location $workspace
        $env:PYTHONPATH=$root
        $env:PARKROUTE_DATABASE='sqlite:///driver-demo.db'
        & (Join-Path $root '.venv/Scripts/python.exe') -m uvicorn backend.main:app --host 127.0.0.1 --port 8277
    }
    $ready=$false
    for ($i=0; $i -lt 90; $i++) {
        try {
            if ((Invoke-RestMethod 'http://127.0.0.1:8277/health' -TimeoutSec 2).ok) { $ready=$true;break }
        } catch { Start-Sleep -Seconds 1 }
    }
    if (!$ready) { throw 'Driver backend did not start.' }
    $bind = if ($Lan) { '0.0.0.0' } else { '127.0.0.1' }
    Write-Host 'Open http://127.0.0.1:3277/ on the laptop. Local key file is .tools/driver-preview/.env.admin unless PARKROUTE_ADMIN_KEY is set.'
    Set-Location $release
    node node_modules/next/dist/bin/next start -H $bind -p 3277
} finally {
    if ($job) {
        Stop-Job $job
        Receive-Job $job -ErrorAction Continue
        Remove-Job $job
    }
    $env:BACKEND_URL = $originalBackend
    $env:NEXT_PUBLIC_API_URL = $originalApi
    Pop-Location
}
