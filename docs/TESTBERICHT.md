# Testbericht

Stand: 12.12.2026. Dieser Bericht enthält **nur tatsächlich ausgeführte Tests**. Was in der Entwicklungsumgebung
nicht ausgeführt werden konnte, steht getrennt unter „Offene Abnahmetests“.

## Testumgebung

- Linux-Container (keine GPU, kein Windows, kein DaVinci Resolve), Python 3.13, Node.js 22, FFmpeg.
- Python-Pakete gemäss `requirements.txt`, darunter opencv-python-headless 4.x, librosa, faster-whisper.
- **Testmedien werden von den Tests selbst erzeugt** (`tests/media_gen.py`), damit das Soll-Ergebnis bekannt ist:
  Kameraschwenks in bekannte Richtungen, Zoom, statische Bilder, geschnittene Clips mit bekannten Schnittzeitpunkten,
  Unschärfe, Über-/Unterbelichtung, 24/25/30/50/60 fps, 1080p, 4K, 9:16, Zeitlupe (HFR), Musik mit bekanntem Tempo
  (96 und 120 BPM), Takt, Drop und Stille am Ende, sprachähnliche Signale mit bekannten Sprechzeiten und zwei
  Tonhöhen (zwei Sprecher), Rauschen, übersteuerte Audiodateien, beschädigte Dateien.
- **DaVinci Resolve** wird durch `tests/fake_resolve.py` ersetzt. Diese Attrappe bildet die *dokumentierten*
  API-Aufrufe nach (MediaPool, Timeline, AppendToTimeline mit clipInfo, Spuren, Marker, Render-Jobs …) und prüft deren
  Argumente. Sie beweist, dass AutoEdit die API korrekt aufruft, aber **nicht**, wie Resolve selbst darauf reagiert.
- **Whisper**: Das Modell konnte im Container nicht geladen werden (huggingface.co nicht erreichbar). Die
  Transkription ist deshalb in den Tests **simuliert**: Ein Ersatzobjekt liefert die Wörter, die ein Modell liefern
  würde. Getestet werden alle Schritte vor und nach dem Modell, z. B. Decoding-Optionen, Dialekt-Prompt, keine
  Normalisierung, Unsicherheitsmarkierung, Sprecher, Schnitt und Untertitel. **Die Erkennungsqualität von Whisper für
  Schweizerdeutsch selbst ist nicht getestet.**

## Ergebnis des Gesamtlaufs

```
pytest tests -v                          → 80 passed, 3 warnings in 222.41s
pytest tests/test_scenarios.py -k C2     → 1 passed in 126.22s  (danach hinzugefügt, separat ausgeführt)
npm test (Plugin, node --test)           → 2 passed, 0 failed
```

Insgesamt 81 Python-Tests und 2 JavaScript-Tests, alle bestanden.

Die 3 Warnungen sind `RuntimeWarning: invalid value encountered in cast` aus numba/librosa bei der lokalen
Sprechererkennung (Tonhöhenschätzung auf stillen Abschnitten). Sie beeinflussen das Ergebnis nicht, die betroffenen
Tests prüfen die Sprecherzuordnung und bestehen.

| Datei | Tests | Inhalt |
|---|---|---|
| test_media_vision.py | 18 | Framerates 24–60, 1080p/4K/9:16, Fehler bei defekten oder fehlenden Dateien, Abtastrate, Szenenwechsel (±1 Analysebild), Bewegungsrichtungen, Unschärfe und Belichtung, Duplikate, Cache, 4K und Zeitlupe |
| test_audio.py | 14 | BPM und Beat-Phase, Drop, Musikende mit Stille, beschädigtes Audio, VAD mit und ohne Rauschen, Dialektwörter unverändert, Whisper-Aufruf (task=transcribe, Dialekt-Prompt), 2-Sprecher-Diarisierung, Musikbett mit Ducking und Fades, Lautheit, Clipping |
| test_text.py | 17 | Pausen kürzen ohne Inhaltsverlust, Stotterer, Wiederholungen, Füllwörter, Duplikate und unsichere Wörter nur als Vorschlag, Benutzer-Auswahl, Zeit-Mapping, wortgetreue Schweizer Untertitel, Timing ohne Überlappung, Sprecherwechsel, Social-Modus, SRT, Freitext-Beispiele aus der Vorgabe, Highlights an Satzgrenzen, Caption-Overlay (Alpha, Dauer, Pop), effektive Highlight-Länge |
| test_editing.py | 10 | Schnitte auf Beats (±1 Frame), Tempo folgt Musikenergie, schlechte Szenen ausgeschlossen und keine Wiederholungen, Drohnenbewegungen nicht abgeschnitten, Speed-Ramps nur bei ruhigen Bewegungen bzw. HFR, Song-Ende, Reframing folgt Gesicht, Audio-Sync zweier Kameras, FCPXML-Struktur, Musikfenster für das YouTube-Intro |
| test_resolve.py | 7 | Spuren, Frames und Namen, Wiederverwendung vorhandener Medien, eindeutige Timeline-Namen, Pan-Begrenzung bei 9:16, Meldung bei Retime ohne FCPXML, fehlende Medien, Untertitel und Rückgängig, Render-Warteschlange |
| test_server.py | 6 | Token-Schutz, Profile und Einstellungen, verständliche Fehlermeldungen ohne Resolve, Freitext-Endpunkt, Auftragsablauf mit Fehlerfall, Musikanalyse-Endpunkt |
| test_scenarios.py | 9 | Abnahmeszenarien, siehe unten |

## Abnahmeszenarien (Definition von Fertig)

Alle Szenarien laufen die **komplette Pipeline**: echte Analyse der erzeugten Videos und der Musik, Planung,
Zusatzdateien (FFmpeg) und Timeline-Aufbau gegen die Resolve-Attrappe.

| Szenario | Ergebnis | Was geprüft wird |
|---|---|---|
| **A** Drohnenvideo, 20 Clips, Cinematic Drone, 60 s | bestanden | Länge 55–66 s, ≥ 8 verschiedene Szenen, unscharfer Clip aussortiert, BPM 96 ± 2 erkannt, Drop-Marker, Video auf V1 und Musik auf A3, FCPXML und Musikbett erzeugt |
| **A2** ohne lokale Musik | bestanden | Musikvorschlag zur Bestätigung, Suchbeschreibung „cinematic…“, Link auf epidemicsound.com, Schnittplan trotzdem erstellt |
| **A3** Epidemic-Downloadordner | bestanden | Titel aus dem Epidemic-Ordner wird gefunden, bewertet und verwendet |
| **B** Baseldeutsches Interview, 2 Sprecher | bestanden | Sprecherwechsel S1/S2 korrekt, Untertitel enthalten „Jo, mir gönd hüt zäme uf Basel und lueged, was mir dört chönd mache.“ wörtlich, kein Inhaltswort entfernt (nur der Stotterer „Ich ich“), lange Pausen gekürzt, Marker für unsichere Wörter, SRT und optimierte Sprachspur, Untertitelspur |
| **C** YouTube-Video ohne Sprachmaterial | bestanden | Länge im Zielbereich. Protokoll meldet ehrlich „Kein Sprachmaterial“ statt erfundener Inhalte, Timeline erstellt |
| **C2** YouTube mit Interview und B-Roll (11 Dateien) | bestanden | Hook und Intro-Montage vorhanden, Sprache auf A2, Intro-Schnitte liegen auf Beats der dort tatsächlich laufenden Musik (±0,05 s), Untertitel, Timeline |
| **D** Reels aus Gespräch, 2 Clips | bestanden | 1080×1920, 8–30 s, Social-Untertitel mit ≤ 3 Wörtern je Einblendung, Caption-Overlay, 2 Timelines |
| **D2** Reels aus Montage | bestanden | 2 Reels, das zweite nutzt überwiegend anderes Material |
| **E** Ein-Klick (auto_cut), Musik liegt zwischen den Videos | bestanden | Audiodatei automatisch als Musik erkannt, Timeline mit Clips erstellt |

### Im Abschlusslauf gefundene und behobene Fehler

1. **Reels zu kurz** (Szenario D: 7,2 s statt mindestens 8 s): Die Highlight-Länge wurde *vor* dem Entfernen der
   Pausen gemessen. Jetzt zählt die effektive Länge nach dem Pausenschnitt. Neuer Unit-Test.
2. **Untertitel-Animation „pop“**: wurde in der UI angeboten, war aber nicht umgesetzt. Jetzt implementiert: Das
   gesprochene Wort wird farbig und rund 18 % grösser dargestellt. Neuer Unit-Test.
3. **YouTube-Intro nicht auf Musik ausgerichtet**: Die Intro-Montage plante ihre Schnitte auf einem anderen
   Musikabschnitt als dem, der im Musikbett an dieser Stelle läuft. Jetzt wird exakt das laufende Musikfenster
   verwendet. Neuer Unit-Test und neues Szenario C2.

## Weitere manuelle Prüfungen (ausgeführt)

- **Benutzeroberfläche** im Chromium-Browser gegen das echte Backend (ohne Resolve): Alle 10 Bereiche laden, der
  Drohnen-Workflow läuft durch (Fortschritt, Vorschau, Beat-Indikator, Schnittentscheidungen). Einziger
  Konsolenfehler: die erwartete Meldung „Resolve nicht verbunden“ (HTTP 400 bei `/api/project`).
- **End-to-End per Kommandozeile**: Drohnenlauf mit Musik in 4,1 s. FCPXML und Musikbett werden erzeugt.

## Offene Abnahmetests (auf dem Zielsystem durchzuführen)

Diese Punkte **konnten hier nicht ausgeführt werden** und sind **nicht** als bestanden zu betrachten:

| # | Test | Erwartung |
|---|---|---|
| 1 | `install.ps1` bzw. Setup-`.exe` auf Windows 11 | Alle Schritte „OK“, `selfcheck.json` mit GPU = RTX 5070 Ti, Whisper-Modell vorhanden |
| 2 | Plugin erscheint unter *Workspace › Workflow Integrations* | Fenster öffnet sich, Statuspunkt „Resolve verbunden“ |
| 3 | Dashboard mit echtem Projekt | Projektname, Medienanzahl und Gesamtdauer stimmen |
| 4 | Szenario A mit echten 20 Drohnenclips | Timeline mit benannten Spuren V1–V4/A1–A4, Clips auf Beats, Musik auf A3, Projekt speichern, schliessen und wieder öffnen funktioniert |
| 5 | FCPXML-Import (Speed-Ramps, Blenden) | Retime und Blenden sichtbar. Bei Abweichung meldet AutoEdit den API-Fallback |
| 6 | Szenario B mit echtem Baseldeutsch, 15 min, 2 Personen | **Qualität der Dialekt-Transkription** stichprobenartig prüfen (Wortlaut, nicht übersetzt), Sprecherwechsel, Untertitelspur |
| 7 | GPU-Nutzung | Whisper auf CUDA (Taskmanager › GPU), bei VRAM-Mangel automatischer Wechsel auf ein kleineres Modell |
| 8 | Szenario C/C2 mit echtem Vlog-Material | sinnvolle Struktur, B-Roll passend, Musik unter Sprache hörbar abgesenkt |
| 9 | Szenario D/E | 9:16-Timeline, Reframing hält das Gesicht im Bild, Caption-Overlay auf V4 deckungsgleich |
| 10 | Export | Renderjob in Resolve-Warteschlange, NVENC-Codec, Datei abspielbar |
| 11 | Rückgängig, Backup | Timeline und Bin entfernt, `.drp`-Backup unter `%LOCALAPPDATA%\AutoEditAI\backups` |
| 12 | Deinstallation | Plugin und Programm entfernt, Resolve startet normal, Epidemic-Plugin unverändert |

## Tests erneut ausführen

```
pip install -r requirements.txt -r requirements-dev.txt
pytest tests -v
cd plugin && npm test
```
