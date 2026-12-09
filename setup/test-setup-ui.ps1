# Starts the built "ACE Assistant Setup.exe" on a test Windows PC (run by .github/workflows/windows.yml), finds Ace on
# the installing page, moves the mouse left and right of him, over him, clicks him, then leaves the mouse still, and
# takes a picture of him after each. Fails when his picture does not change with the mouse. Pictures: artifact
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
function Shot([System.Drawing.Rectangle]$area, [string]$name) {
    $bitmap = Grab $area
    $file = Join-Path $Out "$name.png"
    $bitmap.Save($file, [System.Drawing.Imaging.ImageFormat]::Png)
    $bitmap.Dispose()
    (Get-FileHash $file).Hash
}

$setupProcess = Start-Process -FilePath $Setup -ArgumentList '/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -PassThru
$failed = @()
try {
    Start-Sleep -Seconds 10  # past the internet check, into the first steps
    $wizard = Get-Process | Where-Object { $_.MainWindowTitle -like '*ACE Assistant*' } | Select-Object -First 1
    if (-not $wizard) { Write-Host 'The Setup window was not found.'; exit 1 }
    $rect = New-Object Win+RECT
    [Win]::GetWindowRect($wizard.MainWindowHandle, [ref]$rect) | Out-Null
    Write-Host "Setup window: '$($wizard.MainWindowTitle)' at $($rect.Left),$($rect.Top)-$($rect.Right),$($rect.Bottom)"
    Shot $screen 'page-start' | Out-Null

    # Ace's green tile: the green pixels in the left part of the page (below the title bar, left of the checklist).
    $area = New-Object System.Drawing.Rectangle $rect.Left, ($rect.Top + 100), 240, ($rect.Bottom - $rect.Top - 160)
    $bitmap = Grab $area
    $minX, $minY, $maxX, $maxY = 9999, 9999, -1, -1
    for ($y = 0; $y -lt $bitmap.Height; $y += 2) {
        for ($x = 0; $x -lt $bitmap.Width; $x += 2) {
            $c = $bitmap.GetPixel($x, $y)
            if ($c.G -gt $c.R + 20 -and $c.G -gt $c.B + 10 -and $c.R -lt 90 -and $c.G -lt 140) {
                if ($x -lt $minX) { $minX = $x }; if ($x -gt $maxX) { $maxX = $x }
                if ($y -lt $minY) { $minY = $y }; if ($y -gt $maxY) { $maxY = $y }
            }
        }
    }
    $bitmap.Dispose()
    if ($maxX -lt 0) { Write-Host 'Ace was not found on the installing page.'; exit 1 }
    $tile = New-Object System.Drawing.Rectangle ($area.Left + $minX), ($area.Top + $minY), ($maxX - $minX), ($maxY - $minY)
    Write-Host "Ace's tile: $($tile.X),$($tile.Y) $($tile.Width)x$($tile.Height)"
    $ace = New-Object System.Drawing.Rectangle ($tile.X - 24), ($tile.Y - 30), ($tile.Width + 48), ($tile.Height + 70)
    $centerX, $centerY = [int]($tile.X + $tile.Width / 2), [int]($tile.Y + $tile.Height / 2)

    [Win]::SetCursorPos(5, $centerY) | Out-Null;                 Start-Sleep -Milliseconds 800
    $left = Shot $ace 'ace-1-mouse-left'
    [Win]::SetCursorPos($screen.Width - 5, $centerY) | Out-Null; Start-Sleep -Milliseconds 800
    $right = Shot $ace 'ace-2-mouse-right'
    [Win]::SetCursorPos($centerX, $centerY) | Out-Null;          Start-Sleep -Milliseconds 800
    $hover = Shot $ace 'ace-3-hover'
    Shot $screen 'page-hover' | Out-Null
    [Win]::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero); [Win]::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero)
    Start-Sleep -Milliseconds 250
    $click = Shot $ace 'ace-4-click'
    Shot $screen 'page-click' | Out-Null
    [Win]::SetCursorPos($screen.Width - 5, $screen.Height - 5) | Out-Null
    Start-Sleep -Seconds 11
    Shot $ace 'ace-5-still' | Out-Null
    Shot $screen 'page-still' | Out-Null

    if ($left -eq $right) { $failed += 'his eyes did not follow the mouse from left to right' }
    if ($hover -eq $right) { $failed += 'nothing changed when the mouse was over him' }
    if ($click -eq $hover) { $failed += 'nothing changed when he was clicked' }
} finally {
    & taskkill.exe /PID $setupProcess.Id /T /F | Out-Null
}
if ($failed) { $failed | ForEach-Object { Write-Host "Ace: $_" }; exit 1 }
Write-Host 'Ace reacted to the mouse, hover and click.'
exit 0
