; ACE Assistant Setup.exe — build with: "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" setup\ace-assistant.iss
; A small starter: it runs "Install ACE Assistant.cmd", which downloads the app from GitHub (branch main) into
; %USERPROFILE%\ace_portal_automation and runs install.ps1 (Python, Node.js, Chrome, build, desktop icon, hourly
; update task). The app then updates itself from GitHub, so this .exe only needs rebuilding when the install steps
; change, never for app code changes.

#define AppName "ACE Assistant"
#define AppDir "{%USERPROFILE}\ace_portal_automation"

[Setup]
AppId={{7C2B6E3A-4D1F-4B8E-9A61-ACE0A55157A7}
AppName={#AppName}
AppVersion=1.0
AppPublisher=Akhil Systems
AppComments=Drafts and fills your ACE timesheet and tickets from your work. Updates itself.
; The app folder is a git clone made by the installer script, so Inno Setup must not create or own it.
CreateAppDir=no
UninstallFilesDir={localappdata}\ACE Assistant Setup
UninstallDisplayName={#AppName}
UninstallDisplayIcon={localappdata}\ACE Assistant Setup\ace.ico
PrivilegesRequired=lowest
SetupIconFile=..\assets\ace.ico
WizardStyle=modern
DisableWelcomePage=no
DisableReadyPage=yes
DisableProgramGroupPage=yes
OutputDir=.
OutputBaseFilename=ACE Assistant Setup
Compression=lzma2
SolidCompression=yes

[Messages]
WelcomeLabel2=This sets up [name] on your computer.%n%nIt downloads the app and anything it needs (Python, Node.js, Google Chrome), which takes 5–10 minutes the first time. A window shows the progress.%n%nAfterwards, enter your ACE login once on the Settings page. The app keeps itself up to date.

[Files]
Source: "Install ACE Assistant.cmd"; DestDir: "{tmp}"; Flags: deleteafterinstall
Source: "..\assets\ace.ico"; DestDir: "{localappdata}\ACE Assistant Setup"

[Run]
Filename: "{cmd}"; Parameters: "/c """"{tmp}\Install ACE Assistant.cmd"""""; StatusMsg: "Installing ACE Assistant (a window shows the progress)..."; Flags: waituntilterminated

[UninstallRun]
; Stop the app, remove the hourly update task and the shortcuts. The app folder is handled below.
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$d = Join-Path $env:USERPROFILE 'ace_portal_automation'; Get-CimInstance Win32_Process -Filter \""Name like 'python%'\"" | Where-Object {{ $_.CommandLine -like ('*' + $d + '*') -or $_.ExecutablePath -like ($d + '*') } | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Unregister-ScheduledTask -TaskName 'ACE Assistant update' -Confirm:$false -ErrorAction SilentlyContinue; foreach ($p in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {{ Remove-Item (Join-Path $p 'ACE Assistant.lnk') -ErrorAction SilentlyContinue }"""; Flags: runhidden waituntilterminated; RunOnceId: "StopAndClean"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Dir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Dir := ExpandConstant('{#AppDir}');
    if DirExists(Dir) then
      if MsgBox('Also delete the app folder, including your saved ACE login, settings and drafts?' + #13#10#13#10 + Dir,
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(Dir, True, True, True);
  end;
end;
