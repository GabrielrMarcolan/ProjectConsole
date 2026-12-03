#define AppVersion "11.0.11"
; 11.0.0: "dev" builds install beside the players' version (own AppId, name,
; folder and settings folder); "stable" is the players' build. check_version.py
; compares this with CHANNEL in app\channel.py.
#define AppChannel "dev"
#if AppChannel == "dev"
  #define AppName "LSH DATA BANK (DEV)"
  #define AppGuid "C8D4C2AB-CCA4-4109-8FD9-682C4B7BD068"
  #define DataFolder "LSHDataBank-dev"
#else
  #define AppName "LSH DATA BANK"
  #define AppGuid "C0A7F24A-52EC-4C4B-95CE-7A8722BAE310"
  #define DataFolder "LSHDataBank"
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

[Code]
function InitializeSetup(): Boolean;
var
  PreviousLocation, PreviousUninstaller: string;
  ResultCode: Integer;
begin
  Result := True;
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
    MsgBox(
      'A previous LSH installation was found, but its uninstaller is missing. Remove that installation before continuing.',
      mbError,
      MB_OK
    );
    Result := False;
    Exit;
  end;

  if not Exec(
    PreviousUninstaller,
    '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART',
    '',
    SW_HIDE,
    ewWaitUntilTerminated,
    ResultCode
  ) or (ResultCode <> 0) then
  begin
    MsgBox(
      'The previous LSH installation could not be removed. Close LSH and run Setup again.',
      mbError,
      MB_OK
    );
    Result := False;
  end;
end;
