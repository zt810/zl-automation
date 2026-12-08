$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

$NeedsSetup = (
    -not (Test-Path "$Root\.venv\Scripts\python.exe") -or
    -not (Test-Path "$Root\gateway\node_modules\.bin\tsx.cmd") -or
    -not (Test-Path "$Root\frontend\node_modules\.bin\vite.cmd") -or
    -not (Test-Path "$Root\.env")
)

if ($NeedsSetup) {
    Write-Host "First run or dependencies missing. Running setup..." -ForegroundColor Yellow
    & "$PSScriptRoot\setup.ps1"
}

$BackendCommand = "Set-Location '$Root\backend'; & '$Root\.venv\Scripts\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
$GatewayCommand = "Set-Location '$Root\gateway'; npm run dev"
$FrontendCommand = "Set-Location '$Root\frontend'; npm run dev"

Start-Process powershell -ArgumentList @("-NoExit", "-ExecutionPolicy", "Bypass", "-Command", $BackendCommand)
Start-Sleep -Seconds 2
Start-Process powershell -ArgumentList @("-NoExit", "-ExecutionPolicy", "Bypass", "-Command", $GatewayCommand)
Start-Sleep -Seconds 2
Start-Process powershell -ArgumentList @("-NoExit", "-ExecutionPolicy", "Bypass", "-Command", $FrontendCommand)

Write-Host "ZL Auto started in separate PowerShell windows." -ForegroundColor Green
Write-Host "Open http://127.0.0.1:5173" -ForegroundColor Cyan
