@echo off
rem Double-click to install (or repair) ACE Assistant on this PC. Send this one file to a new user.
rem It downloads the app into %USERPROFILE%\ace_portal_automation and runs install.ps1 from there.
setlocal
set "REPO=https://github.com/vineet-akhilsystems/ace_help.git"
set "DEST=%USERPROFILE%\ace_portal_automation"
echo Setting up ACE Assistant in "%DEST%" ...
echo.

where git >nul 2>nul
if errorlevel 1 (
  echo Installing Git...
  winget install --id Git.Git -e --silent --accept-package-agreements --accept-source-agreements
  set "PATH=%PATH%;%ProgramFiles%\Git\cmd"
)
where git >nul 2>nul
if errorlevel 1 goto failed

if not exist "%DEST%\.git" (
  git clone --branch main "%REPO%" "%DEST%"
  if errorlevel 1 goto failed
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%DEST%\install.ps1"
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo Setup did not finish. Please send a screenshot of this window to the person who gave you this file.
pause
exit /b 1
