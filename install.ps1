# One-time setup of ACE Assistant on a new PC; safe to run again.
# ACE Assistant Setup.exe runs it one step at a time (-Step prereqs|build|agents|shortcuts) so its window can say what
# is happening; "setup\Install ACE Assistant.cmd" runs every step (-Step all, the default).
# Installs what the app needs (Python 3.11, Node.js, Google Chrome) with winget, builds the app, connects the AI
# helpers that are installed, adds an "ACE Assistant" desktop and Start menu shortcut and an hourly update task.
param([ValidateSet('all', 'prereqs', 'build', 'agents', 'shortcuts', 'open')][string]$Step = 'all')
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Update-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    $npm = Join-Path $env:APPDATA 'npm'
    if (Test-Path $npm) { $env:Path += ";$npm" }
}
function Install-Package($id, $label) {
    Write-Host "Installing $label (this can take a few minutes)..."
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'  # winget's progress goes to stderr
    try { winget install --id $id -e --silent --accept-package-agreements --accept-source-agreements 2>&1 | Out-Host }
    finally { $ErrorActionPreference = $previous }
    Update-Path
}
Update-Path

function Step-Prereqs {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw 'This PC is missing "App Installer" (winget). Install it from the Microsoft Store, then run Setup again.'
    }
    # Python 3.11 (the version the app is tested with), through the py launcher so another Python on the PC is not used.
    $hasPython = $false
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try { py -3.11 -c "pass" 2>$null; $hasPython = $LASTEXITCODE -eq 0 } catch { $hasPython = $false }
    }
    if (-not $hasPython) { Install-Package 'Python.Python.3.11' 'Python 3.11' }
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Install-Package 'OpenJS.NodeJS.LTS' 'Node.js' }
    $chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
                "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ }
    if (-not $chrome) { Install-Package 'Google.Chrome' 'Google Chrome' }
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw 'Python 3.11 could not be installed.' }
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) { throw 'Node.js could not be installed.' }
}

function Step-Build {
    if (-not (Test-Path '.venv\Scripts\python.exe')) {
        Write-Host 'Preparing the app...'
        py -3.11 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
    }
    # First install and build here, where the user can see the progress (later updates show a small window instead).
    & (Join-Path $PSScriptRoot 'start.ps1') -PrepareOnly
    if ($LASTEXITCODE -ne 0) { throw 'The app could not be built.' }
    Set-Location $PSScriptRoot
}

function Step-Agents {
    # Connects every AI helper already installed (Claude Code, Codex, Antigravity). Helpers installed later are
    # connected from the app (welcome step "AI helper" or Settings). Never fatal: the app works without one.
    # ACE_SKIP_AGENT_SETUP=1 (tests on a developer PC) keeps the AI helpers pointed at the developer's own copy.
    if ($env:ACE_SKIP_AGENT_SETUP) { Write-Host 'Connecting AI helpers skipped (ACE_SKIP_AGENT_SETUP).'; return }
    try { & (Join-Path $PSScriptRoot 'setup_agents.ps1') } catch { Write-Host "AI helpers not connected yet: $_" }
}

function Step-Shortcuts {
    # "ACE Assistant" on the desktop and in the Start menu: no console window, the app's own icon, and an icon by the
    # clock (Open / Quit) while it runs.
    $shell = New-Object -ComObject WScript.Shell
    $startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) 'ACE Assistant.lnk'
    foreach ($path in @((Join-Path ([Environment]::GetFolderPath('Desktop')) 'ACE Assistant.lnk'), $startMenu)) {
        $link = $shell.CreateShortcut($path)
        $link.TargetPath = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
        $link.Arguments = '-m backend.launcher'
        $link.WorkingDirectory = $PSScriptRoot
        $link.IconLocation = (Join-Path $PSScriptRoot 'assets\ace.ico') + ',0'
        $link.Description = 'Draft and fill your ACE timesheet'
        $link.Save()
    }
    # Hourly update check. It never changes .env or runtime\, and waits while the app is running.
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSScriptRoot\update.ps1`""
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Hours 1)
    $options = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName 'ACE Assistant update' -Action $action -Trigger $trigger -Settings $options `
        -Description 'Gets the latest ACE Assistant code. Your settings are not changed.' -Force | Out-Null
}

function Step-Open {
    Start-Process -FilePath (Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe') -ArgumentList '-m', 'backend.launcher' `
        -WorkingDirectory $PSScriptRoot
}

switch ($Step) {
    'prereqs'   { Step-Prereqs }
    'build'     { Step-Build }
    'agents'    { Step-Agents }
    'shortcuts' { Step-Shortcuts }
    'open'      { Step-Open }
    'all' {
        Step-Prereqs; Step-Build; Step-Agents; Step-Shortcuts
        Write-Host ''
        Write-Host 'ACE Assistant is installed. It opens in your browser now; the welcome page sets it up in four short steps.'
        Write-Host 'Next time, double-click "ACE Assistant" on your desktop or in the Start menu.'
        Step-Open
    }
}
