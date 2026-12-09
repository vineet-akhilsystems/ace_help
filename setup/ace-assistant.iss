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
; Ace and the step checklist icons on the installing page (drawn by setup\make-ace-frames.py).
Source: "ace\*.bmp"; Flags: dontcopy

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step git"; StatusMsg: "Step 1 of 6: Checking for Git, and installing it if needed..."; Flags: runhidden waituntilterminated; BeforeInstall: ShowStep(1)
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step download"; StatusMsg: "Step 2 of 6: Downloading the latest ACE Assistant..."; Flags: runhidden waituntilterminated; AfterInstall: ShowVersion; BeforeInstall: ShowStep(2)
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step prereqs"; StatusMsg: "Step 3 of 6: Installing Python, Node.js and Google Chrome if they are missing (can take 5 to 10 minutes)..."; Flags: runhidden waituntilterminated; BeforeInstall: ShowStep(3)
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step build"; StatusMsg: "Step 4 of 6: Preparing the app (about 3 minutes)..."; Flags: runhidden waituntilterminated; BeforeInstall: ShowStep(4)
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step agents"; StatusMsg: "Step 5 of 6: Connecting the AI helpers already on this computer..."; Flags: runhidden waituntilterminated; BeforeInstall: ShowStep(5)
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{tmp}\run-step.ps1"" -Step shortcuts"; StatusMsg: "Step 6 of 6: Adding ACE Assistant to your desktop and Start menu..."; Flags: runhidden waituntilterminated; BeforeInstall: ShowStep(6)
Filename: "{#AppDir}\.venv\Scripts\pythonw.exe"; Parameters: "-m backend.launcher"; WorkingDir: "{#AppDir}"; Description: "Open ACE Assistant now"; Flags: postinstall nowait skipifsilent; Check: SetupSucceeded

[UninstallRun]
; Stop the app, remove the hourly update task, the shortcuts and the start-at-sign-in entry. The app folder is handled below.
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$d = Join-Path $env:USERPROFILE 'ace_portal_automation'; Get-CimInstance Win32_Process -Filter \""Name like 'python%'\"" | Where-Object {{ $_.CommandLine -like ('*' + $d + '*') -or $_.ExecutablePath -like ($d + '*') } | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Unregister-ScheduledTask -TaskName 'ACE Assistant update' -Confirm:$false -ErrorAction SilentlyContinue; foreach ($p in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {{ Remove-Item (Join-Path $p 'ACE Assistant.lnk') -ErrorAction SilentlyContinue }; Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'ACE Assistant' -ErrorAction SilentlyContinue;"""; Flags: runhidden waituntilterminated; RunOnceId: "StopAndClean"

[Code]
{ Ace, the app's "a." tile, sits on the installing page beside a checklist of the steps. His eyes follow the mouse;
  he lifts when the mouse is over him, answers a click, blinks, looks at the checklist when a step finishes and gets
  sleepy when nobody moves the mouse. Every tick builds his picture from the pieces drawn by setup\make-ace-frames.py
  (the tile, one face cell, one shadow) with BitBlt, so no picture needs transparency. }
const
  TickMs = 33;                     { about 30 pictures a second }
  Dt = 0.033;                      { the same in seconds, for the spring (TickMs / 1000 would be 0 here) }
  AceW = 160; AceH = 170; BodyH = 146;
  FaceX = 40; FaceY = 46; FaceW = 80; FaceH = 40; FaceCols = 10;
  Grid = 9;                        { pupil positions per axis }
  { face cells, in the order of face_list() in make-ace-frames.py }
  FaceHover = 81; FaceBlink = 162; FaceHoverBlink = 164; FaceSleepy = 166;
  FaceSurprised = 167; FaceHappy = 168; FaceWink = 169;
  StepCount = 6;
  TipEvery = 200;                  { ticks per tip, about 7 seconds }
  WHITENESS = $00FF0062; SRCCOPY = $00CC0020;
  InkColor = $1D1F1B; DoneColor = $666B5F; WaitColor = $A0A59A; FailColor = $2B2BC0;   { BGR }

type
  TAcePoint = record
    X, Y: Longint;
  end;

var
  Stage, Body, Faces, Shadows, PendingIcon, DoneIcon, FailedIcon: TBitmapImage;
  SpinIcon: array[0..7] of TBitmapImage;
  StepIcon: array[1..6] of TBitmapImage;
  StepLabel: array[1..6] of TNewStaticText;
  Bubble, Tip: TNewStaticText;
  AceTimer: LongWord;
  Ticks, CurrentStep, Clicks, Mood, Glance, LastKey, LastSpin, TipAt: Integer;
  MoodUntil, BlinkAt, BlinkStart, LookUntil, GlanceAt, LastMoveAt, BubbleUntil, LiftBackAt: DWORD;
  LookX, LookY: Integer;
  LastCursor: TAcePoint;
  Hover, Failed, WasDown: Boolean;
  LiftV, LiftVel, LiftTarget, PupilX, PupilY: Extended;

function SetTimer(hWnd: LongWord; nIDEvent, uElapse: LongWord; lpTimerFunc: LongWord): LongWord;
  external 'SetTimer@user32.dll stdcall';
function KillTimer(hWnd: LongWord; uIDEvent: LongWord): BOOL;
  external 'KillTimer@user32.dll stdcall';
function GetTickCount(): DWORD;
  external 'GetTickCount@kernel32.dll stdcall';
function GetAsyncKeyState(Key: Integer): SmallInt;
  external 'GetAsyncKeyState@user32.dll stdcall';
function GetCursorPos(var Point: TAcePoint): BOOL;
  external 'GetCursorPos@user32.dll stdcall';
function ScreenToClient(Wnd: HWND; var Point: TAcePoint): BOOL;
  external 'ScreenToClient@user32.dll stdcall';
function BitBlt(Dest: LongWord; X, Y, Width, Height: Integer; Src: LongWord; SrcX, SrcY: Integer; Rop: DWORD): BOOL;
  external 'BitBlt@gdi32.dll stdcall';

{ Short lines shown under the page while the steps run, in turn. }
function TipText(Index: Integer): String;
begin
  case Index mod 5 of
    0: Result := 'The first install takes 5 to 15 minutes. You can keep working meanwhile.';
    1: Result := 'ACE Assistant drafts your daily report from your work. Nothing is saved in ACE until you review it.';
    2: Result := 'It reminds you when a past working day is not filled in ACE yet.';
    3: Result := 'Mark holidays and leave on the Dashboard, so you are not reminded about them.';
  else
    Result := 'Windows may ask for permission once or twice. That is normal.';
  end;
end;

function Clamp(Value, Low, High: Integer): Integer;
begin
  Result := Value;
  if Result < Low then Result := Low;
  if Result > High then Result := High;
end;

procedure Say(Text: String);
begin
  Bubble.Caption := Text;
  Bubble.Left := Stage.Left + (Stage.Width - Bubble.Width) div 2;
  Bubble.Visible := True;
  BubbleUntil := GetTickCount + 1600;
end;

{ Where Ace looks: a recent mouse position, else the current step or a glance around. }
procedure LookTarget(Cursor: TAcePoint; T: DWORD; var X, Y: Extended);
var
  Row: Integer;
begin
  if T < LookUntil then
  begin
    X := LookX; Y := LookY;
  end
  else if T - LastMoveAt < 4000 then
  begin
    X := Cursor.X; Y := Cursor.Y;
  end
  else
  begin
    if T >= GlanceAt then
    begin
      Glance := Random(4);
      GlanceAt := T + 2200;
    end;
    Row := Clamp(CurrentStep, 1, StepCount);
    case Glance of
      2: begin X := Stage.Left - ScaleX(200); Y := Stage.Top + ScaleY(80); end;
      3: begin X := Stage.Left + Stage.Width div 2; Y := Stage.Top - ScaleY(200); end;
    else
      begin X := StepIcon[Row].Left + ScaleX(10); Y := StepIcon[Row].Top + ScaleY(10); end;
    end;
  end;
end;

{ A click on Ace, found by polling the mouse button in AceTick: an OnClick on the image never fired while the steps ran. }
procedure AceClick();
var
  T: DWORD;
begin
  T := GetTickCount;
  LiftTarget := -12;
  LiftBackAt := T + 180;
  case Clicks mod 3 of
    0: begin Mood := FaceHappy; Say('Thanks for waiting.'); end;
    1: begin Mood := FaceSurprised; LiftTarget := -16; Say('Oh!'); end;
  else
    begin Mood := FaceWink; Say('Almost there.'); end;
  end;
  MoodUntil := T + 900;
  Clicks := Clicks + 1;
end;

procedure AceTick(Wnd: HWND; Msg: UINT; IDEvent: UINT_PTR; Time: DWORD);
var
  Cursor: TAcePoint;
  T, B: DWORD;
  TX, TY, DX, DY, N, Reach, GX, GY, Breathe: Extended;
  Face, IX, IY, Y, Level, Key, Spin, Phase: Integer;
  DC: LongWord;
  Inside, Down: Boolean;
begin
  T := GetTickCount;
  Ticks := Ticks + 1;

  GetCursorPos(Cursor);
  if (Cursor.X <> LastCursor.X) or (Cursor.Y <> LastCursor.Y) then
  begin
    LastCursor := Cursor;
    LastMoveAt := T;
  end;
  ScreenToClient(WizardForm.InstallingPage.Handle, Cursor);
  Inside := (Cursor.X >= Stage.Left) and (Cursor.X < Stage.Left + Stage.Width) and
            (Cursor.Y >= Stage.Top) and (Cursor.Y < Stage.Top + Stage.Height);
  Down := GetAsyncKeyState(1) < 0;   { left mouse button }
  if Down and not WasDown and Inside then AceClick();
  WasDown := Down;
  if Inside and not Hover then
  begin
    Hover := True;
    LiftTarget := -6;
    if T >= MoodUntil then Say('Hi! Setup is running.');
  end
  else if Hover and not Inside then
  begin
    Hover := False;
    LiftTarget := 0;
  end;
  if (LiftBackAt <> 0) and (T >= LiftBackAt) then
  begin
    LiftBackAt := 0;
    if Hover then LiftTarget := -6 else LiftTarget := 0;
  end;

  { A spring, so lifts and bounces overshoot a little and settle. }
  LiftVel := LiftVel + (-260 * (LiftV - LiftTarget) - 18 * LiftVel) * Dt;
  LiftV := LiftV + LiftVel * Dt;
  Phase := Ticks mod 90;                       { a slow breath, 3 seconds }
  Breathe := Abs(Phase / 45.0 - 1) - 1;
  Y := Clamp(Round(LiftV + Breathe), -18, 3);
  Level := Clamp(-Y div 2, 0, 7);

  { Pupils ease toward the target. }
  LookTarget(Cursor, T, TX, TY);
  DX := TX - (Stage.Left + Stage.Width / 2);
  DY := TY - (Stage.Top + Stage.Height * (66 + Y) / AceH);
  N := Abs(DX) + Abs(DY);
  if N < 1 then N := 1;
  Reach := N / ScaleX(120);
  if Reach > 1 then Reach := 1;
  GX := DX / N * Reach * 1.3;
  GY := DY / N * Reach * 1.3;
  if GX > 1 then GX := 1;
  if GX < -1 then GX := -1;
  if GY > 1 then GY := 1;
  if GY < -1 then GY := -1;
  PupilX := PupilX + (GX - PupilX) * 0.25;
  PupilY := PupilY + (GY - PupilY) * 0.25;

  if (Mood >= 0) and (T < MoodUntil) then
    Face := Mood
  else
  begin
    Mood := -1;
    if T >= BlinkAt then
    begin
      BlinkStart := T;
      if Random(5) = 0 then BlinkAt := T + 320 else BlinkAt := T + 2500 + Random(3500);
    end;
    B := T - BlinkStart;
    if B < 200 then
    begin
      if Hover then Face := FaceHoverBlink else Face := FaceBlink;
      if (B >= 60) and (B < 140) then Face := Face + 1;
    end
    else if not Hover and (T - LastMoveAt > 9000) then
      Face := FaceSleepy
    else
    begin
      IX := Clamp(Round((PupilX + 1) / 2 * (Grid - 1)), 0, Grid - 1);
      IY := Clamp(Round((PupilY + 1) / 2 * (Grid - 1)), 0, Grid - 1);
      Face := IY * Grid + IX;
      if Hover then Face := Face + FaceHover;
    end;
  end;

  { Redraw only when the picture changes. }
  Key := Face * 1000 + (Y + 50) * 10 + Level;
  if Key <> LastKey then
  begin
    LastKey := Key;
    DC := Stage.Bitmap.Canvas.Handle;
    BitBlt(DC, 0, 0, AceW, AceH, 0, 0, 0, WHITENESS);
    BitBlt(DC, 0, BodyH, AceW, AceH - BodyH, Shadows.Bitmap.Canvas.Handle, 0, Level * 24, SRCCOPY);
    BitBlt(DC, 0, Y, AceW, BodyH, Body.Bitmap.Canvas.Handle, 0, 0, SRCCOPY);
    BitBlt(DC, FaceX, FaceY + Y, FaceW, FaceH, Faces.Bitmap.Canvas.Handle,
           (Face mod FaceCols) * FaceW, (Face div FaceCols) * FaceH, SRCCOPY);
    { One pixel set through the canvas tells the image it changed (and drops its scaled copy); then repaint. }
    Stage.Bitmap.Canvas.Pixels[0, 0] := $FFFFFF;
    Stage.Invalidate;
  end;

  if (CurrentStep >= 1) and (CurrentStep <= StepCount) then
  begin
    Spin := (Ticks div 3) mod 8;
    if Spin <> LastSpin then
    begin
      LastSpin := Spin;
      StepIcon[CurrentStep].Bitmap := SpinIcon[Spin].Bitmap;
    end;
  end;
  if Bubble.Visible and (T >= BubbleUntil) then Bubble.Visible := False;
  if Ticks mod TipEvery = 0 then
  begin
    TipAt := TipAt + 1;
    Tip.Caption := TipText(TipAt);
  end;
end;

{ Marks steps before N done, N running, the rest waiting (N = StepCount + 1: all done). Called before each step.
  Once a step has failed (run-step.ps1 wrote error.txt and skips the rest), that step stays marked and nothing moves on. }
procedure ShowStep(N: Integer);
var
  I: Integer;
begin
  if Failed then Exit;
  if (CurrentStep >= 1) and (CurrentStep <= StepCount) and FileExists(ExpandConstant('{#State}\error.txt')) then
  begin
    Failed := True;
    StepIcon[CurrentStep].Bitmap := FailedIcon.Bitmap;
    StepLabel[CurrentStep].Font.Color := FailColor;
    CurrentStep := 0;
    Exit;
  end;
  CurrentStep := N;
  LastSpin := -1;
  for I := 1 to StepCount do
  begin
    if I < N then
    begin
      StepIcon[I].Bitmap := DoneIcon.Bitmap;
      StepLabel[I].Font.Style := [];
      StepLabel[I].Font.Color := DoneColor;
    end
    else if I = N then
    begin
      StepLabel[I].Font.Style := [fsBold];
      StepLabel[I].Font.Color := InkColor;
    end
    else
    begin
      StepIcon[I].Bitmap := PendingIcon.Bitmap;
      StepLabel[I].Font.Style := [];
      StepLabel[I].Font.Color := WaitColor;
    end;
  end;
  if N > 1 then
  begin
    { glance at the step that just finished, with a small nod }
    LookX := StepIcon[N - 1].Left + ScaleX(10);
    LookY := StepIcon[N - 1].Top + ScaleY(10);
    LookUntil := GetTickCount + 1200;
    LiftTarget := 3;
    LiftBackAt := GetTickCount + 150;
  end;
end;

function Holder(Name: String): TBitmapImage;
begin
  Result := TBitmapImage.Create(WizardForm);
  Result.Bitmap.LoadFromFile(ExpandConstant('{tmp}\' + Name));
end;

{ The installing page: Ace under the progress bar, the steps beside him, a tip at the bottom. }
procedure InitializeWizard();
var
  I, Top, Size, Width, Left, Room: Integer;
  Page: TNewNotebookPage;
begin
  Page := WizardForm.InstallingPage;
  ExtractTemporaryFile('body.bmp');
  ExtractTemporaryFile('faces.bmp');
  ExtractTemporaryFile('shadows.bmp');
  ExtractTemporaryFile('pending.bmp');
  ExtractTemporaryFile('done.bmp');
  ExtractTemporaryFile('failed.bmp');
  Body := Holder('body.bmp');
  Faces := Holder('faces.bmp');
  Shadows := Holder('shadows.bmp');
  PendingIcon := Holder('pending.bmp');
  DoneIcon := Holder('done.bmp');
  FailedIcon := Holder('failed.bmp');
  for I := 0 to 7 do
  begin
    ExtractTemporaryFile('spin' + IntToStr(I) + '.bmp');
    SpinIcon[I] := Holder('spin' + IntToStr(I) + '.bmp');
  end;

  Top := WizardForm.ProgressGauge.Top + WizardForm.ProgressGauge.Height + ScaleY(16);
  Size := ScaleY(AceH);
  Room := Page.Height - Top - ScaleY(56);   { the bubble and the tip go below him }
  if Size > Room then Size := Room;
  if Size < ScaleY(64) then Size := ScaleY(64);
  Width := Size * AceW div AceH;
  Stage := TBitmapImage.Create(WizardForm);
  Stage.Parent := Page;
  Stage.SetBounds(ScaleX(8), Top, Width, Size);
  Stage.Stretch := (Width <> AceW) or (Size <> AceH);   { scaled only on a display set above 100% }
  Stage.Bitmap.Width := AceW;
  Stage.Bitmap.Height := AceH;

  Bubble := TNewStaticText.Create(WizardForm);
  Bubble.Parent := Page;
  Bubble.AutoSize := True;
  Bubble.Top := Top + Size + ScaleY(2);
  Bubble.Font.Color := DoneColor;
  Bubble.Visible := False;

  Left := Stage.Left + Width + ScaleX(32);
  for I := 1 to StepCount do
  begin
    StepIcon[I] := TBitmapImage.Create(WizardForm);
    StepIcon[I].Parent := Page;
    StepIcon[I].SetBounds(Left, Top + ScaleY(8) + (I - 1) * ScaleY(26), ScaleX(20), ScaleY(20));
    StepIcon[I].Stretch := True;
    StepLabel[I] := TNewStaticText.Create(WizardForm);
    StepLabel[I].Parent := Page;
    StepLabel[I].AutoSize := True;
    StepLabel[I].Left := Left + ScaleX(32);
    StepLabel[I].Top := StepIcon[I].Top + ScaleY(2);
  end;
  StepLabel[1].Caption := 'Checking for Git';
  StepLabel[2].Caption := 'Downloading the latest ACE Assistant';
  StepLabel[3].Caption := 'Installing Python, Node.js and Chrome';
  StepLabel[4].Caption := 'Preparing the app';
  StepLabel[5].Caption := 'Connecting the AI helpers';
  StepLabel[6].Caption := 'Adding shortcuts';
  ShowStep(0);

  Tip := TNewStaticText.Create(WizardForm);
  Tip.Parent := Page;
  Tip.AutoSize := False;
  Tip.WordWrap := True;
  Tip.SetBounds(0, Page.Height - ScaleY(30), Page.Width, ScaleY(30));
  Tip.Font.Color := DoneColor;
  Tip.Caption := TipText(0);

  Mood := -1;
  LastKey := -1;
  LastSpin := -1;
  BlinkAt := GetTickCount + 1800;
  GetCursorPos(LastCursor);
  LastMoveAt := GetTickCount;
  AceTick(0, 0, 0, 0);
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
    AceTimer := SetTimer(0, 0, TickMs, CreateCallback(@AceTick));  { Ace and the checklist move while the steps run }
    { The steps take minutes and report no percentage: keep the bar moving so it is clear Setup is working. }
    WizardForm.ProgressGauge.Style := npbstMarquee;
  end;
  if CurStep = ssPostInstall then
  begin
    ShowStep(StepCount + 1);   { all ticked, or the failed step marked }
    if SetupSucceeded() then
    begin
      Mood := FaceHappy;
      MoodUntil := GetTickCount + 60000;
      Say('All set!');
      AceTick(0, 0, 0, 0);
    end;
    if AceTimer <> 0 then
      KillTimer(0, AceTimer);
    AceTimer := 0;
    WizardForm.ProgressGauge.Style := npbstNormal;
    if not SetupSucceeded() then
    begin
      LoadStringFromFile(ErrorFile(), Message);
      MsgBox('Setup did not finish.' + #13#10#13#10 + String(Message), mbError, MB_OK);
    end;
  end;
end;

{ Cancelled or stopped during the steps: stop the timer before Setup closes. }
procedure DeinitializeSetup();
begin
  if AceTimer <> 0 then
    KillTimer(0, AceTimer);
  AceTimer := 0;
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
