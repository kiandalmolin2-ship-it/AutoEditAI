"""User-facing errors. Every error carries a German message and a fix hint.

The UI displays ``message`` and ``hint``; nothing is ever swallowed silently.
"""


class AutoEditError(Exception):
    code = "error"
    hint = ""

    def __init__(self, message: str, hint: str | None = None, detail: str = ""):
        super().__init__(message)
        self.message = message
        if hint is not None:
            self.hint = hint
        self.detail = detail

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint, "detail": self.detail}


class ResolveNotRunning(AutoEditError):
    code = "resolve_not_running"
    hint = ("DaVinci Resolve Studio starten und unter Einstellungen > System > Allgemein "
            "'Externe Skriptsteuerung' auf 'Lokal' stellen.")


class NoProject(AutoEditError):
    code = "no_project"
    hint = "In Resolve ein Projekt öffnen oder anlegen und erneut versuchen."


class MediaMissing(AutoEditError):
    code = "media_missing"
    hint = "Prüfen, ob das Laufwerk verbunden ist und die Datei nicht verschoben wurde."


class UnsupportedMedia(AutoEditError):
    code = "unsupported_media"
    hint = "Datei in Resolve oder mit FFmpeg in ein Standardformat (H.264/H.265/ProRes/DNxHR) umwandeln."


class AudioCorrupt(AutoEditError):
    code = "audio_corrupt"
    hint = "Audiodatei in einem Audioeditor prüfen oder als WAV neu exportieren."


class GPUUnavailable(AutoEditError):
    code = "gpu_unavailable"
    hint = "NVIDIA-Treiber aktualisieren. Die Analyse läuft ersatzweise auf der CPU (langsamer)."


class OutOfMemory(AutoEditError):
    code = "out_of_memory"
    hint = "Andere Programme schliessen oder in den Einstellungen ein kleineres Modell wählen."


class ModelUnavailable(AutoEditError):
    code = "model_unavailable"
    hint = "Installationsprogramm erneut ausführen ('Modelle einrichten') oder Internetverbindung prüfen."


class TranscriptionFailed(AutoEditError):
    code = "transcription_failed"
    hint = "Anderes Whisper-Modell wählen oder die Audiospur prüfen."


class MusicNotFound(AutoEditError):
    code = "music_not_found"
    hint = "In den Einstellungen einen Musikordner angeben oder eine Musikdatei auswählen."


class DependencyMissing(AutoEditError):
    code = "dependency_missing"
    hint = "Installationsprogramm erneut ausführen, um fehlende Komponenten nachzuinstallieren."


class TimelineError(AutoEditError):
    code = "timeline_error"
    hint = "Resolve-Projekt speichern und erneut versuchen. Die Sicherung des Projekts bleibt erhalten."
