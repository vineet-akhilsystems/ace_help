# Starts the built "ACE Assistant Setup.exe" on a test Windows PC (run by .github/workflows/windows.yml), takes
# screenshots of the installing page while the steps run, then stops Setup. Screenshots: artifact setup-screenshots.
# Passes only when the picture of Ace itself changes between screenshots (the progress bar moving does not count).
# Never run this on a real PC: it starts a real install into %USERPROFILE%\ace_portal_automation.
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
}
'@
New-Item -ItemType Directory -Force $Out | Out-Null

function Shot([System.Drawing.Rectangle]$area, [string]$file) {
    $bitmap = New-Object System.Drawing.Bitmap $area.Width, $area.Height
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.CopyFromScreen($area.Location, [System.Drawing.Point]::Empty, $area.Size)
    $bitmap.Save($file, [System.Drawing.Imaging.ImageFormat]::Png)
    $graphics.Dispose(); $bitmap.Dispose()
    (Get-FileHash $file).Hash
}

$setupProcess = Start-Process -FilePath $Setup -ArgumentList '/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -PassThru
$hashes = @()
try {
    Start-Sleep -Seconds 10  # past the internet check, into the first steps
    $wizard = Get-Process | Where-Object { $_.MainWindowTitle -like '*ACE Assistant*' } | Select-Object -First 1
    if (-not $wizard) { Write-Host 'The Setup window was not found.'; exit 1 }
    Write-Host "Setup window: $($wizard.ProcessName) '$($wizard.MainWindowTitle)'"
    $rect = New-Object Win+RECT
    [Win]::GetWindowRect($wizard.MainWindowHandle, [ref]$rect) | Out-Null
    $width, $height = ($rect.Right - $rect.Left), ($rect.Bottom - $rect.Top)
    # Where Ace stands: the left part of the page under the progress bar (not the bar, not the message).
    $ace = New-Object System.Drawing.Rectangle ($rect.Left + [int]($width * 0.05)), ($rect.Top + [int]($height * 0.40)),
        ([int]($width * 0.33)), ([int]($height * 0.45))
    $screen = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    for ($i = 0; $i -lt 8; $i++) {
        Shot $screen (Join-Path $Out ("shot{0}.png" -f $i)) | Out-Null
        $hashes += Shot $ace (Join-Path $Out ("ace{0}.png" -f $i))
        Start-Sleep -Milliseconds 300
    }
} finally {
    & taskkill.exe /PID $setupProcess.Id /T /F | Out-Null
}
$distinct = @($hashes | Select-Object -Unique).Count
Write-Host "Different pictures of Ace: $distinct of $($hashes.Count)"
if ($distinct -lt 3) { Write-Host 'Ace did not dance: his picture hardly changed between screenshots.'; exit 1 }
exit 0
