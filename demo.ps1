# Start VoiceOps for a demo: control plane on :8000 and the voice worker.
#
#   .\demo.ps1            start both (default)
#   .\demo.ps1 stop       stop both
#   .\demo.ps1 status     is it up?
#   .\demo.ps1 logs       follow the worker log
#
# Both processes run hidden in the background and keep running after this window closes.
# The worker runs under its supervisor, which restarts it if the network drops mid-demo.

#   .\demo.ps1 stop -Force   stop now, even with a call in progress
#
# Stopping (and restarting) waits for calls in progress, up to 5 minutes: a restart on 2026-09-25 cut
# into a caller's conversation and LiveKit handed it to the new worker, which greeted them again.

param([ValidateSet("start", "stop", "status", "logs")][string]$Action = "start", [switch]$Force)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Api = Join-Path $Root "apps\api"
$Runtime = Join-Path $Root "apps\runtime"
$Run = Join-Path $Root ".run"                       # pids and API logs live here (gitignored)
$null = New-Item -ItemType Directory -Force -Path $Run

function Get-Pid($name) {
    $f = Join-Path $Run "$name.pid"
    if (-not (Test-Path $f)) { return $null }
    $id = (Get-Content $f -ErrorAction SilentlyContinue | Select-Object -First 1)
    if (-not $id) { return $null }
    if (Get-Process -Id $id -ErrorAction SilentlyContinue) { return [int]$id }
    return $null
}

function Stop-Tree($name) {
    $id = Get-Pid $name
    # /T because the worker supervisor has a child worker; Stop-Process would orphan it.
    if ($id) {
        & taskkill /PID $id /T /F 2>&1 | Out-Null
        $global:LASTEXITCODE = 0        # a pid that already died is not this script's failure
        "  stopped $name (pid $id)"
    }
    else { "  $name was not running" }
    Remove-Item (Join-Path $Run "$name.pid") -ErrorAction SilentlyContinue
}

function Test-Api {
    try { (Invoke-WebRequest "http://127.0.0.1:8000/health" -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 }
    catch { $false }
}

function Get-LiveCalls {
    $py = Join-Path $Api ".venv\Scripts\python.exe"
    if (-not (Test-Path $py)) { return 0 }
    try { return [int](& $py (Join-Path $Api "scripts\live_calls.py") 2>$null) } catch { return 0 }
}

function Wait-LiveCalls([int]$MaxSeconds = 300) {
    # Never cut into a caller's conversation: let calls in progress finish first (demo calls end
    # within 5 minutes by design). -Force skips the wait.
    if ($Force -or -not (Get-Pid "worker")) { return }
    $waited = 0
    while ($waited -lt $MaxSeconds) {
        $live = Get-LiveCalls
        if ($live -le 0) { return }
        if ($waited -eq 0) { "  waiting for $live call(s) in progress to finish (up to $MaxSeconds s; -Force to skip)..." }
        Start-Sleep -Seconds 5
        $waited += 5
    }
    "  calls still in progress after $MaxSeconds s; stopping anyway"
}

if ($Action -eq "stop") {
    "Stopping VoiceOps..."
    Wait-LiveCalls
    Stop-Tree "worker"
    Stop-Tree "api"
    return
}

if ($Action -eq "logs") {
    Get-Content (Join-Path $Runtime "logs\worker.log") -Tail 40 -Wait
    return
}

if ($Action -eq "status") {
    $api = Get-Pid "api"; $worker = Get-Pid "worker"
    "control plane : " + $(if (Test-Api) { "up (pid $api)" } else { "DOWN" })
    "voice worker  : " + $(if ($worker) { "up (pid $worker)" } else { "DOWN" })
    return
}

# ---- start ------------------------------------------------------------------------------
"Starting VoiceOps for a demo..."
Wait-LiveCalls
Stop-Tree "worker" | Out-Null
Stop-Tree "api" | Out-Null

$env:APP_DATABASE_URL = "sqlite:///" + ($Api -replace '\\', '/') + "/voiceops_dev.db"
$env:APP_ENVIRONMENT = "local"
$env:PYTHONIOENCODING = "utf-8"

"  migrating the database..."
# From apps\api, where alembic.ini is. Run from the repo root it found no config and, with its
# output discarded, the launcher said "migrating" while migrating nothing (0017 found unapplied
# on 2026-09-25). A failed migration now stops the launch instead of starting on an old schema.
$migration = Start-Process -FilePath (Join-Path $Api ".venv\Scripts\python.exe") `
    -ArgumentList "-m", "alembic", "upgrade", "head" -WorkingDirectory $Api -Wait -PassThru -NoNewWindow `
    -RedirectStandardOutput (Join-Path $Run "migrate.out.log") -RedirectStandardError (Join-Path $Run "migrate.err.log")
if ($migration.ExitCode -ne 0) {
    "  database migration FAILED (exit $($migration.ExitCode)); nothing was started:"
    Get-Content (Join-Path $Run "migrate.err.log") -Tail 12 | ForEach-Object { "    $_" }
    exit 1
}

"  starting the control plane..."
$api = Start-Process -FilePath (Join-Path $Api ".venv\Scripts\python.exe") `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--port", "8000" -WorkingDirectory $Api `
    -RedirectStandardOutput (Join-Path $Run "api.out.log") -RedirectStandardError (Join-Path $Run "api.err.log") `
    -PassThru -WindowStyle Hidden
$api.Id | Set-Content (Join-Path $Run "api.pid")

$ok = $false
for ($i = 0; $i -lt 40; $i++) {
    if (Test-Api) { $ok = $true; break }
    if ($api.HasExited) { break }
    Start-Sleep -Seconds 1
}
if (-not $ok) {
    "  control plane FAILED to start:"
    Get-Content (Join-Path $Run "api.err.log") -Tail 20
    return
}

"  starting the voice worker..."
$worker = Start-Process -FilePath (Join-Path $Runtime ".venv\Scripts\python.exe") `
    -ArgumentList "scripts\run_worker.py", "dev" -WorkingDirectory $Runtime -PassThru -WindowStyle Hidden
$worker.Id | Set-Content (Join-Path $Run "worker.pid")

# The worker is only ready once LiveKit has accepted its registration; before that a demo call
# waits with "your agent is joining".
$log = Join-Path $Runtime "logs\worker.log"
$since = if (Test-Path $log) { (Get-Item $log).Length } else { 0 }
$registered = $false
for ($i = 0; $i -lt 45; $i++) {
    Start-Sleep -Seconds 1
    if (-not (Test-Path $log)) { continue }
    $tail = Get-Content $log -Tail 30 -ErrorAction SilentlyContinue
    if ($tail -match "registered worker") { $registered = $true; break }
    if ($worker.HasExited) { break }
}

""
if ($registered) {
    "  READY"
    "  Console : http://127.0.0.1:8000/app/"
    "  Login   : owner@apexdental.example.com / demodemo123"
    "  Demo    : the 'Try it' view (#/demo) places a browser call"
    ""
    "  api pid $($api.Id), worker pid $($worker.Id).  Stop with:  .\demo.ps1 stop"
    exit 0
}
else {
    "  The worker did not register within 45s. Last lines:"
    Get-Content $log -Tail 15 -ErrorAction SilentlyContinue
    exit 1
}
