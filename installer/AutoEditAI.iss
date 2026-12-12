; Inno Setup 6 script – builds AutoEditAI-Setup-1.0.0.exe
; Build on Windows:  "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\AutoEditAI.iss
; The setup copies the sources, then runs install.ps1 (dependencies, models, Resolve plugin).

#define AppName "AutoEdit AI"
#define AppVersion "1.0.0"

[Setup]
AppId={{6B7E0F1E-7C3B-4E3B-9A55-AE0A1D17E001}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=AutoEdit AI
DefaultDirName={autopf}\AutoEdit AI
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
OutputDir=..\dist
OutputBaseFilename=AutoEditAI-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#AppName}
SetupLogging=yes

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "cpu"; Description: "Ohne NVIDIA-GPU installieren (nur CPU)"; Flags: unchecked
Name: "noclip"; Description: "Ohne CLIP-Inhaltserkennung (spart ca. 2 GB)"; Flags: unchecked
Name: "turbo"; Description: "Schnelleres Whisper-Modell 'large-v3-turbo' statt 'large-v3'"; Flags: unchecked

[Files]
Source: "..\autoedit\*"; DestDir: "{app}\src\autoedit"; Flags: recursesubdirs; Excludes: "__pycache__\*,*.pyc"
Source: "..\plugin\*"; DestDir: "{app}\src\plugin"; Flags: recursesubdirs; Excludes: "test\*,node_modules\*"
Source: "..\requirements*.txt"; DestDir: "{app}\src"
Source: "install.ps1"; DestDir: "{app}\src\installer"
Source: "uninstall.ps1"; DestDir: "{app}\src\installer"
Source: "..\README.md"; DestDir: "{app}"; Flags: isreadme
Source: "..\docs\*"; DestDir: "{app}\docs"; Flags: recursesubdirs

[Run]
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\src\installer\install.ps1"" -InstallDir ""{app}"" -SourceDir ""{app}\src"" {code:ExtraArgs}"; \
  StatusMsg: "Installiere Python, Bibliotheken, FFmpeg, KI-Modelle und das Resolve-Plugin…"; Flags: waituntilterminated

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\uninstall.ps1"""; \
  Flags: waituntilterminated; RunOnceId: "AutoEditUninstall"

[Code]
function ExtraArgs(Param: String): String;
begin
  Result := '';
  if WizardIsTaskSelected('cpu') then Result := Result + ' -Cpu';
  if WizardIsTaskSelected('noclip') then Result := Result + ' -NoClip';
  if WizardIsTaskSelected('turbo') then Result := Result + ' -WhisperModel large-v3-turbo';
end;
