; Compile after building controller and the separate reviewed runtime on Windows x64.
#define AppVersion "0.2.0"
[Setup]
AppId={{34B62131-7ACA-4945-9EA2-AE0BB7F18B20}
AppName=LearnAble TTS Agent
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\LearnAbleTTS
DefaultGroupName=LearnAble TTS Agent
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=LearnAble-TTS-Setup
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\LearnAble-TTS-Agent.exe
CloseApplications=yes

[Tasks]
Name: autostart; Description: "Start LearnAble TTS Agent when I sign in to Windows"

[Files]
Source: "..\dist\LearnAble-TTS-Agent\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\dist\LearnAble-TTS-Runtime\*"; DestDir: "{app}\runtime"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\LearnAble TTS Agent"; Filename: "{app}\LearnAble-TTS-Agent.exe"
Name: "{group}\Uninstall LearnAble TTS Agent"; Filename: "{uninstallexe}"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "LearnAbleTTS"; ValueData: """{app}\LearnAble-TTS-Agent.exe"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\LearnAble-TTS-Agent.exe"; Description: "Start LearnAble TTS Agent"; Flags: nowait postinstall skipifsilent

; User data/models and Credential Manager secrets are retained on uninstall.
; Unpair in the app first to revoke/remove the device credential.
