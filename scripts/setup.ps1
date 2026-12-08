$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

# 1. File .env: tạo từ .env.example, sinh GATEWAY_SECRET ngẫu nhiên cho máy này.
if (-not (Test-Path "$Root\.env")) {
    $secret = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
    (Get-Content "$Root\.env.example" -Raw) -replace "GATEWAY_SECRET=.*", "GATEWAY_SECRET=$secret" |
        Set-Content "$Root\.env" -Encoding utf8
    Write-Host "Created .env with a new GATEWAY_SECRET. Add LLM_API_KEY to enable AI replies." -ForegroundColor Yellow
}

# 2. Python backend
if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) { python -m venv "$Root\.venv" }
& "$Root\.venv\Scripts\python.exe" -m pip install -r "$Root\backend\requirements.txt"
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

# 3. Node gateway + frontend
foreach ($dir in "gateway", "frontend") {
    Push-Location "$Root\$dir"
    npm install
    if ($LASTEXITCODE -ne 0) { Pop-Location; throw "npm install failed in $dir" }
    Pop-Location
}
# npm mới có thể chặn postinstall; chạy bản vá QR của zca-js thủ công.
node "$Root\gateway\scripts\patch-zca-qr.js"

Write-Host "Setup done." -ForegroundColor Green
