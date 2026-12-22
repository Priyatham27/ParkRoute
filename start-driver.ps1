param([switch]$Lan, [switch]$Build, [switch]$Field, [switch]$Mobile, [switch]$BuildOnly)
if ($BuildOnly) { $Build = $true }
if ($Mobile) { $Field = [switch]::new($true) }
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Push-Location $root
$job = $null
$webPort = if ($Field) { 3378 } else { 3277 }
$apiPort = if ($Field) { 8378 } else { 8277 }
$preview = if ($Field) { 'field-preview' } else { 'driver-preview' }
$originalMaps = $env:NEXT_PUBLIC_GOOGLE_MAPS_API_KEY
$originalMapId = $env:NEXT_PUBLIC_GOOGLE_MAP_ID
$originalRoutes = $env:GOOGLE_ROUTES_API_KEY
$originalBackend = $env:BACKEND_URL
$originalApi = $env:NEXT_PUBLIC_API_URL
try {
    $env:BACKEND_URL = "http://127.0.0.1:$apiPort"
    $env:NEXT_PUBLIC_API_URL = '/api/'
    if (!(Test-Path '.venv/Scripts/python.exe') -or !(Test-Path 'frontend/node_modules/next')) {
        throw 'Install the project Python and frontend dependencies first.'
    }
    $workspace = Join-Path $root ".tools/$preview"
    New-Item -ItemType Directory -Force -Path $workspace | Out-Null
    if ($Field) {
        if ($Lan) { throw 'Use the loopback preview for local Google checks.' }
        # Read only browser settings. Do not copy env files into the Next release.
        $env:GOOGLE_ROUTES_API_KEY = $null
        $browserEnv = node -e "const fs=require('node:fs');const env=fs.existsSync('frontend/.env.local')?require('node:util').parseEnv(fs.readFileSync('frontend/.env.local','utf8')):{};console.log(JSON.stringify({key:env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY,id:env.NEXT_PUBLIC_GOOGLE_MAP_ID}))" | ConvertFrom-Json
        if ($browserEnv.key) { $env:NEXT_PUBLIC_GOOGLE_MAPS_API_KEY = $browserEnv.key }
        if ($browserEnv.id) { $env:NEXT_PUBLIC_GOOGLE_MAP_ID = $browserEnv.id }
        if (!$env:NEXT_PUBLIC_GOOGLE_MAPS_API_KEY) { throw 'Set NEXT_PUBLIC_GOOGLE_MAPS_API_KEY in frontend/.env.local.' }
    }
    if ($Mobile -and !(Test-Path '.tools/cloudflared.exe')) { throw 'Install cloudflared in .tools first.' }
    $pointer = Join-Path $workspace 'current.txt'
    if ($Field -and (Test-Path $pointer) -and (Test-Path 'frontend/.env.local')) {
        if ((Get-Item 'frontend/.env.local').LastWriteTimeUtc -gt (Get-Item $pointer).LastWriteTimeUtc) { $Build = $true }
    }
    if ($Mobile -and (Test-Path $pointer) -and !(Test-Path (Join-Path (Get-Content $pointer -First 1) 'mobile-preview.mjs'))) { $Build=$true }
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
    if ($BuildOnly) { Write-Host "Build ready for the next preview launch."; return }
    foreach ($port in $apiPort,$webPort) {
        if ([System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $port) {
            throw "Port $port is already in use. Stop the previous preview first."
        }
    }
    $env:GOOGLE_ROUTES_API_KEY = $originalRoutes
    $job = Start-Job -ArgumentList $root,$workspace,$apiPort,$Field.IsPresent,$Mobile.IsPresent -ScriptBlock {
        param($root,$workspace,$apiPort,$fieldMode,$mobileMode)
        $env:PARKROUTE_MOBILE = if ($mobileMode) { "1" } else { "0" }
        $ErrorActionPreference = 'Stop'
        $env:PARKROUTE_FIELD_PREVIEW = $null
        if ($fieldMode) {
            $env:PARKROUTE_FIELD_PREVIEW = "1"
            Set-Location $root
            $key = node -e "const fs=require('node:fs');if(fs.existsSync('.env'))process.stdout.write(require('node:util').parseEnv(fs.readFileSync('.env','utf8')).GOOGLE_ROUTES_API_KEY||'')"
            if ($key) { $env:GOOGLE_ROUTES_API_KEY = $key }
            if (!$env:GOOGLE_ROUTES_API_KEY) { throw 'Set GOOGLE_ROUTES_API_KEY in the root .env file.' }
        }
        Set-Location $workspace
        $env:PYTHONPATH=$root
        $env:PARKROUTE_DATABASE='sqlite:///driver-demo.db'
        # Windows PowerShell treats Uvicorn's stderr startup log as an error.
        $ErrorActionPreference = 'Continue'
        & (Join-Path $root '.venv/Scripts/python.exe') -m uvicorn backend.main:app --host 127.0.0.1 --port $apiPort --log-level warning
    }
    if ($Field) { $env:GOOGLE_ROUTES_API_KEY = $null }
    $ready=$false
    for ($i=0; $i -lt 90; $i++) {
        if ($job.State -in @("Failed","Completed")) { throw "Backend exited. Check the root .env and Python dependencies." }
        try {
            if ((Invoke-RestMethod "http://127.0.0.1:$apiPort/health" -TimeoutSec 2).ok) { $ready=$true;break }
        } catch { Start-Sleep -Seconds 1 }
    }
    if (!$ready) { throw 'Driver backend did not start.' }
    $bind = if ($Lan) { '0.0.0.0' } else { '127.0.0.1' }
    Write-Host "Open http://127.0.0.1:$webPort/ on the laptop."
    if (!$Field) { Write-Host "Local key file is .tools/$preview/.env.admin unless PARKROUTE_ADMIN_KEY is set." }
    Set-Location $release
    if ($Mobile) { node mobile-preview.mjs } else { node node_modules/next/dist/bin/next start -H $bind -p $webPort }
} finally {
    if ($job) {
        Stop-Job $job
        Receive-Job $job -ErrorAction Continue
        Remove-Job $job
    }
    $env:GOOGLE_ROUTES_API_KEY = $originalRoutes
    $env:NEXT_PUBLIC_GOOGLE_MAPS_API_KEY = $originalMaps
    $env:NEXT_PUBLIC_GOOGLE_MAP_ID = $originalMapId
    $env:BACKEND_URL = $originalBackend
    $env:NEXT_PUBLIC_API_URL = $originalApi
    Pop-Location
}
