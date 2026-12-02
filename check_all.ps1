param(
  [switch]$MutateTest
)

$ErrorActionPreference = "Continue"
$ApiUrl   = "http://127.0.0.1:8000"
$UiUrl    = "http://127.0.0.1:3000"
$TenantId = "11111111-1111-4111-8111-111111111111"
$ReaderId = "55555555-5555-4555-8555-555555555501"
$Headers  = @{ "X-Tenant-Id" = $TenantId; "Content-Type" = "application/json" }

function Pass($msg) { Write-Host "[PASS] $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "[WARN] $msg" -ForegroundColor Yellow }
function Fail($msg) { Write-Host "[FAIL] $msg" -ForegroundColor Red }

Write-Host "=== 1. PROJECT & GIT CHECK ===" -ForegroundColor Cyan
$requiredFiles = @("index.html", "README.md", "start.ps1", "check_all.ps1", "backend")
foreach ($f in $requiredFiles) {
  if (Test-Path $f) { Pass "Found: $f" } else { Fail "Missing: $f" }
}

if (Test-Path ".git") {
  $branch = (git rev-parse --abbrev-ref HEAD 2>$null).Trim()
  $dirty  = git status --porcelain 2>$null
  Pass "Git branch: $branch"
  if ($dirty) {
    Warn "Uncommitted changes detected:"
    $dirty | ForEach-Object { Write-Host "       $_" -ForegroundColor Yellow }
  } else {
    Pass "Git working tree is clean"
  }
} else {
  Warn "Not a git repository"
}

Write-Host "`n=== 2. PORTS & SERVERS CHECK ===" -ForegroundColor Cyan
foreach ($port in @(8000, 3000)) {
  $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
  if ($conn) {
    Pass "Port $port is listening (PID(s): $($conn.OwningProcess -join ', '))"
  } else {
    Fail "Port $port is NOT listening"
  }
}

try {
  $uiResp = Invoke-WebRequest -Uri $UiUrl -UseBasicParsing -TimeoutSec 4
  if ($uiResp.StatusCode -eq 200 -and $uiResp.Content -match "NEXUS RFID INTELLIGENCE") {
    Pass "Frontend served properly at $UiUrl (HTTP 200)"
  } else {
    Warn "Frontend responded with HTTP $($uiResp.StatusCode) but unexpected content"
  }
} catch {
  Fail "Frontend unreachable at $UiUrl -> $($_.Exception.Message)"
}

Write-Host "`n=== 3. BACKEND API ENDPOINTS CHECK ===" -ForegroundColor Cyan
$sessionsData = $null
$endpoints = @(
  @{ Method = "GET"; Path = "/health";             Auth = $false },
  @{ Method = "GET"; Path = "/items";              Auth = $true  },
  @{ Method = "GET"; Path = "/alerts";             Auth = $true  },
  @{ Method = "GET"; Path = "/inventory/sessions"; Auth = $true  },
  @{ Method = "GET"; Path = "/audit-logs";         Auth = $true  }
)

foreach ($ep in $endpoints) {
  $url = "$ApiUrl$($ep.Path)"
  $reqHeaders = if ($ep.Auth) { $Headers } else { @{} }
  try {
    $resp = Invoke-WebRequest -Uri $url -Method $ep.Method -Headers $reqHeaders -UseBasicParsing -TimeoutSec 5
    $code = $resp.StatusCode
    $json = $null
    try { $json = $resp.Content | ConvertFrom-Json } catch {}
    if ($ep.Path -eq "/inventory/sessions" -and $json) { $sessionsData = $json }
    $countInfo = ""
    if ($json -is [System.Array]) { $countInfo = " (items: $($json.Count))" }
    Pass "$($ep.Method) $($ep.Path) -> HTTP $code$countInfo"
  } catch {
    $statusCode = $_.Exception.Response.StatusCode.value__
    if ($statusCode) {
      Warn "$($ep.Method) $($ep.Path) -> HTTP $statusCode"
    } else {
      Fail "$($ep.Method) $($ep.Path) -> Connection failed ($($_.Exception.Message))"
    }
  }
}

if ($MutateTest) {
  Write-Host "`n=== 4. WRITE / MUTATION SMOKE TEST (-MutateTest) ===" -ForegroundColor Cyan
  $testEpc = "E28011606000020" + (Get-Random -Minimum 100 -Maximum 999)
  $readBody = @{
    epc          = $testEpc
    reader_id    = $ReaderId
    antenna_port = 1
    rssi         = -50
  } | ConvertTo-Json

  try {
    $rResp = Invoke-WebRequest -Uri "$ApiUrl/reads" -Method POST -Headers $Headers -Body $readBody -UseBasicParsing -TimeoutSec 5
    Pass "POST /reads ($testEpc) -> HTTP $($rResp.StatusCode)"
  } catch {
    Fail "POST /reads failed -> $($_.Exception.Message)"
  }

  $sampleSession = if ($sessionsData -is [System.Array] -and $sessionsData.Count -gt 0) { $sessionsData[0] } else { $null }
  $warehouseId = if ($sampleSession -and $sampleSession.warehouse_id) { $sampleSession.warehouse_id } else { "22222222-2222-4222-8222-222222222201" }
  $zoneId      = if ($sampleSession -and $sampleSession.zone_id)      { $sampleSession.zone_id }      else { "33333333-3333-4333-8333-333333333301" }
  $startedBy   = if ($sampleSession -and $sampleSession.started_by)   { $sampleSession.started_by }   else { "44444444-4444-4444-8444-444444444401" }

  $sessBody = @{
    warehouse_id   = $warehouseId
    zone_id        = $zoneId
    started_by     = $startedBy
    expected_count = 10
  } | ConvertTo-Json

  try {
    $sResp = Invoke-WebRequest -Uri "$ApiUrl/inventory/sessions" -Method POST -Headers $Headers -Body $sessBody -UseBasicParsing -TimeoutSec 5
    Pass "POST /inventory/sessions -> HTTP $($sResp.StatusCode)"
  } catch {
    $sc = $_.Exception.Response.StatusCode.value__
    Warn "POST /inventory/sessions -> HTTP $sc"
  }
}

Write-Host "`n=== DONE ===" -ForegroundColor Cyan