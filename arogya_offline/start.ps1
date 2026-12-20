# One-Command Setup & Launcher for Arogya Offline v1 + R2-R5 + NFR
param(
    [switch]$LanMode = $true,
    [switch]$WithTunnel = $true,
    [switch]$NoBrowser = $false,
    [switch]$RunTests = $false
)

$ErrorActionPreference = "Stop"
$RootDir = $PSScriptRoot
Set-Location $RootDir

$PyExe = "c:\chatbot\venv\Scripts\python.exe"
if (-not (Test-Path $PyExe)) {
    $PyExe = "python"
}

$EnvFile = Join-Path $RootDir ".env"
$EnvExample = Join-Path $RootDir ".env.example"
if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "[+] Created .env from .env.example" -ForegroundColor Yellow
}

if ($RunTests) {
    Write-Host "[*] Running NFR automated tests + coverage check (>= 60%)..." -ForegroundColor Cyan
    & $PyExe -m pytest --cov=app --cov-report=term-missing --cov-fail-under=60 --basetemp="c:\chatbot\.pytest_tmp" -v --tb=short
    $rc = $LASTEXITCODE
    Remove-Item -Recurse -Force "c:\chatbot\.pytest_tmp" -ErrorAction SilentlyContinue
    exit $rc
}

$env:AROGYA_LAN_MODE = $(if ($LanMode) { "1" } else { "0" })
$env:AROGYA_NO_BROWSER = $(if ($NoBrowser) { "1" } else { "0" })

if ($WithTunnel) {
    $cfLocal = Join-Path $RootDir "tools\cloudflared.exe"
    $cfBin = Join-Path $RootDir "bin\cloudflared.exe"
    $cfCmd = Get-Command cloudflared -ErrorAction SilentlyContinue
    $cfExe = if (Test-Path $cfLocal) { $cfLocal } elseif (Test-Path $cfBin) { $cfBin } elseif ($cfCmd) { $cfCmd.Source } else { $null }
    if ($cfExe) {
        Write-Host "[+] Starting Cloudflare Tunnel ($cfExe -> http://127.0.0.1:8010)..." -ForegroundColor Cyan
        Start-Process -FilePath $cfExe -ArgumentList "tunnel --url http://127.0.0.1:8010 --no-autoupdate" -NoNewWindow
    } else {
        Write-Host "[!] cloudflared not found in tools/, bin/, or PATH. Running LAN-only mode." -ForegroundColor Yellow
    }
}

Write-Host "[+] Starting Arogya Server on port 8010..." -ForegroundColor Green
& $PyExe (Join-Path $RootDir "run.py")
