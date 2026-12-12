# AutoEdit AI – KI-Auto-Editor für DaVinci Resolve Studio

AutoEdit AI analysiert Videomaterial lokal auf der GPU, plant einen Schnitt wie ein Editor und erstellt daraus eine
**normale, bearbeitbare DaVinci-Resolve-Timeline**: mit Beat-Sync, Musik, Interview-Schnitt, schweizerdeutschen
Untertiteln, Reels im Format 9:16 und Export über die Render-Warteschlange von Resolve.

Geöffnet wird es in Resolve über **Workspace › Workflow Integrations › AutoEdit AI**.

## Funktionen

| Bereich | Was passiert |
|---|---|
| **Analyse** | Videos und Fotos (JPEG/PNG/HEIC, EXIF-Drehung). Szenenwechsel, Kamera- und Drohnenbewegung (Vor/Zurück, Steigen/Sinken, Orbit, Reveal, Top-Down, Seitwärts, Verfolgung), Wackeln, Schärfe, Belichtung, Komposition, Gesichter/Personen, Nah/Total, Duplikate, interessante Momente, optional Inhaltsbeschreibung (CLIP). Qualitätsbewertung pro Szene |
| **Auto Cut** | Auswahl der besten Szenen, Aussortieren schlechter Aufnahmen, Dramaturgie (Einstieg, Aufbau, Drop, Höhepunkt, Abschluss), Schnittlänge nach Musikenergie (0,3–8 s), Schnitte auf Beats/Takte, sparsame Übergänge |
| **Music & Beat Sync** | BPM, Beats, Takte, Abschnitte, Drops, Breaks, Höhepunkt, Ende, Stimmung, Tonart. Beat-Indikator und Timeline-Marker. Musikauswahl aus Ordnern, Epidemic-Downloads und Media Pool. Kürzen auf Downbeats, Fades |
| **Drone Editor** | Bewegungen werden nicht abgeschnitten, natürliche Speed-Ramps nur wo sinnvoll, Zeitlupe nur bei HFR-Material, Farbvorschläge als CDL (nicht destruktiv) |
| **Interview Editor** | faster-whisper mit Wortzeitstempeln, Dialekt-Prompts (Basel, Bern, Zürich, Luzern, St. Gallen), keine Übersetzung oder Normalisierung, unsichere Wörter markiert, Sprechererkennung, Textschnitt, Entfernen von Pausen, Füllwörtern und Stotterern unter Erhalt des Sinns, Multicam-Wechsel nach Sprecher |
| **Untertitel** | wortgenau, klassisch (Untertitelspur), dynamisch/Social mit Wort-Highlight bzw. Pop als Alpha-Overlay, Stil frei einstellbar, SRT/VTT |
| **YouTube Editor** | Hook › Intro-Montage › Hauptteil › B-Roll nach Stichworten › Abschluss, Musik wird unter Sprache abgesenkt, 8 Profile |
| **Reels & Shorts** | 1080×1920, Reframing auf die sprechende Person, Highlights an Satzgrenzen, Hook, Endsequenz, Beat-Montage, 8 Profile |
| **Audio** | Rauschminderung, zweistufige Lautheitsnormalisierung, Clipping-Erkennung, Ducking-Musikbett, getrennte Pegel (Originalton, Sprache, Musik, SFX) |
| **Export** | YouTube 4K/1080p, Reels H.264/H.265, Individuell. Native Resolve-Renderjobs, NVENC |
| **Sicherheit** | Originale werden nie verändert, immer neue Timeline, Projekt-Backup (.drp) davor, Rückgängig, lokale Verarbeitung |

## Schnellstart

1. Installieren: `AutoEditAI-Setup-1.0.0.exe` oder `installer\install.ps1`, siehe [docs/INSTALLATION.md](docs/INSTALLATION.md).
2. In Resolve: *Einstellungen › System › Allgemein › Externe Skriptverwendung = Lokal*.
3. Projekt öffnen › *Workspace › Workflow Integrations › AutoEdit AI* › Profil wählen › **Projekt starten**.

Kommandozeile (ohne UI):
```
python -m autoedit.cli selfcheck
python -m autoedit.cli run clip1.mp4 clip2.mp4 song.wav --profile cinematic_drone --duration 60
python -m autoedit.cli transcribe interview.mp4 --dialect basel --srt interview.srt
```

## Epidemic Sound – ehrliche Einordnung

Für Plugins von Drittanbietern gibt es keine öffentliche Schnittstelle zum Epidemic-Sound-Plugin. AutoEdit AI greift
weder auf das Plugin noch auf dessen Dateien oder Login-Daten zu. Stattdessen:

- Aus der Videoanalyse wird eine **Suchbeschreibung** erzeugt (Stimmung, Genre, BPM, Länge, Verlauf). Sie lässt sich
  mit einem Klick kopieren und im Epidemic-Plugin einfügen oder auf epidemicsound.com öffnen.
- Der **Epidemic-Downloadordner** und Titel im Media Pool werden automatisch eingelesen, bewertet und beim Schnitt
  verwendet.

Details: [docs/MACHBARKEIT.md](docs/MACHBARKEIT.md).

## Dokumentation

| Dokument | Inhalt |
|---|---|
| [docs/MACHBARKEIT.md](docs/MACHBARKEIT.md) | Technische Machbarkeitsanalyse: was direkt, indirekt oder nur eingeschränkt möglich ist |
| [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md) | Architektur, Module, Datenfluss, Entscheidungen, Abhängigkeiten |
| [docs/INSTALLATION.md](docs/INSTALLATION.md) | Installation, Resolve-Einstellung, Modelle, Deinstallation, Fehlerbehebung |
| [docs/BENUTZERHANDBUCH.md](docs/BENUTZERHANDBUCH.md) | Bedienung aller Bereiche, Profile, Freitext, Spurbelegung |
| [docs/TESTBERICHT.md](docs/TESTBERICHT.md) | Tatsächlich ausgeführte Tests, Ergebnisse und offene Abnahmetests |

## Projektstruktur

```
autoedit/    Python-Backend (Analyse, KI, Schnittplanung, Resolve-Anbindung, lokale API)
plugin/      Workflow-Integration-Plugin (Electron-UI)
installer/   install.ps1, uninstall.ps1, Inno-Setup-Skript
tests/       pytest-Suite mit synthetischen Testmedien und einer Resolve-API-Attrappe
docs/        Dokumentation
```

## Entwicklung und Tests

```
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
pytest tests -v
cd plugin && node --test test/*.test.js
```

Die Tests erzeugen ihr Testmaterial selbst mit FFmpeg und NumPy: Kameraschwenks, Zoom, Wackeln, Unschärfe, Musik mit
bekanntem Tempo und Drop, Sprache. Damit sind die Ergebnisse nachvollziehbar.

## Bekannte Grenzen

- **Schweizerdeutsch**: Whisper kann trotz Dialekt-Prompts hochdeutsche Formen ausgeben. Unsichere Wörter werden
  markiert und lassen sich im Transkript korrigieren. Eine wirklich wortgetreue Dialekt-Transkription braucht ein
  feinabgestimmtes Modell, das in den Einstellungen als Ordner eingetragen werden kann.
- Die Resolve-API kann Lautstärke und Geschwindigkeit nicht setzen. Lösung: gerenderte Audiospuren und FCPXML-Import
  für Speed-Ramps und Blenden.
- Soundeffekte werden nicht automatisch platziert (Spur A4 ist vorbereitet).
- Die `.exe` muss unter Windows mit Inno Setup gebaut werden (`installer\build_installer.ps1`).

## Lizenzen von Drittkomponenten

FFmpeg (GPL-Build), faster-whisper (MIT), Whisper-Modelle (MIT), OpenCV (Apache-2.0), librosa (ISC), PyTorch (BSD),
CLIP (MIT), YuNet (MIT). Siehe [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md#abhängigkeiten).
