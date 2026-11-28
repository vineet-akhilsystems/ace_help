# Pulls the latest app code from GitHub (branch main). Personal settings are never touched: .env (your login and
# choices) and runtime\ (saved logins, drafts, logs) are not part of the code, and git never changes them.
# Skips quietly, leaving everything as it is, when: git is missing, this copy is not on main, a code file was edited
# on this PC, GitHub cannot be reached, or the app is running (the update then waits for the next start; the desktop
# launcher, backend\launcher.py, restarts itself for it once the app is idle).
# Run by start.ps1 on every start and, on PCs set up with install.ps1, every hour by the "ACE Assistant update" task.
$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot
$log = Join-Path $PSScriptRoot 'runtime\update.log'
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
function Note($text) {
    Add-Content -Path $log -Value ('{0:yyyy-MM-dd HH:mm}  {1}' -f (Get-Date), $text) -Encoding utf8
    Write-Host "[update] $text"
}

if (-not (Get-Command git -ErrorAction SilentlyContinue) -or -not (Test-Path '.git')) { Note 'skipped: git is not set up'; exit 0 }
$branch = git rev-parse --abbrev-ref HEAD
if ($branch -ne 'main') { Write-Host "[update] skipped: on branch $branch, not main"; exit 0 }
if (git status --porcelain --untracked-files=no) { Note 'skipped: app files were changed on this PC'; exit 0 }

# Never swap the code under a running app (it would mix old and new parts).
if (Test-Path 'runtime\port.json') {
    try {
        $port = (Get-Content 'runtime\port.json' -Raw | ConvertFrom-Json).port
        Invoke-WebRequest "http://127.0.0.1:$port/health" -UseBasicParsing -TimeoutSec 3 | Out-Null
        Write-Host '[update] skipped: the app is running; the update is applied the next time it starts'
        exit 0
    } catch { }
}

git fetch --quiet origin main 2>$null
if ($LASTEXITCODE -ne 0) { Note 'skipped: could not reach GitHub'; exit 0 }
$before = git rev-parse HEAD
if ($before -eq (git rev-parse origin/main)) { exit 0 }
git merge --ff-only --quiet origin/main 2>$null
if ($LASTEXITCODE -ne 0) { Note 'skipped: this copy has its own commits, so it is not overwritten'; exit 0 }
Note ('updated {0} -> {1}' -f $before.Substring(0, 7), (git rev-parse --short HEAD))
