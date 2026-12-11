$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$NodeModules = Join-Path $FrontendDir "node_modules"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Backend Python 3.11 venv not found at: $VenvPython"
    exit 1
}

if (-not (Get-Command node -ErrorAction SilentlyContinue) -or -not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Error "Node.js and npm must be installed and available on PATH."
    exit 1
}

if (-not (Test-Path $NodeModules)) {
    Write-Error "Frontend dependencies not installed (missing $NodeModules). Run 'npm install' inside frontend/ first."
    exit 1
}

$occupied = Get-NetTCPConnection -LocalPort 8000, 5173 -State Listen -ErrorAction SilentlyContinue
if ($occupied) {
    $ports = ($occupied | Select-Object -ExpandProperty LocalPort -Unique) -join ", "
    Write-Error "Port(s) $ports already in use. Stop existing services before launching."
    exit 1
}

$BackendProc = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "app.api:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $BackendDir `
    -PassThru

$FrontendProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173" `
    -WorkingDirectory $FrontendDir `
    -PassThru

Start-Sleep -Seconds 3
if ($BackendProc.HasExited) {
    Write-Error "Backend process exited unexpectedly with code $($BackendProc.ExitCode)."
    if (-not $FrontendProc.HasExited) { Stop-Process -Id $FrontendProc.Id -Force }
    exit 1
}
if ($FrontendProc.HasExited) {
    Write-Error "Frontend process exited unexpectedly with code $($FrontendProc.ExitCode)."
    if (-not $BackendProc.HasExited) { Stop-Process -Id $BackendProc.Id -Force }
    exit 1
}

Write-Host "ESG Geo Auditor Workstation started:" -ForegroundColor Green
Write-Host "  Backend API : http://localhost:8000 (PID: $($BackendProc.Id))"
Write-Host "  Frontend UI : http://localhost:5173 (PID: $($FrontendProc.Id))"
Write-Host "Shutdown command:" -ForegroundColor Yellow
Write-Host "  Stop-Process -Id $($BackendProc.Id), $($FrontendProc.Id)"
