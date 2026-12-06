; Compile after building controller and the separate reviewed runtime on Windows x64.
#define AppVersion "0.3.2"
; Optional: bundle a verified model package with /DModelDir=<package folder> /DModelVersion=<modelVersion>.
; The agent selects {app}\models\<ModelVersion> on its first start after installation.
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
Compression=lzma2
SolidCompression=yes
#ifdef ModelDir
; Model weights exceed Inno's 2.1 GB single-file limit: Setup.exe plus Setup-N.bin slices are
; produced and must stay in one folder (ship them together as one zip).
OutputBaseFilename=LearnAble-TTS-Setup-{#ModelVersion}
DiskSpanning=yes
DiskSliceSize=max
; Bound compressor memory on build machines that also run the GPU stack (8-16 GB RAM).
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=1
LZMADictionarySize=32768
#else
OutputBaseFilename=LearnAble-TTS-Setup
#endif
UninstallDisplayIcon={app}\LearnAble-TTS-Agent.exe
CloseApplications=yes

[Tasks]
Name: autostart; Description: "Start LearnAble TTS Agent when I sign in to Windows"

[Files]
Source: "..\dist\LearnAble-TTS-Agent\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\dist\LearnAble-TTS-Runtime\*"; DestDir: "{app}\runtime"; Flags: recursesubdirs createallsubdirs ignoreversion
#ifdef ModelDir
; Weights barely compress; storing them avoids a long LZMA pass at build and install time.
Source: "{#ModelDir}\*"; DestDir: "{app}\models\{#ModelVersion}"; Flags: recursesubdirs createallsubdirs ignoreversion nocompression

[InstallDelete]
; Keep only the bundled model of this installer; the agent verifies it before use.
Type: filesandordirs; Name: "{app}\models"
#endif

[Icons]
Name: "{group}\LearnAble TTS Agent"; Filename: "{app}\LearnAble-TTS-Agent.exe"
Name: "{group}\Uninstall LearnAble TTS Agent"; Filename: "{uninstallexe}"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "LearnAbleTTS"; ValueData: """{app}\LearnAble-TTS-Agent.exe"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\LearnAble-TTS-Agent.exe"; Description: "Start LearnAble TTS Agent"; Flags: nowait postinstall skipifsilent

; User data/models and Credential Manager secrets are retained on uninstall.
; Unpair in the app first to revoke/remove the device credential.
