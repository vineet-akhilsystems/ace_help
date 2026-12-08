; ACE Assistant Setup.exe — build with: "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" setup\ace-assistant.iss
; Checks the internet first, then runs setup\run-step.ps1 once per step (Git, download the latest app from GitHub into
; %USERPROFILE%\ace_portal_automation, Python/Node.js/Chrome, build, AI helpers, shortcuts), showing each step's name.
; The app's own steps come from install.ps1 in the downloaded app and the app updates itself from GitHub, so this
; .exe only needs rebuilding when Setup itself changes, never for app code changes.

#define AppName "ACE Assistant"
#define AppDir "{%USERPROFILE}\ace_portal_automation"
#define State "{localappdata}\ACE Assistant Setup"

[Setup]
AppId={{7C2B6E3A-4D1F-4B8E-9A61-ACE0A55157A7}
AppName={#AppName}
AppVersion=2.0
AppPublisher=Akhil Systems
AppComments=Drafts and fills your ACE timesheet and tickets from your work. Updates itself.
; The app folder is a git clone made by the setup steps, so Inno Setup must not create or own it.
CreateAppDir=no
UninstallFilesDir={#State}
UninstallDisplayName={#AppName}
UninstallDisplayIcon={#State}\ace.ico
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
WelcomeLabel2=This sets up [name] on your computer.%n%nSetup downloads the latest app and what it needs (Python, Node.js and Google Chrome), so keep the internet on. The first time takes 5 to 15 minutes; Windows may ask for permission once or twice.%n%nAfterwards a short welcome asks for your ACE user name and password and helps you set up your AI helper (Claude Code, Codex or Antigravity).
FinishedLabel=[name] is installed. Open it any time from the "ACE Assistant" icon on your desktop or in the Start menu.
ClickFinish=Click Finish to close Setup.

[Files]
Source: "run-step.ps1"; DestDir: "{tmp}"; Flags: deleteafterinstall
Source: "..\assets\ace.ico"; DestDir: "{#State}"
; Ace, the little mascot that dances on the installing page (drawn by setup\make-dance-frames.py).
Source: "dance\frame*.bmp"; Flags: dontcopy

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step git"; StatusMsg: "Step 1 of 6: Checking for Git, and installing it if needed..."; Flags: runhidden waituntilterminated
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step download"; StatusMsg: "Step 2 of 6: Downloading the latest ACE Assistant..."; Flags: runhidden waituntilterminated; AfterInstall: ShowVersion
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step prereqs"; StatusMsg: "Step 3 of 6: Installing Python, Node.js and Google Chrome if they are missing (can take 5 to 10 minutes)..."; Flags: runhidden waituntilterminated
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step build"; StatusMsg: "Step 4 of 6: Preparing the app (about 3 minutes)..."; Flags: runhidden waituntilterminated
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step agents"; StatusMsg: "Step 5 of 6: Connecting the AI helpers already on this computer..."; Flags: runhidden waituntilterminated
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step shortcuts"; StatusMsg: "Step 6 of 6: Adding ACE Assistant to your desktop and Start menu..."; Flags: runhidden waituntilterminated
Filename: "{#AppDir}\.venv\Scripts\pythonw.exe"; Parameters: "-m backend.launcher"; WorkingDir: "{#AppDir}"; Description: "Open ACE Assistant now"; Flags: postinstall nowait skipifsilent; Check: SetupSucceeded

[UninstallRun]
; Stop the app, remove the hourly update task, the shortcuts and the start-at-sign-in entry. The app folder is handled below.
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$d = Join-Path $env:USERPROFILE 'ace_portal_automation'; Get-CimInstance Win32_Process -Filter \""Name like 'python%'\"" | Where-Object {{ $_.CommandLine -like ('*' + $d + '*') -or $_.ExecutablePath -like ($d + '*') } | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Unregister-ScheduledTask -TaskName 'ACE Assistant update' -Confirm:$false -ErrorAction SilentlyContinue; foreach ($p in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {{ Remove-Item (Join-Path $p 'ACE Assistant.lnk') -ErrorAction SilentlyContinue }; Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'ACE Assistant' -ErrorAction SilentlyContinue;"""; Flags: runhidden waituntilterminated; RunOnceId: "StopAndClean"

[Code]
const
  DanceFrames = 8;
  DanceMs = 130;       { one frame; the whole dance loops about once a second }
  LineEvery = 46;      { frames per message, about 6 seconds }
  DanceSize = 160;

var
  DanceImage: TBitmapImage;
  DanceText: TNewStaticText;
  DanceFrame, DanceTicks, DanceLine: Integer;
  DanceTimer: LongWord;

function SetTimer(hWnd: LongWord; nIDEvent, uElapse: LongWord; lpTimerFunc: LongWord): LongWord;
  external 'SetTimer@user32.dll stdcall';
function KillTimer(hWnd: LongWord; uIDEvent: LongWord): BOOL;
  external 'KillTimer@user32.dll stdcall';

{ What Ace says while the steps run, in turn. }
function DanceLineText(Index: Integer): String;
begin
  case Index mod 8 of
    0: Result := 'Ace is dancing while your computer does the heavy lifting.';
    1: Result := 'The first install takes 5 to 15 minutes. Good time for a chai.';
    2: Result := 'Fetching Python. It is a big snake, so give it a minute.';
    3: Result := 'Node.js and Google Chrome are on their way too.';
    4: Result := 'Tip: after your shift, Ace drafts your day. You review it and press Fill.';
    5: Result := 'Tip: mark holidays and leave on the Dashboard, so Ace does not remind you about them.';
    6: Result := 'Slow Wi-Fi? Ace keeps dancing until every piece is in.';
  else
    Result := 'Windows may ask for permission once or twice. That is normal.';
  end;
end;

function DanceFile(Frame: Integer): String;
begin
  Result := ExpandConstant('{tmp}\frame' + IntToStr(Frame) + '.bmp');
end;

{ One image whose picture is replaced each tick: a new bitmap always repaints, also while a step runs
  (hiding and showing separate images did not). }
procedure DanceStep(Wnd: HWND; Msg: UINT; IDEvent: UINT_PTR; Time: DWORD);
begin
  DanceFrame := (DanceFrame + 1) mod DanceFrames;
  DanceImage.Bitmap.LoadFromFile(DanceFile(DanceFrame));
  DanceTicks := DanceTicks + 1;
  if DanceTicks mod LineEvery = 0 then
  begin
    DanceLine := DanceLine + 1;
    DanceText.Caption := DanceLineText(DanceLine);
  end;
end;

{ The installing page: Ace under the progress bar, its message beside it. }
procedure InitializeWizard();
var
  I, Top, Size: Integer;
  Page: TNewNotebookPage;
begin
  Page := WizardForm.InstallingPage;
  Top := WizardForm.ProgressGauge.Top + WizardForm.ProgressGauge.Height + ScaleY(12);
  Size := Page.Height - Top - ScaleY(4);
  if Size > ScaleY(DanceSize) then
    Size := ScaleY(DanceSize);
  for I := 0 to DanceFrames - 1 do
    ExtractTemporaryFile('frame' + IntToStr(I) + '.bmp');
  DanceImage := TBitmapImage.Create(WizardForm);
  DanceImage.Parent := Page;
  DanceImage.SetBounds(0, Top, Size, Size);
  DanceImage.Stretch := True;
  DanceImage.Bitmap.LoadFromFile(DanceFile(0));
  DanceText := TNewStaticText.Create(WizardForm);
  DanceText.Parent := Page;
  DanceText.AutoSize := False;
  DanceText.WordWrap := True;
  DanceText.SetBounds(Size + ScaleX(16), Top + Size div 3, WizardForm.ProgressGauge.Width - Size - ScaleX(16), ScaleY(60));
  DanceText.Font.Size := 10;
  DanceText.Caption := DanceLineText(0);
end;

function ErrorFile(): String;
begin
  Result := ExpandConstant('{#State}\error.txt');
end;

{ True when Setup can reach GitHub, where the app is downloaded from. }
function Online(): Boolean;
var
  Http: Variant;
begin
  Result := False;
  try
    Http := CreateOleObject('WinHttp.WinHttpRequest.5.1');
    Http.SetTimeouts(8000, 8000, 8000, 8000);
    Http.Open('HEAD', 'https://github.com', False);
    Http.Send('');
    Result := Http.Status < 500;
  except
    Result := False;
  end;
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  while not Online() do
  begin
    if MsgBox('No internet connection.' + #13#10#13#10 +
              'Setup downloads ACE Assistant and what it needs (Python, Node.js, Google Chrome), so it needs the internet. ' +
              'Connect to the internet or the office network, then press Retry.', mbError, MB_RETRYCANCEL) = IDCANCEL then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

{ After the download: name the version being installed under the step text for the rest of Setup. }
procedure ShowVersion();
var
  Version: AnsiString;
begin
  if LoadStringFromFile(ExpandConstant('{#State}\version.txt'), Version) then
    WizardForm.FilenameLabel.Caption := 'ACE Assistant ' + Trim(String(Version));
end;

function SetupSucceeded(): Boolean;
begin
  Result := not FileExists(ErrorFile());
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Message: AnsiString;
begin
  if CurStep = ssInstall then
  begin
    DeleteFile(ErrorFile());  { a message from an earlier, failed run }
    DeleteFile(ExpandConstant('{#State}\version.txt'));
    DanceTimer := SetTimer(0, 0, DanceMs, CreateCallback(@DanceStep));  { Ace dances while the steps run }
    { The steps take minutes and report no percentage: keep the bar moving so it is clear Setup is working. }
    WizardForm.ProgressGauge.Style := npbstMarquee;
  end;
  if CurStep = ssPostInstall then
  begin
    if DanceTimer <> 0 then
      KillTimer(0, DanceTimer);
    WizardForm.ProgressGauge.Style := npbstNormal;
    if not SetupSucceeded() then
    begin
      LoadStringFromFile(ErrorFile(), Message);
      MsgBox('Setup did not finish.' + #13#10#13#10 + String(Message), mbError, MB_OK);
    end;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Message, Version: AnsiString;
begin
  if (CurPageID = wpFinished) and not SetupSucceeded() then
  begin
    LoadStringFromFile(ErrorFile(), Message);
    WizardForm.FinishedHeadingLabel.Caption := 'Setup did not finish';
    WizardForm.FinishedLabel.Caption := String(Message);
  end
  else if (CurPageID = wpFinished) and LoadStringFromFile(ExpandConstant('{#State}\version.txt'), Version) then
    { The app version Setup just installed (written by the download step), as the app's own Help shows it. }
    WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10#13#10 +
      'Installed version: ' + Trim(String(Version)) + '. It updates itself from now on.';
end;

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
