# Starts Arogya Offline Server ready for LAN Wi-Fi + Cloudflare Tunnel Mobile Connections
$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
Set-Location $RootDir

$env:AROGYA_LAN_MODE = "1"
$env:AROGYA_NO_BROWSER = "0"

$cfLocal = Join-Path $RootDir "tools\cloudflared.exe"
$cfBin = Join-Path $RootDir "bin\cloudflared.exe"
$cfCmd = Get-Command cloudflared -ErrorAction SilentlyContinue
$cfExe = if (Test-Path $cfLocal) { $cfLocal } elseif (Test-Path $cfBin) { $cfBin } elseif ($cfCmd) { $cfCmd.Source } else { $null }
if ($cfExe) {
    Write-Host "[+] Cloudflare Tunnel detected -> Starting HTTPS tunnel on http://127.0.0.1:8010..." -ForegroundColor Cyan
    Start-Process -FilePath $cfExe -ArgumentList "tunnel --url http://127.0.0.1:8010 --no-autoupdate" -NoNewWindow
} else {
    Write-Host "[!] cloudflared is not installed yet." -ForegroundColor Yellow
    Write-Host "    To reach your laptop from outside home Wi-Fi (4G/5G), install Cloudflare Tunnel once:"
    Write-Host "      winget install Cloudflare.cloudflared"
    Write-Host "    Then run in a second terminal:"
    Write-Host "      cloudflared tunnel --url http://127.0.0.1:8010"
}

Write-Host "[+] Starting Arogya Laptop Server (0.0.0.0:8010)..." -ForegroundColor Green
Write-Host "    Laptop Monitor UI: http://127.0.0.1:8010/monitor"
c:\chatbot\venv\Scripts\python.exe (Join-Path $RootDir "run.py")
