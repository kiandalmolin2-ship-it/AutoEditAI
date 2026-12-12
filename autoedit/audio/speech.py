"""Voice activity detection and speech-to-text with word timestamps.

Transcription backend: faster-whisper (CTranslate2; CUDA float16 on the RTX
GPU, int8 on CPU). Any CTranslate2 Whisper model directory can be configured,
e.g. a Swiss-German fine-tune.

Swiss German policy (see docs/MACHBARKEIT.md):
* We never translate, normalise or "correct" words in post-processing. The
  only text operation is whitespace trimming.
* Whisper is *conditioned* towards dialect spelling with an initial prompt
  written in Swiss German (and optional user vocabulary / hotwords). This
  measurably reduces Whisper's tendency to output Standard German, but cannot
  guarantee verbatim dialect output - therefore every word below a confidence
  threshold is marked ``uncertain`` for review in the transcript editor.
"""
from __future__ import annotations

import logging
import re
from typing import Callable, Optional

import numpy as np

from ..errors import DependencyMissing, ModelUnavailable, OutOfMemory, TranscriptionFailed
from ..media.cache import Cache, file_key
from ..media.probe import load_audio
from ..models import Segment, Transcript, Word

log = logging.getLogger(__name__)

SR = 16000

# Conditioning prompts in dialect spelling (no Standard German!).
DIALECT_PROMPTS = {
    "ch": "Grüezi mitenand. Jo, mir gönd hüt zäme uf Basel und lueged, was mir dört chönd mache. "
          "Das isch würkli e schöni Sach gsi, oder? Ich ha gmeint, mir hend no chli Zyt.",
    "basel": "Jo, mir gönd hüt zäme uf Basel und lueged, was mir dört chönd mache. "
             "Das isch e scheeni Sach gsi, gopferdeggel. Mir hän no e bitzeli Zyt, gälled Si.",
    "bern": "Grüessech zäme. Mir gö hüt zäme uf Bärn und luege, was mir dört chöi mache. "
            "Das isch äuä scho no es schöns Ding gsi, gäll. I ha ds Gfüeu, mir hei no chli Zyt.",
    "zuerich": "Grüezi mitenand. Mir gönd hüt zäme uf Züri und lueged, was mir dött chönd mache. "
               "Das isch würkli en schöne Tag gsi, oder? Ich han gmeint, mir händ no chli Ziit.",
    "luzern": "Grüezi mitenand. Mer gönd hött zäme of Lozärn ond lueged, was mer döt chönd mache. "
              "Das esch würklech e schöni Sach gsi, oder?",
    "stgallen": "Grüezi mitenand. Mer gond hüt zäme uf Sanggalle und luegid, was mer det chönd mache. "
                "Da isch würkli e schös Ding gsi, oder?",
    "de": "",
}

FILLERS = {"äh", "ähm", "öh", "öhm", "hm", "hmm", "mhm", "eh", "ehm", "uh", "um", "äähm", "ääh", "mmh"}


# --------------------------------------------------------------------------- VAD
def vad(y: np.ndarray, sr: int = SR, frame_ms: int = 30, min_speech: float = 0.25,
        min_silence: float = 0.25) -> list[tuple[float, float]]:
    """Adaptive energy + spectral-flatness voice activity detection.

    Returns speech intervals (start, end) in seconds. Works without models and
    is used for pause detection, speech ratio and music ducking.
    """
    hop = int(sr * frame_ms / 1000)
    n = len(y) // hop
    if n == 0:
        return []
    frames = y[: n * hop].reshape(n, hop)
    energy = 10 * np.log10((frames ** 2).mean(1) + 1e-10)
    spec = np.abs(np.fft.rfft(frames * np.hanning(hop), axis=1)) + 1e-9
    flat = np.exp(np.log(spec).mean(1)) / spec.mean(1)  # 0 tonal .. 1 noise
    floor = np.percentile(energy, 10)
    peak = np.percentile(energy, 95)
    thr = floor + max(6.0, 0.35 * (peak - floor))
    speech = (energy > thr) & (flat < 0.45)
    # hysteresis smoothing
    out, start = [], None
    min_sp, min_si = int(min_speech * 1000 / frame_ms), int(min_silence * 1000 / frame_ms)
    i, silence_run = 0, 0
    while i < n:
        if speech[i]:
            if start is None:
                start = i
            silence_run = 0
        elif start is not None:
            silence_run += 1
            if silence_run >= min_si:
                end = i - silence_run + 1
                if end - start >= min_sp:
                    out.append((start * frame_ms / 1000, end * frame_ms / 1000))
                start, silence_run = None, 0
        i += 1
    if start is not None and n - start >= min_sp:
        out.append((start * frame_ms / 1000, (n - silence_run) * frame_ms / 1000))
    return out


def speech_intervals(path: str, cache: Cache | None = None) -> list[tuple[float, float]]:
    cache = cache or Cache()
    key = file_key(path, "vad2")
    hit = cache.get("vad", key)
    if hit is not None:
        return [tuple(x) for x in hit]
    y = load_audio(path, sr=SR)
    res = vad(y, SR)
    cache.put("vad", key, res)
    return res


# --------------------------------------------------------------------------- STT
class Transcriber:
    """faster-whisper wrapper with automatic VRAM fallback."""

    def __init__(self, model: str = "large-v3", device: str = "auto", compute_type: str = "auto",
                 models_dir: Optional[str] = None):
        try:
            import faster_whisper  # noqa: F401
        except ImportError as e:
            raise DependencyMissing("faster-whisper ist nicht installiert.") from e
        from ..gpu import choose_whisper, pick_device
        dev = pick_device(device)
        self.model_name, self.device, ct = choose_whisper(model, dev)
        self.compute_type = ct if compute_type == "auto" else compute_type
        self.models_dir = models_dir
        self._model = None

    def _load(self):
        if self._model is not None:
            return
        from faster_whisper import WhisperModel
        try:
            self._model = WhisperModel(self.model_name, device=self.device, compute_type=self.compute_type,
                                       download_root=self.models_dir)
        except RuntimeError as e:
            msg = str(e).lower()
            if "out of memory" in msg and self.device == "cuda":
                log.warning("VRAM reicht nicht, wechsle auf CPU int8")
                self.device, self.compute_type = "cpu", "int8"
                self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8",
                                           download_root=self.models_dir)
            elif "cuda" in msg or "cudnn" in msg or "cublas" in msg:
                log.warning("CUDA-Laufzeit nicht nutzbar (%s), wechsle auf CPU", e)
                self.device, self.compute_type = "cpu", "int8"
                self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8",
                                           download_root=self.models_dir)
            else:
                raise ModelUnavailable(f"Whisper-Modell '{self.model_name}' konnte nicht geladen werden.",
                                       detail=str(e)) from e
        except (OSError, ValueError) as e:
            raise ModelUnavailable(f"Whisper-Modell '{self.model_name}' nicht verfügbar.", detail=str(e)) from e

    def transcribe(self, path: str, language: str = "de", dialect: str = "ch", vocabulary: list[str] | None = None,
                   progress: Callable[[float, str], None] | None = None, duration: float = 0.0,
                   uncertain_below: float = 0.55) -> Transcript:
        self._load()
        prompt = DIALECT_PROMPTS.get(dialect, "") if language == "de" else ""
        if vocabulary:
            prompt = (prompt + " " + ", ".join(vocabulary)).strip()
        try:
            segments, info = self._model.transcribe(  # type: ignore[union-attr]
                path, language=language or None, task="transcribe",  # never 'translate'
                word_timestamps=True, vad_filter=True, vad_parameters={"min_silence_duration_ms": 300},
                beam_size=5, best_of=5, temperature=[0.0, 0.2, 0.4], condition_on_previous_text=False,
                initial_prompt=prompt or None, hotwords=", ".join(vocabulary) if vocabulary else None,
                suppress_tokens=[],  # keep fillers like "äh" (Whisper suppresses some by default)
            )
            out: list[Segment] = []
            total = duration or getattr(info, "duration", 0) or 1
            for seg in segments:
                words = [make_word(w.word, w.start, w.end, w.probability, uncertain_below) for w in (seg.words or [])]
                out.append(Segment(start=round(seg.start, 3), end=round(seg.end, 3), text=seg.text.strip(),
                                   words=words, avg_logprob=seg.avg_logprob, no_speech_prob=seg.no_speech_prob))
                if progress:
                    progress(min(0.99, seg.end / total), f"Transkribiert bis {seg.end:.0f}s")
        except RuntimeError as e:
            if "out of memory" in str(e).lower():
                raise OutOfMemory("Zu wenig Grafikspeicher für die Transkription.") from e
            raise TranscriptionFailed("Transkription fehlgeschlagen.", detail=str(e)) from e
        return Transcript(source=path, language=getattr(info, "language", language), segments=out,
                          model=str(self.model_name), dialect=dialect)


def make_word(text: str, start: float, end: float, prob: float, uncertain_below: float = 0.55) -> Word:
    t = text.strip()  # whitespace only - the spoken wording is never altered
    w = Word(text=t, start=round(float(start), 3), end=round(float(end), 3), probability=round(float(prob), 3),
             uncertain=prob < uncertain_below)
    if normalize_token(t) in FILLERS:
        w.flags.append("filler")
    return w


def normalize_token(t: str) -> str:
    """Comparison key only (lower case, no punctuation) - never written back."""
    return re.sub(r"[^\wäöüéèàÄÖÜ]", "", t.lower())


def transcribe_cached(path: str, settings, cache: Cache | None = None, dialect: str = "ch",
                      progress=None, vocabulary: list[str] | None = None) -> Transcript:
    cache = cache or Cache()
    key = file_key(path, f"stt|{settings.get('whisper_model')}|{dialect}|{','.join(vocabulary or [])}")
    hit = cache.get("transcript", key)
    if hit:
        return Transcript.from_dict(hit)
    from ..config import data_dir
    tr = Transcriber(settings.get("whisper_model", "large-v3"), settings.get("device", "auto"),
                     settings.get("whisper_compute_type", "auto"), str(data_dir() / "models" / "whisper"))
    lang = "de" if dialect else settings.get("language", "de")
    res = tr.transcribe(path, language=lang, dialect=dialect, vocabulary=vocabulary, progress=progress)
    cache.put("transcript", key, res.to_dict())
    return res


def save_transcript_edit(transcript: Transcript, cache: Cache | None = None, settings=None) -> None:
    """Persist manual corrections made in the transcript editor (overrides cache)."""
    cache = cache or Cache()
    key = file_key(transcript.source, "manual")
    cache.put("transcript_manual", key, transcript.to_dict())


def load_manual(path: str, cache: Cache | None = None) -> Transcript | None:
    cache = cache or Cache()
    hit = cache.get("transcript_manual", file_key(path, "manual"))
    return Transcript.from_dict(hit) if hit else None
