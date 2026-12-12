# Technische Machbarkeitsanalyse – AutoEdit AI

Stand: Dezember 2026. Grundlage: die offizielle DaVinci-Resolve-Entwicklerdokumentation, die mit Resolve installiert wird
(`%PROGRAMDATA%\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\README.txt` und
`...\Developer\Workflow Integrations\README.txt`), sowie die Dokumentationen von faster-whisper, librosa, OpenCV und FFmpeg.

**Bewertungsskala:** ✅ direkt umsetzbar · 🟡 indirekt bzw. mit Alternative · 🔴 nicht möglich (Alternative beschrieben)

## 1. DaVinci Resolve

| Funktion | Bewertung | Umsetzung in AutoEdit AI |
|---|---|---|
| Plugin unter *Workspace › Workflow Integrations* | ✅ (nur Studio) | Electron-Plugin mit `manifest.xml` im Ordner `Workflow Integration Plugins`. Die native Schnittstelle `WorkflowIntegration.node` liefert Resolve Studio mit. Der Installer kopiert sie ins Plugin. |
| Projekt, Media Pool, Clip-Eigenschaften lesen | ✅ | `ProjectManager`, `MediaPool`, `Folder.GetClipList`, `MediaPoolItem.GetClipProperty` |
| Medien importieren | ✅ | `MediaPool.ImportMedia`. Bereits vorhandene Medien werden über ihren Dateipfad wiederverwendet. |
| Neue Timeline mit Auflösung und Bildrate (auch 9:16) | ✅ | `CreateEmptyTimeline` und `Timeline.SetSetting("useCustomSettings", "timelineResolutionWidth/Height", "timelineFrameRate")` |
| Clips frame-genau auf bestimmte Spuren und Positionen setzen | ✅ (ab 18.x) | `AppendToTimeline([{mediaPoolItem, startFrame, endFrame, mediaType, trackIndex, recordFrame}])` |
| Spuren anlegen und benennen | ✅ | `Timeline.AddTrack`, `SetTrackName` |
| Marker (Beats, Drops, Prüfstellen) | ✅ | `Timeline.AddMarker` |
| Ausschnitt / Zoom (Reframing) | ✅ statisch | `TimelineItem.SetProperty("Pan" / "ZoomX" / "ZoomY")`. Die API kann **keine Keyframes** setzen. Deshalb wird ein Clip geteilt, sobald die Person den Ausschnitt verlässt. |
| Geschwindigkeit / Speed-Ramps | 🟡 | Die API bietet keinen Retime-Aufruf. Deshalb wird FCPXML erzeugt (konstante Geschwindigkeit pro Teilstück) und über `MediaPool.ImportTimelineFromFile` importiert. Die Anzahl der importierten Clips wird geprüft. Schlägt der Import fehl, wird die Timeline über die API mit 100 % gebaut und die betroffenen Stellen werden markiert. |
| Übergänge (Blenden) | 🟡 | Wie oben: über FCPXML `<transition>`. Bei API-Fallback werden die Stellen als Cyan-Marker gesetzt, die Blende fügt man dann mit Strg+T ein. |
| Clip-Lautstärke / Fairlight-Automation | 🔴 per API | Alternative: AutoEdit AI rendert ein **eigenes Musikbett** (sample-genau abgesenkt unter Sprache, mit Fades) und eine optimierte Sprachspur als neue WAV-Dateien. Die Originale bleiben unverändert, die Spuren sind in Resolve normal bearbeitbar. |
| Untertitelspur | ✅/🟡 | SRT über `ImportMedia` importieren und mit `AppendToTimeline` einfügen. Wird das abgelehnt, liegt die SRT im Media Pool und es erscheint ein Hinweis. |
| Animierte Wort-Untertitel (Social) | 🔴 per API | Die API kann Text+ nicht pro Wort animieren. Alternative: ein Overlay-Clip mit Alphakanal (ProRes 4444) auf V4. Zusätzlich gibt es eine editierbare SRT-Spur. |
| Farbvorschläge anwenden | ✅ | `TimelineItem.SetCDL` (ASC-CDL, nicht destruktiv), nur nach Bestätigung |
| Rendern mit nativen Profilen | ✅ | `SetCurrentRenderFormatAndCodec`, `SetRenderSettings`, `AddRenderJob`, `StartRendering`. NVENC wird bevorzugt, wenn Resolve es anbietet. |
| Backup vor Änderungen | ✅ | `ProjectManager.ExportProject` → `.drp` mit Zeitstempel. Es wird immer eine **neue** Timeline erzeugt, bestehende Timelines werden nicht verändert. |
| Rückgängig | ✅ | Ein Journal merkt sich Timeline und Bin. `DeleteTimelines` und `DeleteFolders` entfernen genau diese. |
| Externe Skriptsteuerung | Voraussetzung | Unter *Einstellungen › System › Allgemein › Externe Skriptsteuerung* muss **Lokal** gewählt sein. Diese Einstellung kann und soll der Installer nicht automatisch ändern. |

**Versionen:** Entwickelt für Resolve Studio 18.5 bis 20. Bei älteren Versionen (< 18) fehlen `recordFrame`/`trackIndex` in `AppendToTimeline`, der Installer bricht dann mit einer Meldung ab.
Nicht geklärt ist, ob `endFrame` inklusive oder exklusive gezählt wird (die Dokumentation sagt es nicht). Der Wert ist in den Einstellungen umschaltbar (`append_end_inclusive`, Standard: inklusive) und wird im Abnahmetest geprüft.

## 2. Epidemic Sound

**Ergebnis der Prüfung:** Für Endnutzer gibt es **keine öffentliche Schnittstelle**. Die Epidemic-Sound-API ist nur für vertraglich gebundene Partner zugänglich. Das Resolve-Plugin von Epidemic Sound hat keine dokumentierte Automationsschnittstelle.

AutoEdit AI erfindet deshalb keine API, liest keine Zugangsdaten aus, verändert keine Plugin-Dateien und automatisiert keine fremde Oberfläche. Stattdessen:

1. Der Epidemic-Downloadordner und weitere Musikordner werden durchsucht. Dateien mit dem Muster `ES_<Titel> - <Künstler>` werden als Epidemic-Titel erkannt.
2. **Audio im Resolve Media Pool** wird berücksichtigt (über die dokumentierte Resolve-API). Dort landen auch Titel, die man mit dem Epidemic-Plugin importiert.
3. Jeder Kandidat wird analysiert (BPM, Energie, Stimmung, Drops, Länge, echtes Musikende) und passend zum Material und Profil bewertet.
4. Passt nichts gut genug, erstellt AutoEdit AI eine **präzise Suchbeschreibung** (Begriffe, BPM-Bereich, Mindestlänge, gewünschter Aufbau, instrumental ja/nein). Die Beschreibung lässt sich kopieren oder als Suche auf epidemicsound.com öffnen. Danach genügt ein Klick auf *Musik neu einlesen*.

## 3. Spracherkennung und Schweizerdeutsch

| Thema | Bewertung | Details |
|---|---|---|
| STT mit Wort-Zeitstempeln, lokal, GPU | ✅ | faster-whisper (CTranslate2) large-v3 mit float16 auf der RTX 5070 Ti. Reicht der Grafikspeicher nicht, wird automatisch ein kleineres Modell oder die CPU (int8) genutzt. |
| **Wortgetreues** Schweizerdeutsch | 🟡 **Forschungsstand** | Whisper und die bekannten Schweizer Feintunings (trainiert auf SDS-200 und STT4SG-350) geben meist **Hochdeutsch** aus, weil die Trainingsdaten so beschriftet sind. Eine garantierte wortgetreue Dialekt-Transkription bietet derzeit kein öffentliches Modell. |
| Massnahmen in AutoEdit AI | ✅ | (a) Whisper wird mit einem **Dialekt-Prompt** auf die Dialektschreibweise gelenkt. Es gibt Prompts für Basel, Bern, Zürich, Luzern, St. Gallen und allgemeines Schweizerdeutsch. (b) Eigenes Vokabular und Hotwords. (c) `task="transcribe"`, also nie `translate`. (d) **Keine Nachbearbeitung des Textes**: Wörter werden weder normalisiert noch hinzugefügt, entfernt oder übersetzt. (e) Jedes Wort mit einer Konfidenz unter 55 % wird markiert. (f) Im Transkript-Editor lassen sich Wörter korrigieren, die Zeitstempel bleiben erhalten. (g) Im Feld *Whisper-Modell* kann jedes CTranslate2-Modell eingetragen werden, z. B. ein künftiges dialekttreues Feintuning. |
| Sprechererkennung | ✅ | Lokal und offline über Stimmmerkmale und Clustering. Optional pyannote 3.1 mit eigenem Hugging-Face-Token. |

## 4. Bild- und Audioanalyse

| Funktion | Bewertung | Verfahren |
|---|---|---|
| Szenenwechsel | ✅ | HSV-Histogramm-Distanz mit adaptiver Schwelle, danach frame-genaue Verfeinerung |
| Kamera- und Drohnenbewegung | ✅/🟡 | Lucas-Kanade-Tracking mit Ähnlichkeitstransformation: Schwenk, Neigung, Push-in/Pull-out, Orbit (Zentrum gegen Rand), Verwacklung. Drohnenklassen sind Heuristiken und werden bei Unsicherheit als „Überflug“ eingestuft. |
| Unschärfe, Belichtung, Komposition, Farbe | ✅ | Laplace-Varianz, Histogramm-Clipping, Spectral-Residual-Saliency, Colorfulness |
| Gesichter und Personen | ✅ | YuNet (DNN) oder Haar als Fallback, HOG für Personen. Gesichter werden **nur erkannt, nicht identifiziert**, es werden keine biometrischen Daten gespeichert. |
| Sprechende Person | ✅ | Mundbewegung pro Gesicht |
| Inhaltsverständnis („Drohne über Landschaft“) | 🟡 | CLIP Zero-Shot (lokal, GPU), falls installiert. Sonst eine nachvollziehbare regelbasierte Beschreibung. |
| Nahezu identische Aufnahmen | ✅ | Perceptual Hash (dHash) plus Bewegungstyp |
| BPM, Beats, Takte, Drops, Breaks, Höhepunkt, Ende | ✅ | librosa, Phasenprüfung über Bassanteil, Regression der Beat-Periode |
| „Emotionale Wirkung“, „lustige Momente“ | 🟡 | Messbare Ersatzgrössen: Energie, Dynamik, Lachen und Ausrufe im Transkript, betonte Stellen. Echtes Humorverständnis ist nur mit optionalem LLM möglich. |

## 5. Funktionsstatus (ehrlich)

| Bereich | Status |
|---|---|
| Auto Cut / Beat Sync / Drohnen-Editor | implementiert und getestet (synthetische Ground Truth) |
| Interview-Editor, Untertitel | implementiert und getestet. Die Whisper-Qualität bei Dialekt muss mit echtem Material geprüft werden (siehe Testbericht). |
| YouTube-Editor | implementiert. Storytelling folgt der Aufnahmereihenfolge und ergänzt keine Inhalte. |
| Reels & Shorts | implementiert: Highlights, Hook, Reframing, Social-Captions, Montage |
| Audio-Postproduktion | implementiert (FFmpeg/numpy, neue Dateien) |
| Export | implementiert über die Resolve-Renderwarteschlange |
| Soundeffekte automatisch | **eingeschränkt**: Spur A4 „Effekte“ und ein eigener SFX-Pegel sind vorhanden, eine automatische SFX-Platzierung ist **noch nicht implementiert** (keine lizenzierte SFX-Bibliothek vorhanden). |
| Keyframe-Animationen (Zoom-Fahrten, Speed-Kurven) | nicht per API möglich. Ersatz: Teilstücke mit konstanten Werten. |
| Windows-Setup (.exe) | Inno-Setup-Skript und PowerShell-Installer liegen bei. Die `.exe` muss auf Windows mit `installer\build_installer.ps1` kompiliert werden. |
