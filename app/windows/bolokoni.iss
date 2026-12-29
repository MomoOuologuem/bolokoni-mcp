; The installer for Windows, for the current user: no administrator needed.
;   python app/build.py windows --python FOLDER
;   iscc /DVersion=0.4.0 app\windows\bolokoni.iss
#ifndef Version
  #error Give the version: /DVersion=0.4.0
#endif

[Setup]
AppId={{5B0C6A52-6E0B-4C38-9C6D-2B7B0F6B0A11}
AppName=Bolokoni
AppVersion={#Version}
AppPublisher=MomoOuologuem
AppPublisherURL=https://github.com/MomoOuologuem/bolokoni-mcp
DefaultDirName={localappdata}\Programs\Bolokoni
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
LicenseFile=..\..\LICENSE
SetupIconFile=bolokoni.ico
UninstallDisplayIcon={app}\bolokoni.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
OutputDir=..\..\dist
OutputBaseFilename=Bolokoni-{#Version}-windows-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[InstallDelete]
; nothing of an older version stays behind
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\bolokoni_mcp"
Type: filesandordirs; Name: "{app}\app"

[Files]
Source: "..\..\dist\windows\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\Bolokoni"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I ""{app}\app\window.py"""; IconFilename: "{app}\bolokoni.ico"

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-I ""{app}\app\window.py"""; Description: "{cm:LaunchProgram,Bolokoni}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: "-I ""{app}\app\window.py"" --forget"; Flags: runhidden; RunOnceId: "Forget"
