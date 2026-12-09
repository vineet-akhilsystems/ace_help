# Starts the built "ACE Assistant Setup.exe" on a test Windows PC (run by .github/workflows/windows.yml), finds Ace on
# the installing page, moves the mouse left and right of him, over him, clicks him, then leaves the mouse still, and
# measures him after each (pupils, lift, eye white). Fails when he does not react as designed. Pictures: artifact
# setup-screenshots. Never run this on a real PC: it starts a real install into %USERPROFILE%\ace_portal_automation.
param([string]$Setup = (Join-Path $PSScriptRoot 'ACE Assistant Setup.exe'),
      [string]$Out = (Join-Path (Get-Location) 'setup-screens'))
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing, System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class Win {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags, int dx, int dy, uint data, UIntPtr extra);
}
'@
New-Item -ItemType Directory -Force $Out | Out-Null
$screen = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds

function Grab([System.Drawing.Rectangle]$area) {
    $bitmap = New-Object System.Drawing.Bitmap $area.Width, $area.Height
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.CopyFromScreen($area.Location, [System.Drawing.Point]::Empty, $area.Size)
    $graphics.Dispose()
    $bitmap
}
function Shot([System.Drawing.Rectangle]$area, [string]$name) {  # saves a picture of the area
    $bitmap = Grab $area
    $file = Join-Path $Out "$name.png"
    $bitmap.Save($file, [System.Drawing.Imaging.ImageFormat]::Png)
    $bitmap.Dispose()
    (Get-FileHash $file).Hash
}

# Ace's green tile, searched in the left part of the page (left of the checklist, whose icons are green too).
function Test-Green($c) { $c.G -gt $c.R + 20 -and $c.G -gt $c.B + 10 -and $c.R -lt 90 -and $c.G -lt 140 }
function Find-Tile([System.Drawing.Rectangle]$area) {
    $bitmap = Grab $area
    $minX, $minY, $maxX, $maxY = 9999, 9999, -1, -1
    for ($y = 0; $y -lt $bitmap.Height; $y += 2) {
        for ($x = 0; $x -lt $bitmap.Width; $x += 2) {
            if (Test-Green ($bitmap.GetPixel($x, $y))) {
                if ($x -lt $minX) { $minX = $x }; if ($x -gt $maxX) { $maxX = $x }
                if ($y -lt $minY) { $minY = $y }; if ($y -gt $maxY) { $maxY = $y }
            }
        }
    }
    $bitmap.Dispose()
    if ($maxX -lt 0) { return $null }
    New-Object System.Drawing.Rectangle ($area.Left + $minX), ($area.Top + $minY), ($maxX - $minX), ($maxY - $minY)
}
# Measures Ace: where his tile's top is, where his pupils are, how much eye white shows. Three pictures 150 ms apart,
# keeping the one with the most eye white, so a random blink does not spoil the reading (one for a short reaction).
function Measure-Ace([System.Drawing.Rectangle]$tile, [string]$name, [int]$samples = 3) {
    $look = New-Object System.Drawing.Rectangle $tile.X, ($tile.Y - 30), $tile.Width, ($tile.Height + 40)
    $best = $null
    for ($sample = 0; $sample -lt $samples; $sample++) {
        if ($sample) { Start-Sleep -Milliseconds 150 }
        $bitmap = Grab $look
        $middle = [int]($bitmap.Width / 2)
        $top = -1
        for ($y = 0; $y -lt $bitmap.Height -and $top -lt 0; $y++) { if (Test-Green ($bitmap.GetPixel($middle, $y))) { $top = $y } }
        $dark, $sumX, $white = 0, 0, 0
        for ($y = $top + [int]($tile.Height * 0.2); $y -lt $top + [int]($tile.Height * 0.6); $y++) {
            for ($x = [int]($tile.Width * 0.15); $x -lt [int]($tile.Width * 0.85); $x++) {
                $c = $bitmap.GetPixel($x, $y)
                if ($c.R -lt 45 -and $c.G -lt 60 -and $c.B -lt 50) { $dark++; $sumX += $x }
                elseif ($c.R -gt 235 -and $c.G -gt 235 -and $c.B -gt 235) { $white++ }
            }
        }
        if (-not $best -or $white -gt $best.White) {
            $bitmap.Save((Join-Path $Out "$name.png"), [System.Drawing.Imaging.ImageFormat]::Png)
            $pupil = if ($dark) { [math]::Round($sumX / $dark, 1) } else { -1 }
            $best = [pscustomobject]@{ Top = $top; PupilX = $pupil; Dark = $dark; White = $white }
        }
        $bitmap.Dispose()
    }
    Write-Host ("{0,-18} top {1,3}  pupils x {2,6}  pupil pixels {3,4}  eye white {4,4}" -f $name, $best.Top, $best.PupilX, $best.Dark, $best.White)
    $best
}

$setupProcess = Start-Process -FilePath $Setup -ArgumentList '/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -PassThru
$failed = @()
try {
    # Wait for the installing page with Ace on it (the internet check and unpacking come first).
    $tile = $null
    for ($i = 0; $i -lt 90 -and -not $tile; $i++) {
        Start-Sleep -Seconds 1
        $wizard = Get-Process | Where-Object { $_.MainWindowTitle -like 'Setup - ACE Assistant*' } | Select-Object -First 1
        if (-not $wizard) { continue }
        $rect = New-Object Win+RECT
        [Win]::GetWindowRect($wizard.MainWindowHandle, [ref]$rect) | Out-Null
        $area = New-Object System.Drawing.Rectangle $rect.Left, ($rect.Top + 100), 220, ($rect.Bottom - $rect.Top - 160)
        $tile = Find-Tile $area
    }
    if (-not $tile) { Write-Host 'Ace did not appear on the installing page within 90 seconds.'; Shot $screen 'page-missing' | Out-Null; exit 1 }
    Start-Sleep -Seconds 1
    $tile = Find-Tile $area   # again, now that he has settled
    Write-Host "Setup window $($rect.Left),$($rect.Top)-$($rect.Right),$($rect.Bottom); Ace's tile $($tile.X),$($tile.Y) $($tile.Width)x$($tile.Height)"
    Shot $screen 'page-start' | Out-Null
    $centerX, $centerY = [int]($tile.X + $tile.Width / 2), [int]($tile.Y + $tile.Height / 2)

    [Win]::SetCursorPos(5, $centerY) | Out-Null;                 Start-Sleep -Milliseconds 900
    $left = Measure-Ace $tile 'ace-1-mouse-left'
    [Win]::SetCursorPos($screen.Width - 5, $centerY) | Out-Null; Start-Sleep -Milliseconds 900
    $right = Measure-Ace $tile 'ace-2-mouse-right'
    [Win]::SetCursorPos($centerX, $centerY) | Out-Null;          Start-Sleep -Milliseconds 900
    $hover = Measure-Ace $tile 'ace-3-hover'
    Shot $screen 'page-hover' | Out-Null
    [Win]::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds 120   # press like a person
    [Win]::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero)
    Start-Sleep -Milliseconds 250
    $click = Measure-Ace $tile 'ace-4-click' 1   # one picture: the reaction lasts under a second
    Shot $screen 'page-click' | Out-Null
    [Win]::SetCursorPos($screen.Width - 5, $screen.Height - 5) | Out-Null
    Start-Sleep -Seconds 11
    $still = Measure-Ace $tile 'ace-5-still'
    Shot $screen 'page-still' | Out-Null

    if (-not ($left.PupilX -ge 0 -and $right.PupilX -ge $left.PupilX + 3)) { $failed += 'his eyes did not follow the mouse from left to right' }
    if (-not ($hover.Top -le $right.Top - 3)) { $failed += 'he did not lift when the mouse was over him' }
    if (-not ($click.Dark -lt $hover.Dark / 3)) { $failed += 'his eyes did not change when he was clicked' }
    if (-not ($still.White -lt $left.White * 0.75)) { $failed += 'he did not get sleepy when the mouse stayed still' }
} finally {
    & taskkill.exe /PID $setupProcess.Id /T /F | Out-Null
}
if ($failed) { $failed | ForEach-Object { Write-Host "Ace: $_" }; exit 1 }
Write-Host 'Ace follows the mouse, lifts on hover, answers a click and gets sleepy when left alone.'
exit 0
