"""Speaker diarisation.

* ``pyannote``: pyannote/speaker-diarization-3.1 when installed and the user
  has supplied their own Hugging Face token (model licence must be accepted by
  the user). Highest quality.
* ``local`` (default, offline, no account): per-segment voice embeddings from
  MFCC statistics + pitch, clustered agglomeratively. Reliable for typical
  2-3 person interviews with distinct voices; less reliable for similar voices
  or heavy overlap (documented limitation).
"""
from __future__ import annotations

import logging

import numpy as np

from ..media.probe import load_audio
from ..models import Transcript

log = logging.getLogger(__name__)
SR = 16000


def _embed(y: np.ndarray, sr: int) -> np.ndarray:
    import librosa
    if len(y) < sr * 0.3:
        y = np.pad(y, (0, int(sr * 0.3) - len(y)))
    mf = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20, n_fft=512, hop_length=160)
    d = librosa.feature.delta(mf)
    try:
        f0 = librosa.yin(y, fmin=60, fmax=400, sr=sr, frame_length=1024)
        f0 = f0[(f0 > 60) & (f0 < 400)]
        pitch = np.array([np.median(f0) if len(f0) else 0.0, np.std(f0) if len(f0) else 0.0]) / 100.0
    except Exception:
        pitch = np.zeros(2)
    cent = librosa.feature.spectral_centroid(y=y, sr=sr, n_fft=512, hop_length=160)
    return np.concatenate([mf[1:].mean(1), mf[1:].std(1), d[1:].std(1) * 2, pitch * 8, [cent.mean() / 1000]])


def diarize_local(audio_path: str, spans: list[tuple[float, float]], n_speakers: int | None = None) -> list[str]:
    """Return a speaker label per span ('S1', 'S2', ...)."""
    from sklearn.cluster import AgglomerativeClustering
    from sklearn.preprocessing import StandardScaler

    if not spans:
        return []
    y = load_audio(audio_path, sr=SR)
    emb = []
    for a, b in spans:
        seg = y[int(a * SR): int(max(b, a + 0.3) * SR)]
        emb.append(_embed(seg, SR))
    X = StandardScaler().fit_transform(np.array(emb))
    if len(spans) == 1:
        return ["S1"]
    if n_speakers:
        model = AgglomerativeClustering(n_clusters=min(n_speakers, len(spans)), linkage="ward")
    else:
        model = AgglomerativeClustering(n_clusters=None, distance_threshold=np.sqrt(X.shape[1]) * 1.6,
                                        linkage="ward")
    labels = model.fit_predict(X)
    # name speakers by order of first appearance
    order: dict[int, str] = {}
    for lab in labels:
        if lab not in order:
            order[lab] = f"S{len(order) + 1}"
    return [order[lab] for lab in labels]


def diarize_pyannote(audio_path: str, token: str, n_speakers: int | None = None) -> list[tuple[float, float, str]]:
    from pyannote.audio import Pipeline  # type: ignore
    pipe = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=token)
    try:
        import torch
        if torch.cuda.is_available():
            pipe.to(torch.device("cuda"))
    except ImportError:
        pass
    ann = pipe(audio_path, num_speakers=n_speakers) if n_speakers else pipe(audio_path)
    return [(t.start, t.end, spk) for t, _, spk in ann.itertracks(yield_label=True)]


def assign_speakers(transcript: Transcript, audio_path: str, mode: str = "auto", token: str = "",
                    n_speakers: int | None = None) -> Transcript:
    """Fill ``speaker`` on segments and words. Splits nothing, changes no text."""
    segs = transcript.segments
    if not segs or mode == "off":
        return transcript
    turns = None
    if mode in ("auto", "pyannote") and token:
        try:
            turns = diarize_pyannote(audio_path, token, n_speakers)
        except Exception as e:  # missing package / licence not accepted / offline
            log.warning("pyannote nicht verfügbar (%s) – lokale Sprechererkennung wird verwendet", e)
    if turns:
        for s in segs:
            for w in s.words:
                mid = (w.start + w.end) / 2
                best = max(turns, key=lambda tr: min(tr[1], w.end) - max(tr[0], w.start)) if turns else None
                w.speaker = best[2] if best and best[0] <= mid <= best[1] + 0.5 else (best[2] if best else "")
            labels = [w.speaker for w in s.words if w.speaker]
            s.speaker = max(set(labels), key=labels.count) if labels else ""
    else:
        labels = diarize_local(audio_path, [(s.start, s.end) for s in segs], n_speakers)
        for s, lab in zip(segs, labels):
            s.speaker = lab
            for w in s.words:
                w.speaker = lab
    transcript.speakers = sorted({s.speaker for s in segs if s.speaker})
    return transcript
