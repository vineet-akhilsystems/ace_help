# Checks Setup's helpers in setup\run-step.ps1 on Windows PowerShell 5.1 (run by .github/workflows/windows.yml).
# Loads only the functions from -Script (default: the one next to this file) and calls them the way the steps do.
# Exit 0 when every check passes, 1 on the first failure. Usage: powershell -File setup\test-run-step.ps1 [-Script x]
param([string]$Script = (Join-Path $PSScriptRoot 'run-step.ps1'))
$ErrorActionPreference = 'Stop'

$ast = [System.Management.Automation.Language.Parser]::ParseFile($Script, [ref]$null, [ref]$null)
$functions = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)
foreach ($f in $functions) { . ([scriptblock]::Create($f.Extent.Text)) }

function Check($name, $ok, $detail = '') {
    if ($ok) { Write-Host "PASS $name" } else { Write-Host "FAIL $name $detail"; exit 1 }
}

# 1. The words of the Git install (winget's -e and --silent) reach the program unchanged. This is what failed on
#    ASPL249 on 2026-12-08: "-e" was taken as Invoke-Native's own -Exe, so PowerShell tried to run "--silent".
#    Written out literally (not splatted), exactly like the call in run-step.ps1.
$expected = 'install --id Git.Git -e --exact --silent --accept-package-agreements -C -Step -1'
try { $out = Invoke-Native cmd.exe /c echo install --id Git.Git -e --exact --silent --accept-package-agreements -C -Step -1 }
catch { $out = "threw: $_" }
Check 'program switches are passed through' ((($out | Select-Object -Last 1) -as [string]).Trim() -eq $expected) "got: $out"

# 2. A failing program throws (Setup turns that into its error message).
$threw = $false
try { Invoke-Native cmd.exe /c exit 3 | Out-Null } catch { $threw = $true }
Check 'a failing program throws' $threw

# 3. git with -C, as the download step uses it.
$repo = Join-Path ([IO.Path]::GetTempPath()) ("ace-setup-test-" + [guid]::NewGuid())
New-Item -ItemType Directory $repo | Out-Null
try {
    Invoke-Git -C $repo init --quiet
    $inside = Invoke-Native git -C $repo rev-parse --is-inside-work-tree
    Check 'git -C works through Invoke-Git and Invoke-Native' ((($inside | Select-Object -Last 1) -as [string]).Trim() -eq 'true') "got: $inside"
} finally {
    Remove-Item -Recurse -Force $repo -ErrorAction SilentlyContinue
}

# 4. A program with no arguments at all.
try { $out = Invoke-Native hostname.exe } catch { $out = $null }
Check 'a program without arguments runs' ([bool]$out)

Write-Host 'All Setup helper checks passed.'
exit 0
