# Technische Dokumentation – Architektur

## Überblick

```
DaVinci Resolve Studio
 └─ Workspace › Workflow Integrations › AutoEdit AI
      Electron-Plugin (plugin/)              ← UI, läuft im Electron von Resolve
        main.js  ── startet ──►  Python-Backend (autoedit/server.py, 127.0.0.1, Token)
        preload.js (IPC-Brücke)        │
        renderer/ (UI, 10 Bereiche)    ├─ Analyse / KI / Planung / Audio (lokal, GPU)
                                       └─ Resolve-Scripting-API (fusionscript)  ──► Timeline, Render
```

**Warum diese Aufteilung?** Resolve stellt im Plugin eine Electron-Umgebung bereit. Die KI-Bibliotheken (PyTorch,
CTranslate2, OpenCV, librosa) gibt es aber nur für Python. Deshalb steuert das Backend Resolve über die offizielle
Python-Scripting-API, also dieselben Objekte wie die JavaScript-API des Plugins. Jedes Python-Modul lässt sich so ohne
Resolve testen. Die UI spricht nicht direkt mit dem Netzwerk: alle Aufrufe laufen über IPC zum Hauptprozess und von
dort per HTTP an `127.0.0.1`, abgesichert mit einem Token, das bei jedem Start neu erzeugt wird.

## Ordnerstruktur

```
autoedit/
  models.py            Datenmodell (Shot, MusicAnalysis, Transcript, EditPlan …) – JSON-serialisierbar
  config.py            Einstellungen, Pfade, 20 Schnittprofile, Benutzerprofile
  errors.py            Fehlerklassen mit Meldung und Lösungsvorschlag
  gpu.py               Hardware-Erkennung, VRAM-Fallback, CUDA-DLLs (Windows)
  media/probe.py       ffprobe, Frame-/Audio-Dekodierung über FFmpeg-Pipe, Proxies
  media/cache.py       Analyse-Cache (Dateipfad, Grösse, Änderungszeit)
  vision/              Szenen, Bewegung/Drohne, Qualität, Gesichter, CLIP, Bewertung
  audio/music.py       BPM, Beats, Downbeats, Abschnitte, Drops, Breaks, Stimmung
  audio/speech.py      VAD, faster-whisper, Dialekt-Prompts, Unsicherheitsmarkierung
  audio/diarize.py     Sprechererkennung (lokal / pyannote)
  audio/post.py        Sprachoptimierung, Loudness, Ducking-Musikbett, Clipping
  audio/library.py     Musikbibliothek, Ranking, Epidemic-Sound-Suchbeschreibung
  text/                Textschnitt, Untertitel, Caption-Renderer, Freitext, Highlights
  edit/montage.py      Beat-Sync-Planer (Auto Cut, Drohne, Speed-Ramps, Übergänge)
  edit/interview.py    Interview, Multicam-Sync, Wechsel nach aktivem Sprecher
  edit/youtube.py      Storytelling, B-Roll nach Stichworten
  edit/reels.py        9:16, Reframing, Highlights, Hook
  edit/color.py        Farbvorschläge → CDL
  resolve/connection.py  Verbindung, Media-Pool-Index, Dashboard-Daten
  resolve/builder.py   EditPlan → Timeline, Backup, Journal, Undo, Untertitel, CDL
  resolve/fcpxml.py    FCPXML 1.9 (Retime, Blenden, verbundene Clips)
  resolve/render.py    Exportprofile, Renderwarteschlange
  pipeline.py          Abläufe A–E, Zusatzdateien, Ergebnis-JSON
  server.py            lokale JSON-API und Aufträge mit Fortschritt
  cli.py               selfcheck, setup-models, run, transcribe
plugin/                manifest.xml, main.js, preload.js, renderer/
installer/             install.ps1, uninstall.ps1, AutoEditAI.iss, build_installer.ps1
tests/                 pytest-Suite, synthetische Medien, Resolve-API-Attrappe
docs/                  diese Dokumentation
```

## Datenfluss (ein Auftrag)

1. **Regeln**: Profil + Freitext (`text/instructions.py`) + explizite Angaben (Dauer, Anzahl) ergeben `rules`.
2. **Analyse** (`vision/analyzer.py`): Jede Datei wird *einmal* dekodiert, mit 5 Bildern/s bei 384 px Breite. Pro Bild
   werden Histogramm, Schärfe, Belichtung, Farbe, Komposition, Himmel, Linien, Bewegung, Gesichter und (1×/s) Personen
   berechnet. Daraus entstehen Szenen mit Bewegungsklasse, Einstellungsgrösse, Typ, Beschreibung, Interessenkurve,
   bestem Moment, Hash und Bewertung. Das Ergebnis wird gecacht.
3. **Sprache** (falls nötig): VAD, Whisper mit Wort-Zeitstempeln, Sprecherzuordnung.
4. **Musik**: angegebene Datei oder Bibliothek (Ordner, Epidemic, Media Pool) → Ranking. Gibt es keinen passenden Titel,
   entsteht eine Suchbeschreibung.
5. **Planung** (`edit/*`) → `EditPlan`: Clips mit Quell-In/Out, Timeline-Position, Spur, Geschwindigkeit, Blende,
   Pan/Zoom, Rolle; dazu Marker, Untertitel, Farbvorschläge und das Protokoll der Schnittentscheidungen.
6. **Zusatzdateien** (`pipeline.render_assets`): optimierte Sprachspur, abgesenktes Musikbett, SRT,
   Caption-Overlay, FCPXML, plan.json. Alles landet in `%LOCALAPPDATA%\AutoEditAI\jobs\<id>`.
7. **Timeline** (`resolve/builder.py`): Backup, Bin, neue Timeline, Spuren, Clips, Eigenschaften, Marker, Untertitel,
   Journal.

## Wichtige Entscheidungen

| Entscheidung | Begründung |
|---|---|
| Analyse mit niedriger Auflösung und einmaligem Dekodieren | 4K-Material wird von FFmpeg (mit `-hwaccel auto`, also NVDEC) direkt auf 384 px skaliert. Das spart RAM und Zeit, die Messgenauigkeit reicht. |
| Analyse und Planung getrennt | Ein Profilwechsel braucht keine neue Analyse (Cache). Jeder Planer ist mit synthetischen Szenen testbar. |
| Eigenes Musikbett statt Lautstärke-Automation | Die API kann keine Lautstärke setzen. Ein gerendertes Bett ist sample-genau, nachvollziehbar und bleibt in Resolve bearbeitbar. |
| FCPXML nur bei Retime/Blenden, mit Prüfung | Der API-Weg ist zuverlässiger, FCPXML überträgt aber mehr. Ein Zählabgleich nach dem Import verhindert halbe Ergebnisse. |
| Keine Textnormalisierung | Vorgabe „wortgetreu“. Jede Veränderung des Wortlauts wäre eine stille Verfälschung. |
| Nur neue Timelines + Backup + Journal | Originalmedien und bestehende Arbeit bleiben unberührt, Rückgängig ist jederzeit möglich. |

## Schnittlogik (Auszug `edit/montage.py`)

- **Tempo** pro Zeitpunkt ergibt sich aus der Musikenergie der nächsten 2 s, dem Abschnitt (Aufbau beschleunigt,
  Break/Intro/Outro beruhigt), der Nähe zu einem Drop und dem Grundtempo des Profils. Daraus folgt ein Bereich für die
  Schnittlänge: 0,3–0,8 s, 0,8–2 s, 2–4 s oder 4–8 s.
- **Szenenwahl** bewertet Qualität, Passung von Bewegung zu Musikenergie, Rolle (Einstieg = Totale bzw. Reveal,
  Ende = Pull-out/Aufstieg, Drop/Höhepunkt = reservierte Top-Szenen), Abwechslung bei der Einstellungsgrösse,
  Bewegungskontinuität, Wiederholungen derselben Quelle und Chronologie (Storytelling).
- **Länge** richtet sich nach dem Bedarf der Szene: Bewegungen sollen sichtbar bleiben. Danach wird auf einen Beat
  gerastert (Downbeat bei längeren Szenen), auf einen Drop wird immer exakt geschnitten.
- **Zeitlupe** nur bei Material mit ≥ 47 fps. **Speed-Ramp** nur bei ruhiger Kamerabewegung vor einem Drop oder in
  einem Aufbau.
- **Musik** wird so auf die Timeline gelegt, dass das Video mit dem echten Songende endet. Ist der Song zu lang, wird
  Intro und Ende auf Downbeats zusammengeschnitten (Option B).

## Schnittstellen der lokalen API (Auszug)

| Methode und Pfad | Zweck |
|---|---|
| `GET /api/status` | Version, Hardware, Resolve-Verbindung |
| `GET /api/project` | Dashboard: Projekt, Medien, Dauer |
| `POST /api/jobs` | Auftrag (Dateien, Profil, Beschreibung, Dauer, Musik) → Job-ID |
| `GET /api/jobs/<id>` | Fortschritt und Ergebnis |
| `POST /api/transcribe`, `/api/interview/edit`, `/api/subtitles/export` | Interview und Untertitel |
| `POST /api/music/analyze`, `/api/music/library` | Beat-Indikator, Musikauswahl |
| `POST /api/build`, `/api/undo`, `/api/color/apply` | Timeline erstellen, rückgängig machen, CDL anwenden |
| `POST /api/export`, `GET /api/export/status` | Rendern |
| `GET/POST /api/settings`, `/api/profiles` | Einstellungen und Profile |

## Abhängigkeiten

| Paket | Zweck | Lizenz |
|---|---|---|
| numpy, scipy, scikit-learn | Numerik, Clustering | BSD |
| opencv-python-headless < 5 | Bildanalyse (Haar/HOG/YuNet sind in 5.x nicht mehr im Hauptmodul) | Apache-2.0 |
| librosa, soundfile | Musikanalyse, Audio-I/O | ISC / BSD |
| faster-whisper (CTranslate2) | Spracherkennung | MIT |
| pillow | Caption-Rendering | HPND |
| torch (cu128), transformers | optional: CLIP | BSD / Apache-2.0 |
| nvidia-cublas-cu12, nvidia-cudnn-cu12 | CUDA-Laufzeit für Whisper unter Windows | NVIDIA EULA |
| FFmpeg (BtbN-Build, GPL) | Dekodierung, Audio, ProRes | GPL |
| Electron (von Resolve bereitgestellt) | UI | MIT |
| Modelle: Whisper large-v3 (MIT), YuNet (MIT), CLIP ViT-B/32 (MIT) | lokal | |
