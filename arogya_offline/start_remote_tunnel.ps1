# Launch Cloudflare Quick Tunnel exposing the local Arogya server on port 8010 over encrypted HTTPS.
param(
    [int]$Port = 8010
)

$exe = Join-Path $PSScriptRoot "tools\cloudflared.exe"
if (-not (Test-Path $exe)) {
    Write-Error "cloudflared.exe not found at $exe"
    exit 1
}

Write-Host "[*] Starting Cloudflare Tunnel -> http://127.0.0.1:$Port ..." -ForegroundColor Cyan
& $exe tunnel --url "http://127.0.0.1:$Port" --no-autoupdate
