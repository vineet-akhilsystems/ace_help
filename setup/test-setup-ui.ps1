# Starts the built "ACE Assistant Setup.exe" on a test Windows PC (run by .github/workflows/windows.yml), takes
# screenshots of the installing page while the steps run, then stops Setup. The screenshots (artifact
# setup-screenshots) show whether Ace dances: the frames must not all be the same picture.
# Never run this on a real PC: it starts a real install into %USERPROFILE%\ace_portal_automation.
param([string]$Setup = (Join-Path $PSScriptRoot 'ACE Assistant Setup.exe'),
      [string]$Out = (Join-Path (Get-Location) 'setup-screens'))
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing, System.Windows.Forms
New-Item -ItemType Directory -Force $Out | Out-Null

$setupProcess = Start-Process -FilePath $Setup -ArgumentList '/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -PassThru
$bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$hashes = @()
try {
    Start-Sleep -Seconds 10  # past the internet check, into the first steps
    for ($i = 0; $i -lt 8; $i++) {
        $bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
        $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
        $graphics.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
        $file = Join-Path $Out ("shot{0}.png" -f $i)
        $bitmap.Save($file, [System.Drawing.Imaging.ImageFormat]::Png)
        $graphics.Dispose(); $bitmap.Dispose()
        $hashes += (Get-FileHash $file).Hash
        Start-Sleep -Milliseconds 300
    }
} finally {
    & taskkill.exe /PID $setupProcess.Id /T /F | Out-Null
}
$distinct = @($hashes | Select-Object -Unique).Count
Write-Host "Different screenshots: $distinct of $($hashes.Count)"
if ($distinct -lt 2) { Write-Host 'The installing page did not change between screenshots.'; exit 1 }
exit 0
