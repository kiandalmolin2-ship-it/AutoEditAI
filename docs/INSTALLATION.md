# Installationsanleitung (Windows 11)

## Voraussetzungen

| | Minimum | Empfohlen (Zielsystem) |
|---|---|---|
| Windows | 11, 64 Bit | 11, 64 Bit |
| DaVinci Resolve | **Studio** 18.5 | Studio 19/20 (aktuell) |
| GPU | – (CPU-Modus möglich) | NVIDIA RTX 5070 Ti, aktueller Studio-Treiber (≥ 570) |
| RAM | 16 GB | 32 GB |
| Speicher | 15 GB frei | 30 GB frei (Modelle ≈ 6 GB, Cache, Zusatzdateien) |
| Internet | für die Installation | – (danach läuft alles lokal) |

Die kostenlose Resolve-Version unterstützt keine Workflow-Integrations und keine externe Skriptsteuerung.

## Variante 1: Setup-Programm

1. `AutoEditAI-Setup-1.0.0.exe` ausführen (fragt nach Administratorrechten).
2. Optionen wählen: „KI-Modelle jetzt laden“ (empfohlen) und „CLIP-Inhaltserkennung“ (empfohlen, ≈ 2 GB).
3. Das Setup ruft `install.ps1` auf. Fortschritt und Prüfergebnisse erscheinen im Konsolenfenster, das Log liegt unter
   `%TEMP%\AutoEditAI_install.log`.

> Die `.exe` wird mit Inno Setup gebaut und muss einmal **unter Windows** erzeugt werden:
> `powershell -ExecutionPolicy Bypass -File installer\build_installer.ps1`. Das Skript installiert Inno Setup bei
> Bedarf über winget. Das Ergebnis liegt in `dist\`.

## Variante 2: Skript direkt

PowerShell **als Administrator** im entpackten Projektordner:

```
powershell -ExecutionPolicy Bypass -File installer\install.ps1
```

Optionen: `-InstallDir "D:\AutoEdit AI"`, `-Cpu` (ohne CUDA), `-SkipModels`, `-NoClip`,
`-WhisperModel large-v3-turbo` (schneller, etwas ungenauer).

## Was die Installation tut

1. **Systemprüfung**: Windows-Build, RAM, freier Speicher.
2. **Resolve**: `Resolve.exe` und Version (≥ 18) prüfen, `fusionscript.dll` (Scripting-API) und
   `WorkflowIntegration.node` suchen. Das installierte Epidemic-Sound-Plugin wird nur *erkannt*, nie verändert.
3. **GPU**: NVIDIA-Karte und Treiber (`nvidia-smi`).
4. **Python 3.12** privat im Installationsordner. Das System-Python bleibt unberührt.
5. **Bibliotheken** in einer eigenen Umgebung (venv): Basispakete, PyTorch mit **CUDA 12.8** (nötig für RTX 50xx),
   cuBLAS/cuDNN für Whisper, optional CLIP.
6. **FFmpeg** (GPL-Build) im Installationsordner.
7. **Plugin** nach `%ProgramData%\Blackmagic Design\DaVinci Resolve\Support\Workflow Integration Plugins\AutoEdit AI`,
   dazu `backend.json` mit den Pfaden.
8. **KI-Modelle**: Whisper (`large-v3`), YuNet-Gesichtserkennung, CLIP, gespeichert unter `%LOCALAPPDATA%\AutoEditAI\models`.
9. **Selbsttest** (`selfcheck.json` im Installationsordner) und Eintrag unter „Apps & Features“.

## Einmalige Einstellung in Resolve

**DaVinci Resolve › Einstellungen › System › Allgemein › „Externe Skriptverwendung“ = „Lokal“**, danach Resolve neu
starten. Ohne diese Einstellung kann das Backend keine Timeline anlegen. Das Plugin meldet das mit einem Hinweis.

## Start

Resolve öffnen, Projekt laden, dann **Workspace › Workflow Integrations › AutoEdit AI**. Das Plugin startet das
lokale Backend selbst. Beim ersten Start dauert das wegen der Modellinitialisierung etwa 5–15 s.

## Modelle später laden oder wechseln

```
"C:\Program Files\AutoEdit AI\venv\Scripts\python.exe" -m autoedit.cli setup-models --whisper large-v3
```

Die Modelle werden aus offiziellen Quellen geladen (Hugging Face für Whisper/CLIP, GitHub `opencv_zoo` für YuNet).

## Optional

- **pyannote-Sprechererkennung** (genauer bei vielen Sprechern): in *Einstellungen* einen Hugging-Face-Token eintragen
  und die Modellbedingungen von `pyannote/speaker-diarization-3.1` auf huggingface.co akzeptieren. Ohne Token läuft die
  eingebaute lokale Sprechererkennung.
- **Claude-API für Freitext** (optional, kostenpflichtig): API-Schlüssel in *Einstellungen*. Ohne Schlüssel versteht
  der eingebaute Regel-Parser deutsche und englische Anweisungen.

## Deinstallation

„Apps & Features › AutoEdit AI › Deinstallieren“ oder `uninstall.ps1` (als Administrator) im Installationsordner.
Entfernt werden Programm, Python, Bibliotheken, FFmpeg und Plugin. Die Benutzerdaten unter
`%LOCALAPPDATA%\AutoEditAI` (Profile, Einstellungen, Backups, Analyse-Cache, Modelle, Zusatzdateien) bleiben erhalten.
Sie werden nur mit `uninstall.ps1 -RemoveUserData` gelöscht. Resolve-Projekte und Medien bleiben immer unberührt.

## Fehlerbehebung

| Meldung | Lösung |
|---|---|
| „DaVinci Resolve ist nicht erreichbar“ | Resolve starten, „Externe Skriptverwendung = Lokal“, Resolve neu starten |
| „Kein Projekt geöffnet“ | Projekt im Projektmanager öffnen |
| „GPU nicht verfügbar“ / CUDA-Fehler | NVIDIA-Studio-Treiber aktualisieren. AutoEdit schaltet automatisch auf die CPU um |
| „Zu wenig Grafikspeicher“ | Wechselt automatisch auf ein kleineres Whisper-Modell und `int8`. Andere GPU-Programme schliessen |
| „KI-Modell nicht verfügbar“ | `setup-models` (siehe oben) mit Internetverbindung ausführen |
| Plugin fehlt im Menü | Ordner unter `%ProgramData%\…\Workflow Integration Plugins\AutoEdit AI` prüfen, Resolve neu starten |
| Backend startet nicht | `backend.json` im Plugin-Ordner prüfen. Log: `%LOCALAPPDATA%\AutoEditAI\logs\backend.log` |
