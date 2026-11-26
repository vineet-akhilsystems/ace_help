# One-time setup of ACE Assistant on a new PC (run by "setup\Install ACE Assistant.cmd"; safe to run again).
# Installs what the app needs (Python 3.11, Node.js, Google Chrome) with winget, adds an "ACE Assistant" desktop
# and Start menu shortcut, adds an hourly task that gets app updates, then opens the app on its Settings page.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Update-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Install-Package($id, $label) {
    Write-Host "Installing $label (this can take a few minutes)..."
    winget install --id $id -e --silent --accept-package-agreements --accept-source-agreements
    Update-Path
}

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw 'winget is missing. Install "App Installer" from the Microsoft Store, then run this again.'
}

# Python 3.11 (the version the app is tested with), through the py launcher so another Python on the PC is not used.
$hasPython = $false
if (Get-Command py -ErrorAction SilentlyContinue) { py -3.11 -c "pass" 2>$null; $hasPython = $LASTEXITCODE -eq 0 }
if (-not $hasPython) { Install-Package 'Python.Python.3.11' 'Python 3.11' }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Install-Package 'OpenJS.NodeJS.LTS' 'Node.js' }
$chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
            "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ }
if (-not $chrome) { Install-Package 'Google.Chrome' 'Google Chrome' }

if (-not (Test-Path '.venv\Scripts\python.exe')) {
    Write-Host 'Preparing the app...'
    py -3.11 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
}

# First install and build here, where the user can see the progress (later updates show a small window instead).
& (Join-Path $PSScriptRoot 'start.ps1') -PrepareOnly
if ($LASTEXITCODE -ne 0) { throw 'The app could not be built.' }
Set-Location $PSScriptRoot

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

Write-Host ''
Write-Host 'ACE Assistant is installed. It opens in your browser now; fill in the Settings page once.'
Write-Host 'Next time, double-click "ACE Assistant" on your desktop or in the Start menu.'
Start-Process -FilePath (Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe') -ArgumentList '-m', 'backend.launcher' `
    -WorkingDirectory $PSScriptRoot
