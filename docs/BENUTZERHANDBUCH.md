# Benutzerhandbuch – AutoEdit AI

## Der typische Ablauf in 5 Schritten

1. In Resolve ein Projekt öffnen und **Workspace › Workflow Integrations › AutoEdit AI** wählen.
2. Einen Bereich wählen, z. B. **Auto Cut**. Videodateien hinzufügen: aus dem Dateisystem oder per „Media Pool“-Liste.
3. Ein **Schnittprofil** wählen, bei Bedarf **Videolänge** und **Freitext-Anweisung** eingeben.
4. **Projekt starten**. Die Fortschrittsanzeige zeigt die Phasen Analyse › Sprache › Musik › Planung › Zusatzdateien ›
   Timeline.
5. Ergebnis prüfen: Vorschau, Beat-Indikator und Liste „Schnittentscheidungen“. Die neue Timeline ist in Resolve
   geöffnet und kann ganz normal weiterbearbeitet werden.

AutoEdit AI legt **immer eine neue Timeline** an und erstellt vorher ein Projekt-Backup (.drp). Originaldateien
werden nie verändert. **Rückgängig** im Ergebnisbereich entfernt die zuletzt erzeugte Timeline samt Bin.

## Die Bereiche

### Dashboard
Zeigt das aktuelle Resolve-Projekt, die Medien im Media Pool (Videos, Audiodateien, Gesamtdauer), die Ergebnisse der
letzten Analyse (Szenen, erkannte Personen), laufende Aufträge mit Fortschritt, das gewählte Profil und die letzten
Projekte. **Projekt starten** führt direkt zu Auto Cut mit dem Material aus dem Media Pool.

### Auto Cut
Der vollautomatische Musikschnitt. Musik:
- **Automatisch**: Die Musikbibliothek (Musikordner, Epidemic-Downloadordner, Audiodateien im Media Pool) wird nach
  Stimmung, Tempo, Energie und Länge bewertet, der beste Titel wird verwendet.
- **Bestimmte Datei**: eine Musikdatei wählen.
- **Ohne Musik**: Schnitt nach Bildinhalt.

Was die KI entscheidet: Szenenwahl nach Qualität (Schärfe, Stabilität, Belichtung, Komposition, Bewegung), Ablehnung
unbrauchbarer Abschnitte, Reihenfolge (Einstieg mit Totale/Reveal, Top-Aufnahmen auf Drops, ruhiger Abschluss),
Schnittlängen nach Musikenergie, Schnitte auf Beats bzw. Takte, Übergänge nur wo sie passen. Jede Entscheidung steht
mit Begründung in der Liste „Schnittentscheidungen“.

**Lange Aufnahmen** (z. B. 30 Minuten ohne Schnitt): Aufnahmen über 20 s werden in Abschnitte von etwa 8 s zerlegt,
getrennt an ruhigen Stellen. Jeder Abschnitt wird nach seiner eigenen Interessantheit bewertet (Bewegung, Gesichter,
Schärfe, Bildaufbau), und Auto Cut wählt die spannendsten Stellen aus. Was *gesagt* wird, berücksichtigt Auto Cut
nicht. Für interessante Aussagen aus Gesprächen sind **Reels & Shorts** bzw. der **YouTube Editor** gedacht, die
das Transkript auswerten.

### Drone Editor
Wie Auto Cut, aber mit Drohnenregeln:
- Erkennung von Vorwärts-/Rückwärtsflug, Steigen/Sinken, Orbit, Reveal, Top-Down, Seitwärtsfahrt, Verfolgung.
- Bewegungen werden möglichst vollständig gezeigt und nicht mitten in der Bewegung geschnitten.
- **Speed-Ramps** nur bei ruhigen, gleichmässigen Flügen vor einem Drop. Zeitlupe nur bei Material mit ≥ 48 fps.
- **Farbvorschläge** (Belichtung, Kontrast, Weissabgleich, Sättigung) werden als Liste angezeigt. „Farbvorschläge
  anwenden“ setzt sie als CDL-Korrektur auf den Timeline-Clips. Die Originaldateien bleiben unverändert.

### Interview Editor
1. Interview-Video wählen, Dialekt und Anzahl der Sprecher angeben (oder „automatisch“), dann **Transkribieren**.
2. Das Transkript erscheint im **Originalwortlaut**. Farbig markiert sind:
   - unsichere Wörter (gelb),
   - lange Pausen,
   - Füllwörter (äh, ähm),
   - Stotterer und Wiederholungen,
   - abgebrochene Satzanfänge,
   - doppelte Aussagen (nur als Vorschlag).
3. Bearbeiten:
   - **Klick** auf ein Wort: ein- oder ausschliessen.
   - **Shift-Klick**: einen Bereich markieren.
   - **Doppelklick**: ein Wort korrigieren, z. B. eine falsch erkannte Dialektschreibweise.
   - **Korrekturen speichern** übernimmt die Korrekturen beim nächsten Öffnen.
4. **Timeline in Resolve erstellen** setzt das Video auf V1, die Sprache auf A2 und die Untertitel auf die
   Untertitelspur. Bei mehreren Kameras werden die Spuren über die Tonspur synchronisiert und es wird automatisch auf
   die sprechende Person geschnitten.

Automatisch entfernt werden nur Pausen, Füllwörter und echte Stotterer bzw. sofortige Wiederholungen (die zweite,
saubere Fassung bleibt). Inhaltliche Wiederholungen werden nur markiert, nie automatisch gelöscht.

### YouTube Editor
Mehrere Video- und Audiodateien, Profil (Cinematic YouTube, Travel Vlog, Lifestyle, Documentary, Talking Head,
Interview, Action, Eventfilm) und Ziellänge. Aufbau:
1. Hook: die stärkste kurze Aussage bzw. Aufnahme.
2. Intro-Montage.
3. Hauptteil: Sprache mit entfernten Pausen.
4. B-Roll auf V2: passend zu Stichwörtern im Gesprochenen, sonst nach Qualität.
5. Höhepunkt.
6. Abschluss.

Die Musik wird bei Sprache automatisch abgesenkt. Ohne Sprachmaterial entsteht eine chronologische Story-Montage. Die
Struktur wird nie erfunden: Fehlt Material für einen Teil, steht das im Protokoll.

### Reels & Shorts
9:16, 1080 × 1920. **Anzahl Clips** angeben, Profil wählen (Fast & Dynamic, Cinematic, Talking Head, Podcast Clips,
Interview Clips, Travel, Drone, Lifestyle).
- **Mit Sprache**: Die KI sucht die interessantesten, in sich geschlossenen Passagen. Sie beginnen und enden immer
  an Satzgrenzen. Ein kurzer Teaser-Satz wird als Hook vorangestellt. Das Bild wird auf die sprechende Person
  reframed, und es gibt dynamische Wort-Untertitel.
- **Ohne Sprache**: Beat-Montage mit Punch-in-Zoom auf Drops. Jedes weitere Reel nutzt überwiegend anderes Material.

### Music & Beat Sync
Musikdatei wählen und **Beats analysieren**. Angezeigt werden BPM, Tonart, Stimmung und der **Beat-Indikator**:

| Element | Darstellung |
|---|---|
| Beats | dünne Linien |
| Takte | kräftige Linien |
| Abschnitte | farbige Bänder |
| Drops | rote Markierung |
| Energiekurve | Kurve |

In der Timeline werden Takte, Drops und Abschnitte zusätzlich als Marker gesetzt.
**Intelligente Musikauswahl** bewertet alle Titel der Bibliothek für das gewählte Material.

**Epidemic Sound** – so funktioniert die Integration:
- Epidemic Sound bietet keine öffentliche Schnittstelle für fremde Plugins. AutoEdit AI greift deshalb **nicht** auf
  das Epidemic-Plugin, dessen Daten oder Login zu.
- Stattdessen erstellt AutoEdit eine **Suchbeschreibung** aus dem Videoinhalt (Stimmung, Genre, BPM-Bereich, Länge,
  Verlauf).
  - **Suchbegriff kopieren**: den Begriff im Epidemic-Plugin in Resolve einfügen.
  - **Auf epidemicsound.com suchen**: dieselbe Suche im Browser öffnen.
- Heruntergeladene Titel aus dem **Epidemic-Sound-Downloadordner** (siehe Einstellungen) bzw. aus dem Media Pool
  erkennt AutoEdit automatisch (Dateinamen `ES_…`) und nutzt sie beim nächsten Lauf.
  **Musik neu einlesen & neu schneiden** wiederholt nur die Musik- und Schnittphase.

### Transkription & Untertitel
- Datei transkribieren mit Dialektwahl: Schweizerdeutsch allgemein, Basel, Bern, Zürich, Luzern, St. Gallen oder
  Hochdeutsch.
- Im Feld **Vokabular** Eigennamen und Fachwörter eintragen. Das verbessert die Erkennung.
- **Untertitelstil**:
  - Schrift, Grösse, Position, Farbe, Hervorhebungsfarbe, Hintergrund.
  - Animation: keine, Wort-Highlight oder Pop (das gesprochene Wort wird farbig und vergrössert).
  - Darstellung: klassisch (2 Zeilen), dynamisch (kurze Phrasen) oder Social (Wort-Highlighting).
- Export als **SRT** oder **WebVTT**. „Im Interview Editor schneiden“ übernimmt das Transkript.

In Resolve landen klassische Untertitel als echte Untertitelspur (SRT-Import). Dynamische bzw. Social-Untertitel mit
Wort-Highlighting werden als transparentes Overlay-Video (ProRes 4444) auf **V4 Captions** gelegt, weil die
Resolve-API keine Text+-Animation erzeugen kann.

### Export & Render
Exportprofile:

| Profil | Auflösung | Codec |
|---|---|---|
| YouTube 4K | 3840 × 2160 | H.265 |
| YouTube 1080p | 1920 × 1080 | H.264 |
| Reels/TikTok/Shorts | 1080 × 1920 | H.264, AAC |
| Reels HEVC | 1080 × 1920 | H.265 |
| Individuell | frei wählbar | frei wählbar |

Bei „Individuell“ lassen sich Auflösung, Bildrate, Codec, Bitrate und Audio einstellen. Gerendert wird über die
native Render-Warteschlange von Resolve, mit NVENC, wenn verfügbar. Der Fortschritt wird angezeigt.

### Einstellungen
- Musikordner und Epidemic-Downloadordner.
- Whisper-Modell, Rechengerät (Auto/GPU/CPU), Analyse-Bilder pro Sekunde.
- Sprechererkennung (lokal oder pyannote mit Token), optionale Freitext-KI.
- Timeline-Erstellung (automatisch, nur API, immer FCPXML) und Backup-Option.
- Pegel für Originalton, Sprache, Hintergrundmusik und Soundeffekte, dazu die Musikabsenkung bei Sprache.
- Profile: ansehen, als eigenes Profil speichern, löschen.
- Diagnose: Hardware, Backend-Log, Analyse-Cache leeren.

## Fotos

Fotos (JPEG, PNG, HEIC vom iPhone, TIFF, WebP; keine RAW-Dateien) lassen sich wie Videos auswählen und mit Videoclips mischen.
- Die Drehung von Handyfotos (Hoch-/Querformat aus den EXIF-Daten) wird berücksichtigt.
- Jedes Foto wird wie eine ruhige Einstellung bewertet (Schärfe, Belichtung, Komposition, Gesichter, Duplikate)
  und im Schnitt höchstens so lange gezeigt, wie Resolve Standbilder anlegt.
- Diese Dauer stellst du in Resolve unter **Einstellungen › Benutzer › Bearbeitung › Standard-Standbilddauer** ein.
  Standard sind 5 s. Wie lange AutoEdit ein Foto höchstens zeigt, stellst du in AutoEdit unter **Einstellungen ›
  Standardlänge für Fotos** ein. Der Wert darf nicht grösser sein als die Standbilddauer in Resolve.
- Fotos haben keine Bewegung, deshalb gibt es bei ihnen weder Speed-Ramps noch Zeitlupe. Eine Zoomfahrt (Ken Burns)
  setzt AutoEdit nicht automatisch: Keyframes kann die Resolve-API nicht setzen. In Resolve geht das per
  Inspector › Dynamischer Zoom.

## Profile

Eingebaute Profile sind z. B. *Cinematic Drone*, *Instagram Reel*, *Interview Schweiz* und *YouTube*, dazu die 8
YouTube- und 8 Social-Profile. Ein eigenes Profil entsteht mit **Als eigenes Profil speichern**: Es übernimmt ein
Basisprofil und ändert nur die angepassten Regeln, z. B. Schnittlängen, Übergänge, Untertitelmodus oder Musikabsenkung.

## Freitext-Anweisungen

Beispiele, die verstanden werden:
- „Erstelle ein cineastisches Drohnenvideo von ungefähr 60 Sekunden … emotionaler Aufbau“: Drohnenmodus, 60 s,
  Stimmung emotional/episch.
- „… fünfminütiges Video. Entferne lange Pausen … Schweizerdeutsche Untertitel“: 300 s, Pausen entfernen,
  Dialekt CH, Untertitel.
- „… drei Instagram-Reels … dynamische Schnitte … gut lesbare Untertitel“: Reels, 3 Clips, schnelles Tempo,
  Untertitel.

Erkannt werden Längen (auch „1:30“, „zwei Minuten“, „fünfminütig“), Anzahlen, Modi, Stimmungen, Dialekte, Tempo und
Schalter (Untertitel, Musik, Speed-Ramps, Übergänge, B-Roll). Unter *Vorschau* wird angezeigt, wie die Anweisung
verstanden wurde.

## Spuren der erzeugten Timeline

| Spur | Inhalt |
|---|---|
| V1 Hauptvideo | Hauptschnitt |
| V2 B-Roll | Zwischenschnitte |
| V3 Grafiken | frei für Einblendungen |
| V4 Captions | dynamische Untertitel |
| A1 Originalton | Kameraton |
| A2 Sprache | optimierte Sprache |
| A3 Musik | Musik bzw. abgesenktes Musikbett |
| A4 Effekte | Soundeffekte (werden nicht automatisch gesetzt, siehe MACHBARKEIT.md) |

## Wissenswertes und Grenzen

- **Schweizerdeutsch**: Whisper ist überwiegend auf Hochdeutsch trainiert. AutoEdit unterdrückt das Übersetzen
  (Transkriptionsmodus, Dialekt-Prompts, keine Textnormalisierung). Je nach Sprecher kann das Modell trotzdem
  hochdeutsche Formen ausgeben. Unsichere Wörter sind markiert und per Doppelklick korrigierbar. Korrekturen bleiben
  gespeichert.
- **Lautstärke und Geschwindigkeit**: Die Resolve-API kann Clip-Lautstärke und Retime nicht direkt setzen. AutoEdit
  rendert deshalb Musikbett und Sprachspur als neue Dateien bzw. nutzt den FCPXML-Import für Speed-Ramps und
  Blenden. Die Spuren bleiben in Resolve frei bearbeitbar.
- **Zusatzdateien** (Musikbett, Sprachspur, Untertitel, Overlay, FCPXML, Schnittplan) liegen unter
  `Videos\AutoEdit AI\<Auftrag>` bzw. im konfigurierten Zielordner.
