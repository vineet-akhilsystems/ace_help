# Runs one step of ACE Assistant Setup.exe (packaged into the .exe; the app's own steps come from install.ps1 in the
# downloaded app, so Setup always runs the latest steps). Everything goes to install.log; a failure leaves a plain
# message in error.txt, which makes the later steps skip and the Setup window show it.
param([Parameter(Mandatory)][ValidateSet('git', 'download', 'prereqs', 'build', 'agents', 'shortcuts')][string]$Step,
      [string]$Dest = (Join-Path $env:USERPROFILE 'ace_portal_automation'),  # another folder only for testing
      [string]$State = (Join-Path $env:LOCALAPPDATA 'ACE Assistant Setup'))
$ErrorActionPreference = 'Stop'
$state = $State
$log = Join-Path $state 'install.log'
$errorFile = Join-Path $state 'error.txt'
$repo = 'https://github.com/vineet-akhilsystems/ace_help.git'
$dest = $Dest
$labels = @{ git = 'checking for Git'; download = 'downloading ACE Assistant'; prereqs = 'installing Python, Node.js and Chrome'
             build = 'preparing the app'; agents = 'connecting the AI helpers'; shortcuts = 'adding the shortcuts' }
New-Item -ItemType Directory -Force $state | Out-Null
if (Test-Path $errorFile) { exit 0 }  # an earlier step failed: Setup shows that message

function Update-Path {
    # Setup started before anything was installed, so read PATH again for every step.
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    foreach ($extra in @("$env:ProgramFiles\Git\cmd", (Join-Path $env:APPDATA 'npm'))) { if (Test-Path $extra) { $env:Path += ";$extra" } }
}
function Test-Online {
    try { Invoke-WebRequest -Uri 'https://github.com' -Method Head -UseBasicParsing -TimeoutSec 8 | Out-Null; $true } catch { $false }
}
function Invoke-Native {
    # Programs like git write normal progress to stderr; Windows PowerShell would treat that as an error, so only the
    # exit code decides. Returns everything the program printed.
    # No param() block on purpose: with one, PowerShell binds a program's own switches to it by prefix (winget's `-e`
    # became -Exe, so Setup tried to run "--silent"). $args passes every word to the program untouched.
    $Exe, $Arguments = $args
    $Arguments = @($Arguments | Where-Object { $null -ne $_ })
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $out = & $Exe @Arguments 2>&1 | ForEach-Object { "$_" } } finally { $ErrorActionPreference = $previous }
    $out | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Exe $($Arguments[0]) failed: $(($out | Select-Object -Last 15) -join [Environment]::NewLine)" }
    $out
}
function Invoke-Git {  # no param() block, for the same reason as Invoke-Native (git -C ...)
    $env:GIT_TERMINAL_PROMPT = '0'
    Invoke-Native git @args | Out-Null
}

Start-Transcript -Path $log -Append | Out-Null
Write-Host "=== $(Get-Date -Format s) step $Step ==="
try {
    Update-Path
    switch ($Step) {
        'git' {
            if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
                if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
                    throw 'This PC is missing "App Installer" (winget). Install it from the Microsoft Store, then run Setup again.'
                }
                try { Invoke-Native winget install --id Git.Git --exact --silent --accept-package-agreements --accept-source-agreements | Out-Null }
                catch { Write-Host "winget: $_" }  # judged below by whether git is there now
                Update-Path
            }
            if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'Git could not be installed.' }
        }
        'download' {
            # Setup may be run again over a running app (a repair): close it first so nothing is in use.
            Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object {
                $_.CommandLine -like "*$dest*" -or $_.ExecutablePath -like "$dest*" } |
                ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
            if (-not (Test-Path (Join-Path $dest '.git'))) {
                if (Test-Path $dest) { throw "The folder $dest already exists but is not ACE Assistant. Move or rename it, then run Setup again." }
                Invoke-Git clone --branch main $repo $dest
            } else {
                # Get the latest pushed version, but never throw away changes someone made in that folder.
                Invoke-Git -C $dest fetch origin main
                $dirty = Invoke-Native git -C $dest status --porcelain --untracked-files=no
                $branch = Invoke-Native git -C $dest rev-parse --abbrev-ref HEAD
                if (-not $dirty -and $branch -eq 'main') { Invoke-Git -C $dest merge --ff-only origin/main }
                else { Write-Host 'The app folder has local changes or another branch; keeping it as it is.' }
            }
            # The version Setup's last page names: 1.<commits on main> and the date of that code (as the app shows it).
            $count = (Invoke-Native git -C $dest rev-list --count HEAD | Select-Object -Last 1).Trim()
            $when = (Invoke-Native git -C $dest log -1 --format=%cd --date=format:'%d %b %Y' | Select-Object -Last 1).Trim()
            Set-Content -Path (Join-Path $state 'version.txt') -Value "1.$count ($when)" -Encoding ASCII
        }
        default {
            Invoke-Native powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dest 'install.ps1') -Step $Step | Out-Null
        }
    }
    Write-Host "=== step $Step done ==="
} catch {
    $reason = "$_"
    Write-Host "FAILED: $reason"
    $message = if (-not (Test-Online)) {
        "The internet connection dropped while $($labels[$Step]). Connect to the internet, then run Setup again; it continues where it stopped."
    } elseif ($reason -match '(This PC is missing "App Installer"[^\r\n]*|The folder [^\r\n]*already exists but is not[^\r\n]*)') {
        $Matches[1]
    } else {
        "Setup stopped while $($labels[$Step]). Run Setup again. If it stops again, send this file to the person who gave you Setup:`r`n$log"
    }
    Set-Content -Path $errorFile -Value $message -Encoding ASCII
} finally {
    Stop-Transcript | Out-Null
}
exit 0
