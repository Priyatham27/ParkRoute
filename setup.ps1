$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (!(Test-Path .venv\Scripts\python.exe)) { python -m venv .venv }
.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
if ($LASTEXITCODE) {throw 'Backend installation failed'}
Set-Location frontend
try {
 npm.cmd ci
 if ($LASTEXITCODE) {throw 'npm ci failed'}
 npm.cmd run build
 if ($LASTEXITCODE) {throw 'Next build failed'}
} finally {Set-Location $PSScriptRoot}
