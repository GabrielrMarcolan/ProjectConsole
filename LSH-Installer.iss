#define AppName "LSH DATA BANK"
#define AppVersion "10.24.1"
#define AppPublisher "LSH"

[Setup]
AppId={{C0A7F24A-52EC-4C4B-95CE-7A8722BAE310}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\LSH DATA BANK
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
Source: "root.crt"; DestDir: "{localappdata}\LSHDataBank"; Flags: ignoreversion

[Icons]
Name: "{group}\LSH DATA BANK"; Filename: "{app}\LSH.exe"
Name: "{autodesktop}\LSH DATA BANK"; Filename: "{app}\LSH.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\LSH.exe"; Description: "Launch LSH DATA BANK"; Flags: postinstall nowait skipifsilent
; 10.22: an update installed by LSH itself (silent) opens the new version by itself.
Filename: "{app}\LSH.exe"; Flags: postinstall nowait skipifnotsilent

[Code]
function InitializeSetup(): Boolean;
var
  PreviousLocation, PreviousUninstaller: string;
  ResultCode: Integer;
begin
  Result := True;
  if not RegQueryStringValue(
    HKCU,
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{C0A7F24A-52EC-4C4B-95CE-7A8722BAE310}_is1',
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
