param(
  [switch]$StopOnly
)

$ErrorActionPreference = "Continue"
$Ports = @(8000, 3000)

Write-Host "=== Stopping services on ports 8000 & 3000 ===" -ForegroundColor Cyan
foreach ($port in $Ports) {
  $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
  if ($conns) {
    $pids = $conns.OwningProcess | Select-Object -Unique
    foreach ($pid in $pids) {
      if ($pid -and $pid -ne 0) {
        try {
          Stop-Process -Id $pid -Force -ErrorAction Stop
          Write-Host "[STOPPED] Port $port -> PID $pid" -ForegroundColor Yellow
        } catch {
          Write-Host "[WARN] Could not stop PID $pid on port $port ($($_.Exception.Message))" -ForegroundColor Red
        }
      }
    }
  } else {
    Write-Host "[IDLE] Port $port is not listening" -ForegroundColor DarkGray
  }
}

if ($StopOnly) {
  Write-Host "StopOnly flag set. Skipping restart." -ForegroundColor Cyan
  exit 0
}

Start-Sleep -Seconds 1
Write-Host "`n=== Starting NEXUS RFID INTELLIGENCE via start.ps1 ===" -ForegroundColor Cyan
if (Test-Path ".\start.ps1") {
  .\start.ps1
} else {
  Write-Host "[FAIL] start.ps1 not found" -ForegroundColor Red
  exit 1
}