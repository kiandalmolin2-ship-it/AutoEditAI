<#
.SYNOPSIS
  AutoEdit AI – Installation für Windows 11 (64 Bit).

.DESCRIPTION
  Prüft System, Resolve Studio, GPU; richtet Python 3.12, alle Bibliotheken (inkl. CUDA für RTX 50xx),
  FFmpeg, KI-Modelle und das Workflow-Integration-Plugin ein. Muss als Administrator laufen,
  weil das Plugin unter %ProgramData%\Blackmagic Design\... installiert wird.

  Aufruf (PowerShell als Administrator):
      powershell -ExecutionPolicy Bypass -File install.ps1
  Optionen:
      -InstallDir "D:\AutoEdit AI"   Zielordner
      -Cpu                           kein CUDA-PyTorch (nur CPU)
      -SkipModels                    Modelle später laden (autoedit.cli setup-models)
      -WhisperModel large-v3-turbo   kleineres/schnelleres Modell
      -NoClip                        ohne CLIP-Inhaltserkennung (spart ~2 GB)
#>
param(
  [string]$InstallDir = "$env:ProgramFiles\AutoEdit AI",
  [switch]$Cpu,
  [switch]$SkipModels,
  [switch]$NoClip,
  [string]$WhisperModel = "large-v3",
  [string]$SourceDir = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$PyVersion = "3.12.8"
$PyNugetUrl = "https://api.nuget.org/v3-flatcontainer/python/$PyVersion/python.$PyVersion.nupkg"
$FfmpegUrl = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
$PluginRoot = Join-Path $env:ProgramData "Blackmagic Design\DaVinci Resolve\Support\Workflow Integration Plugins"
$PluginDir = Join-Path $PluginRoot "AutoEdit AI"
$ResolveDev = Join-Path $env:ProgramData "Blackmagic Design\DaVinci Resolve\Support\Developer"
$LogFile = Join-Path $env:TEMP "AutoEditAI_install.log"

function Step($t) { Write-Host "`n==> $t" -ForegroundColor Yellow; Add-Content $LogFile "==> $t" }
function Ok($t) { Write-Host "    OK  $t" -ForegroundColor Green; Add-Content $LogFile "OK $t" }
function Warn($t) { Write-Host "    !!  $t" -ForegroundColor DarkYellow; Add-Content $LogFile "WARN $t" }
function Fail($t, $hint) {
  Write-Host "    FEHLER: $t" -ForegroundColor Red
  if ($hint) { Write-Host "    Lösung: $hint" -ForegroundColor Red }
  Add-Content $LogFile "FAIL $t $hint"; exit 1
}

"AutoEdit AI install $(Get-Date)" | Set-Content $LogFile

# ------------------------------------------------------------------ 1. System
Step "Systemprüfung"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { Fail "Keine Administratorrechte." "PowerShell mit 'Als Administrator ausführen' starten." }
if (-not [Environment]::Is64BitOperatingSystem) { Fail "64-Bit-Windows erforderlich." }
$os = Get-CimInstance Win32_OperatingSystem
if ([int]$os.BuildNumber -lt 22000) { Warn "Windows-Build $($os.BuildNumber): entwickelt für Windows 11 (Build >= 22000)." }
else { Ok "$($os.Caption) Build $($os.BuildNumber)" }
$ramGB = [math]::Round($os.TotalVisibleMemorySize / 1MB)
if ($ramGB -lt 16) { Warn "$ramGB GB RAM – empfohlen sind 32 GB." } else { Ok "$ramGB GB RAM" }
# Programm + Python/PyTorch (~6 GB) auf dem Installationslaufwerk, KI-Modelle + Cache (~6 GB) unter %LOCALAPPDATA%
$need = @{}
$instDrive = ([IO.Path]::GetPathRoot([IO.Path]::GetFullPath($InstallDir))).Substring(0, 1).ToUpper()
$dataDrive = $env:LOCALAPPDATA.Substring(0, 1).ToUpper()
$need[$instDrive] = 8
$need[$dataDrive] = $need[$dataDrive] + 8
foreach ($d in $need.Keys) {
  $ps = Get-PSDrive $d -ErrorAction SilentlyContinue
  if (-not $ps) { Fail "Laufwerk ${d}: nicht gefunden." "Installationsordner mit -InstallDir auf ein vorhandenes Laufwerk legen." }
  $freeGB = [math]::Round($ps.Free / 1GB)
  if ($freeGB -lt $need[$d]) { Fail "Laufwerk ${d}: nur $freeGB GB frei." "Mindestens $($need[$d]) GB frei auf ${d}: benötigt." }
  Ok "Laufwerk ${d}: $freeGB GB frei"
}

# ------------------------------------------------------------------ 2. Resolve
Step "DaVinci Resolve Studio"
$resolveExe = Join-Path $env:ProgramFiles "Blackmagic Design\DaVinci Resolve\Resolve.exe"
if (-not (Test-Path $resolveExe)) { Fail "Resolve.exe nicht gefunden ($resolveExe)." "DaVinci Resolve Studio installieren." }
$ver = (Get-Item $resolveExe).VersionInfo
Ok "Resolve $($ver.ProductVersion) gefunden"
$major = [int]($ver.ProductVersion.Split('.')[0])
if ($major -lt 18) { Fail "Resolve $($ver.ProductVersion) ist zu alt." "Resolve Studio 18.5 oder neuer installieren." }
$fusionscript = Join-Path $env:ProgramFiles "Blackmagic Design\DaVinci Resolve\fusionscript.dll"
if (-not (Test-Path $fusionscript)) { Warn "fusionscript.dll fehlt – Skript-API evtl. nicht verfügbar." } else { Ok "Scripting-API vorhanden" }
$wiNode = Get-ChildItem -Path (Join-Path $ResolveDev "Workflow Integrations") -Recurse -Filter "WorkflowIntegration.node" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $wiNode) { Warn "WorkflowIntegration.node nicht gefunden (nur Resolve Studio liefert es). Plugin funktioniert trotzdem über die Skript-API." }
else { Ok "Workflow-Integration-Modul: $($wiNode.FullName)" }
$epidemic = Get-ChildItem $PluginRoot -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -match "Epidemic" }
if ($epidemic) { Ok "Epidemic-Sound-Plugin gefunden: $($epidemic.Name) (wird nicht verändert)" } else { Warn "Epidemic-Sound-Plugin nicht gefunden – Musik dann über Musikordner." }

# ------------------------------------------------------------------ 3. GPU
Step "Grafikkarte"
$gpu = Get-CimInstance Win32_VideoController | Where-Object { $_.Name -match "NVIDIA" } | Select-Object -First 1
$useCuda = $false
if ($gpu -and -not $Cpu) {
  Ok "$($gpu.Name), Treiber $($gpu.DriverVersion)"
  $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
  if ($smi) { & nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader | ForEach-Object { Ok $_ } }
  $useCuda = $true
} else { Warn "Keine NVIDIA-GPU genutzt – CPU-Modus (deutlich langsamer)." }

# ------------------------------------------------------------------ 4. Python
Step "Python $PyVersion"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$pyDir = Join-Path $InstallDir "python"
$pyExe = Join-Path $pyDir "python.exe"
if (-not (Test-Path $pyExe)) {
  # Offizielles Python-Paket von nuget.org: wird nur entpackt (kein MSI, kein Registry-Eintrag),
  # kollidiert daher nicht mit einem bereits installierten Python (MSI-Fehler 1638).
  $pkg = Join-Path $env:TEMP "python-$PyVersion.zip"
  Invoke-WebRequest $PyNugetUrl -OutFile $pkg
  $tmp = Join-Path $env:TEMP "python_x"
  if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
  Expand-Archive $pkg $tmp
  New-Item -ItemType Directory -Force -Path $pyDir | Out-Null
  Copy-Item (Join-Path $tmp "tools\*") $pyDir -Recurse -Force
  Remove-Item $tmp -Recurse -Force
  if (-not (Test-Path $pyExe)) { Fail "Python konnte nicht entpackt werden." "Internetverbindung prüfen, Log: $LogFile" }
}
Ok (& $pyExe --version)

# ------------------------------------------------------------------ 5. Programmdateien + venv
Step "Programmdateien und Bibliotheken"
$srcVersion = (Select-String -Path (Join-Path $SourceDir "autoedit\config.py") -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value
Ok "Installiere AutoEdit AI $srcVersion aus $SourceDir"
# Laufendes AutoEdit-Backend (auch verwaiste Prozesse älterer Versionen) beenden, sonst arbeitet
# das Plugin nach dem Update weiter mit dem alten Programmcode.
$running = Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase) }
if ($running) { $running | Stop-Process -Force; Start-Sleep -Seconds 1; Ok "$(@($running).Count) laufende(s) AutoEdit-Backend(s) beendet" }
$appDir = Join-Path $InstallDir "app"
if (Test-Path $appDir) { Remove-Item $appDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $appDir | Out-Null
Copy-Item (Join-Path $SourceDir "autoedit") $appDir -Recurse
Copy-Item (Join-Path $SourceDir "requirements*.txt") $appDir
$venv = Join-Path $InstallDir "venv"
if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) { & $pyExe -m venv $venv }
$vpy = Join-Path $venv "Scripts\python.exe"
& $vpy -m pip install --upgrade pip wheel | Out-Null
& $vpy -m pip install -r (Join-Path $appDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "Bibliotheken konnten nicht installiert werden." "Internetverbindung prüfen, Log: $LogFile" }
Ok "Basisbibliotheken"
if ($useCuda) {
  # RTX 50xx (Blackwell, sm_120) braucht CUDA 12.8-Builds von PyTorch
  & $vpy -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
  if ($LASTEXITCODE -ne 0) { Warn "CUDA-PyTorch nicht installiert – CLIP läuft auf der CPU." } else { Ok "PyTorch CUDA 12.8" }
  & $vpy -m pip install -r (Join-Path $appDir "requirements-gpu.txt")
  if ($LASTEXITCODE -ne 0) { Warn "cuBLAS/cuDNN-Pakete fehlen – Whisper läuft auf der CPU." } else { Ok "cuBLAS / cuDNN 9 für Whisper" }
} else {
  & $vpy -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu | Out-Null
}
if (-not $NoClip) { & $vpy -m pip install -r (Join-Path $appDir "requirements-ai.txt"); Ok "CLIP-Inhaltserkennung" }

# ------------------------------------------------------------------ 6. FFmpeg
Step "FFmpeg"
$ffDir = Join-Path $InstallDir "ffmpeg"
if (-not (Test-Path (Join-Path $ffDir "ffmpeg.exe"))) {
  $zip = Join-Path $env:TEMP "ffmpeg.zip"
  Invoke-WebRequest $FfmpegUrl -OutFile $zip
  $tmp = Join-Path $env:TEMP "ffmpeg_x"
  if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
  Expand-Archive $zip $tmp
  New-Item -ItemType Directory -Force -Path $ffDir | Out-Null
  Get-ChildItem $tmp -Recurse -Include ffmpeg.exe, ffprobe.exe | Copy-Item -Destination $ffDir
}
Ok (& (Join-Path $ffDir "ffmpeg.exe") -hide_banner -version | Select-Object -First 1)

# ------------------------------------------------------------------ 7. Plugin
Step "Workflow-Integration-Plugin"
if (Test-Path $PluginDir) { Remove-Item $PluginDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $PluginDir | Out-Null
Copy-Item (Join-Path $SourceDir "plugin\*") $PluginDir -Recurse -Exclude "test", "node_modules"
if ($wiNode) { Copy-Item $wiNode.FullName $PluginDir }
$cfg = @{ python = $vpy; app_dir = $appDir; port = 47615; ffmpeg_dir = $ffDir } | ConvertTo-Json
[IO.File]::WriteAllText((Join-Path $PluginDir "backend.json"), $cfg, (New-Object Text.UTF8Encoding $false))  # UTF-8 ohne BOM
Ok "Plugin installiert: $PluginDir"

# ------------------------------------------------------------------ 8. Modelle
$env:AUTOEDIT_FFMPEG_DIR = $ffDir
$env:PYTHONPATH = $appDir
if (-not $SkipModels) {
  Step "KI-Modelle (Whisper $WhisperModel, Gesichtserkennung, CLIP) – kann einige Minuten dauern"
  $modelArgs = @("-m", "autoedit.cli", "setup-models", "--whisper", $WhisperModel)
  if ($NoClip) { $modelArgs += "--no-clip" }
  & $vpy @modelArgs
  if ($LASTEXITCODE -ne 0) { Warn "Modelle nicht vollständig geladen. Später: '$vpy -m autoedit.cli setup-models'" } else { Ok "Modelle eingerichtet" }
}
& $vpy -c "import json,sys; from autoedit.config import Settings; s=Settings(); s.update({'whisper_model': '$WhisperModel', 'device': '$(if ($useCuda) {'auto'} else {'cpu'})'})"

# ------------------------------------------------------------------ 9. Selbsttest + Deinstallation
Step "Selbsttest"
& $vpy -m autoedit.cli selfcheck | Tee-Object -FilePath (Join-Path $InstallDir "selfcheck.json")
Copy-Item (Join-Path $PSScriptRoot "uninstall.ps1") $InstallDir -Force
$uk = "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AutoEditAI"
New-Item -Path $uk -Force | Out-Null
Set-ItemProperty $uk DisplayName "AutoEdit AI"
Set-ItemProperty $uk DisplayVersion "1.2.1"
Set-ItemProperty $uk Publisher "AutoEdit AI"
Set-ItemProperty $uk InstallLocation $InstallDir
Set-ItemProperty $uk UninstallString "powershell -ExecutionPolicy Bypass -File `"$InstallDir\uninstall.ps1`""
Ok "Deinstallation registriert (Apps & Features)"

Write-Host "`nFertig." -ForegroundColor Green
Write-Host "WICHTIG: In Resolve unter  Einstellungen > System > Allgemein > 'Externe Skriptsteuerung verwenden'  'Lokal' wählen,"
Write-Host "Resolve neu starten und dann  Workspace > Workflow Integrations > AutoEdit AI  öffnen."
Write-Host "Protokoll: $LogFile"
