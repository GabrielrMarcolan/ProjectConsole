#define AppVersion "9.50.0"

[Setup]
AppId={{C0A7F24A-52EC-4C4B-95CE-7A8722BAE310}
AppName=LSH DATA BANK
AppVersion={#AppVersion}
AppPublisher=LSH DATA BANK
DefaultDirName={autopf}\LSH Data Bank
DefaultGroupName=LSH DATA BANK
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=LSH-Setup
SetupIconFile=icon.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayName=LSH DATA BANK

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "dist\LSH.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\LSH DATA BANK"; Filename: "{app}\LSH.exe"
Name: "{autodesktop}\LSH DATA BANK"; Filename: "{app}\LSH.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\LSH.exe"; Description: "Launch LSH DATA BANK"; Flags: postinstall nowait skipifsilent
