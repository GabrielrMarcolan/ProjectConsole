#define AppVersion "11.1.1"
; 11.0.0: "dev" builds install beside the players' version (own AppId, name,
; folder and settings folder); "stable" is the players' build. check_version.py
; compares this with CHANNEL in app\channel.py.
#define AppChannel "dev"
; 11.0.17: GuiMutexName is held by every open LSH window, SetupMutexName by this
; setup while it runs (the same names as updater.gui_mutex_name / setup_mutex_name).
#if AppChannel == "dev"
  #define AppName "LSH DATA BANK (DEV)"
  #define AppGuid "C8D4C2AB-CCA4-4109-8FD9-682C4B7BD068"
  #define DataFolder "LSHDataBank-dev"
  #define GuiMutexName "LSHDataBankGUIDev"
  #define SetupMutexName "LSHDataBankSetupDev"
#else
  #define AppName "LSH DATA BANK"
  #define AppGuid "C0A7F24A-52EC-4C4B-95CE-7A8722BAE310"
  #define DataFolder "LSHDataBank"
  #define GuiMutexName "LSHDataBankGUI"
  #define SetupMutexName "LSHDataBankSetup"
#endif
#define AppPublisher "LSH"
; 11.0.0: build.bat passes /DPgStage=<staged PostgreSQL bin/lib/share>.
#ifndef PgStage
  #error Run build.bat (it stages PostgreSQL and passes PgStage to ISCC).
#endif

[Setup]
AppId={{{#AppGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\{#AppName}
UsePreviousAppDir=yes
DefaultGroupName={#AppName}
OutputDir=dist-dev
OutputBaseFilename=LSH-Setup
SetupIconFile=icon.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\LSH.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "dist-dev\LSH.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PgStage}\*"; DestDir: "{app}\pgsql"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "root.crt"; DestDir: "{localappdata}\{#DataFolder}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\LSH.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\LSH.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\LSH.exe"; Description: "Launch {#AppName}"; Flags: postinstall nowait skipifsilent
; 10.22: an update installed by LSH itself (silent) opens the new version by itself.
Filename: "{app}\LSH.exe"; Flags: postinstall nowait skipifnotsilent

[UninstallRun]
; 11.0.0: stop this PC's LSH host (an upgrade's new version starts it again).
Filename: "{app}\LSH.exe"; Parameters: "--host-stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopLSHHost"
Filename: "{app}\LSH.exe"; Parameters: "--mobile-service-stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopLSHPhones"

[Code]
// 11.0.17: an update started from LSH used to leave nothing on screen between LSH
// closing and this setup's progress window (a user then opened LSH again and
// started a second update). This window shows at once, waits for every LSH window
// to close (LSH quits when it sees this setup's lock) and stays while the previous
// version is removed.
var
  Splash: TSetupForm;
  SplashText: TNewStaticText;

procedure ShowSplash(Text: String);
begin
  if Splash = nil then
  begin
    Splash := CreateCustomForm(ScaleX(460), ScaleY(96), False, True);
    Splash.Caption := '{#AppName}';
    Splash.BorderIcons := [];
    SplashText := TNewStaticText.Create(Splash);
    SplashText.Parent := Splash;
    SplashText.Left := ScaleX(20);
    SplashText.Top := ScaleY(22);
    SplashText.AutoSize := False;
    SplashText.WordWrap := True;
    SplashText.Width := ScaleX(420);
    SplashText.Height := ScaleY(56);
    SplashText.Font.Size := 11;
    Splash.Show;
  end;
  SplashText.Caption := Text;
  Splash.Refresh;
end;

procedure CloseSplash();
begin
  if Splash <> nil then
  begin
    Splash.Close;
    Splash := nil;
  end;
end;

procedure WaitForLSHToClose();
var
  Rounds: Integer;
begin
  Rounds := 0;
  while CheckForMutexes('{#GuiMutexName}') and (Rounds < 1200) do
  begin
    Rounds := Rounds + 1;
    if Rounds = 40 then
      ShowSplash('Updating LSH DATA BANK to {#AppVersion}...' + #13#10 +
        'Waiting for LSH to close: close every LSH DATA BANK window.');
    Sleep(100);
  end;
end;

// 11.1.1: the previous version's phone service (11.1.0 and older) can take up to
// ~120 s to end while a phone is connected, and its uninstaller only waits 20 s: a
// file of it could then be deleted while it still runs. Ask it to stop here, before the
// uninstaller, and keep asking (--mobile-service-stop exits 0 once no service runs)
// for up to 150 s.
// The next dot-separated number of Version (which is consumed), 0 when missing.
function NextVersionPart(var Version: string): Integer;
var
  Dot: Integer;
begin
  Dot := Pos('.', Version);
  if Dot = 0 then
  begin
    Result := StrToIntDef(Trim(Version), 0);
    Version := '';
  end
  else
  begin
    Result := StrToIntDef(Trim(Copy(Version, 1, Dot - 1)), 0);
    Version := Copy(Version, Dot + 1, Length(Version));
  end;
end;

// True when the installed version (the uninstall entry's DisplayVersion) is 11.1.0 or newer:
// only those LSH.exe know --mobile-service-stop. An older one (11.0.20, every player's
// before 11.1.0) would open its window instead and the setup would wait on it.
function PreviousHasPhoneService(): Boolean;
var
  Version: string;
  Major, Minor: Integer;
begin
  Result := False;
  if not RegQueryStringValue(
    HKCU,
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#AppGuid}}_is1',
    'DisplayVersion',
    Version
  ) then
    Exit;
  Major := NextVersionPart(Version);
  Minor := NextVersionPart(Version);
  Result := (Major > 11) or ((Major = 11) and (Minor >= 1));
end;

procedure StopPreviousPhoneService(PreviousLocation: string);
var
  Exe: string;
  ResultCode: Integer;
  Started: Cardinal;
begin
  Exe := AddBackslash(PreviousLocation) + 'LSH.exe';
  if not FileExists(Exe) then
    Exit;
  if not PreviousHasPhoneService() then
    Exit;
  Started := GetTickCount;
  while True do
  begin
    ResultCode := 1;
    if Exec(Exe, '--mobile-service-stop', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0) then
      Exit;
    if (GetTickCount - Started) > 150000 then
      Exit;
    ShowSplash('Updating LSH DATA BANK to {#AppVersion}...' + #13#10 + 'Waiting for the phone service to stop.');
    Sleep(500);
  end;
end;

function InitializeSetup(): Boolean;
var
  PreviousLocation, PreviousUninstaller: string;
  ResultCode: Integer;
begin
  // This setup's lock, first of all (Inno's SetupMutex directive only takes it
  // after this function: LSH waited for it in vain). A second setup stops here.
  if CheckForMutexes('{#SetupMutexName}') then
  begin
    MsgBox('LSH DATA BANK is already being installed or updated.', mbInformation, MB_OK);
    Result := False;
    Exit;
  end;
  CreateMutex('{#SetupMutexName}');
  Result := True;
  ShowSplash('Updating LSH DATA BANK to {#AppVersion}...' + #13#10 + 'LSH opens again by itself when it is done.');
  try
    WaitForLSHToClose();
    if not RegQueryStringValue(
      HKCU,
      'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#AppGuid}}_is1',
      'InstallLocation',
      PreviousLocation
    ) then
      Exit;

    PreviousUninstaller := AddBackslash(PreviousLocation) + 'unins000.exe';
    if not FileExists(PreviousUninstaller) then
    begin
      CloseSplash();
      MsgBox(
        'A previous LSH installation was found, but its uninstaller is missing. Remove that installation before continuing.',
        mbError,
        MB_OK
      );
      Result := False;
      Exit;
    end;

    ShowSplash('Updating LSH DATA BANK to {#AppVersion}...' + #13#10 + 'Stopping the phone service.');
    StopPreviousPhoneService(PreviousLocation);
    ShowSplash('Updating LSH DATA BANK to {#AppVersion}...' + #13#10 + 'Removing the previous version.');
    if not Exec(
      PreviousUninstaller,
      '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART',
      '',
      SW_HIDE,
      ewWaitUntilTerminated,
      ResultCode
    ) or (ResultCode <> 0) then
    begin
      CloseSplash();
      MsgBox(
        'The previous LSH installation could not be removed. Close LSH and run Setup again.',
        mbError,
        MB_OK
      );
      Result := False;
    end;
  finally
    CloseSplash();
  end;
end;
