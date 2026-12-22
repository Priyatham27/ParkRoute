$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (!(Test-Path frontend/.next/BUILD_ID)) {throw 'Run setup.ps1 first'}
$api = Start-Job -ArgumentList $PSScriptRoot -ScriptBlock {
 param($root)
 Set-Location $root
 .venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
}
try {
 Set-Location frontend
 npm.cmd start -- -H 127.0.0.1
} finally {
 Stop-Job $api
 Receive-Job $api -ErrorAction Continue
 Remove-Job $api
 Set-Location $PSScriptRoot
}
