# Starts ACE Assistant. Gets the latest code first (update.ps1), and installs/builds only when the code changed.
#   -Open     open the app in the browser (the desktop shortcut uses this)
#   -Rebuild  install and build even when nothing changed
#   -PrepareOnly  update and build, then stop without starting (used by the desktop launcher, backend\launcher.py)
param([switch]$Open, [switch]$Rebuild, [switch]$PrepareOnly)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# Already running (e.g. the shortcut was clicked twice): just show it.
if (-not $PrepareOnly -and (Test-Path 'runtime\port.json')) {
    try {
        $port = (Get-Content 'runtime\port.json' -Raw | ConvertFrom-Json).port
        Invoke-WebRequest "http://127.0.0.1:$port/health" -UseBasicParsing -TimeoutSec 3 | Out-Null
        Write-Host "ACE Assistant is already running on http://127.0.0.1:$port"
        if ($Open) { Start-Process "http://127.0.0.1:$port" }
        exit 0
    } catch { }
}

try { & (Join-Path $PSScriptRoot 'update.ps1') } catch { Write-Host "[update] skipped: $_" }

$git = [bool](Get-Command git -ErrorAction SilentlyContinue) -and (Test-Path '.git')
$head = if ($git) { git rev-parse HEAD } else { '' }
$dirty = if ($git) { git status --porcelain } else { 'unknown' }
$stamp = 'runtime\built.txt'
$built = $head -and -not $dirty -and (Test-Path $stamp) -and ((Get-Content $stamp -Raw).Trim() -eq $head) -and
    (Test-Path '.venv\Scripts\python.exe') -and (Test-Path 'frontend\dist\index.html')

if ($Rebuild -or -not $built) {
    if (-not (Test-Path '.venv\Scripts\python.exe')) { python -m venv .venv }
    & '.\.venv\Scripts\python.exe' -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
    & '.\.venv\Scripts\python.exe' -m playwright install chromium
    if ($LASTEXITCODE -ne 0) { throw 'Chromium installation failed.' }
    Push-Location frontend
    try {
        npm ci
        if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    } finally { Pop-Location }
    # Reconnect installed AI helpers (Claude Code, Codex, Antigravity) to this copy of the app.
    # ACE_SKIP_AGENT_SETUP=1 skips it, so a test copy never takes the helpers away from the real one.
    if (-not $env:ACE_SKIP_AGENT_SETUP) {
        try { & (Join-Path $PSScriptRoot 'setup_agents.ps1') } catch { Write-Host "AI helper setup skipped: $_" }
    }
    Set-Location $PSScriptRoot
    New-Item -ItemType Directory -Force 'runtime' | Out-Null
    if ($head -and -not $dirty) { Set-Content $stamp $head -Encoding ascii }
}

if ($PrepareOnly) { exit 0 }
Write-Host 'Starting ACE Timesheet Assistant...'
$runArgs = @('-m', 'backend.run')
if ($Open) { $runArgs += '--open' }
& '.\.venv\Scripts\python.exe' @runArgs
