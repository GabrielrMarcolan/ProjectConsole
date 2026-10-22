#define AppName "LSH DATA BANK"
#define AppVersion "10.0.0"
#define AppPublisher "LSH"

[Setup]
AppId={{A35410A2-48C2-4AF9-9C05-643761D5612E}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\LSH DATA BANK
DefaultGroupName={#AppName}
OutputDir=dist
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
Source: "dist\LSH.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\LSH DATA BANK"; Filename: "{app}\LSH.exe"
Name: "{autodesktop}\LSH DATA BANK"; Filename: "{app}\LSH.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\LSH.exe"; Description: "Launch LSH DATA BANK"; Flags: postinstall nowait skipifsilent
