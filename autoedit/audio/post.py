"""Audio post-production. All outputs are *new* WAV files in the project's
render folder - source media is never modified.

* speech enhancement: high-pass, FFT denoise, gentle compression, de-esser,
  two-pass EBU R128 loudness normalisation (FFmpeg)
* music: trim, fades, sample-accurate ducking under speech (numpy gain envelope)
* analysis: loudness (LUFS), true peak, clipping detection
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import soundfile as sf

from ..media.probe import ffmpeg_bin, load_audio, run

OUT_SR = 48000


def loudness(path: str) -> dict:
    """Integrated loudness / true peak / LRA via FFmpeg loudnorm analysis."""
    proc = run([ffmpeg_bin(), "-hide_banner", "-nostdin", "-i", path, "-vn", "-af",
                "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], check=False)
    txt = proc.stderr.decode("utf-8", "replace")
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", txt, re.S)
    if not m:
        return {"input_i": None, "input_tp": None, "input_lra": None, "input_thresh": None}
    d = json.loads(m.group(0))
    return {k: (float(v) if v not in ("-inf", "inf") else None) for k, v in d.items() if k.startswith("input")}


def clipping(path: str, threshold: float = 0.999) -> dict:
    y = load_audio(path, sr=OUT_SR, mono=False)
    peak = float(np.abs(y).max()) if y.size else 0.0
    clipped = int((np.abs(y) >= threshold).sum())
    # runs of >=3 consecutive full-scale samples are real clipping
    runs = 0
    for ch in np.atleast_2d(y):
        m = np.abs(ch) >= threshold
        if m.any():
            d = np.diff(np.concatenate([[0], m.astype(int), [0]]))
            starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
            runs += int(((ends - starts) >= 3).sum())
    return {"peak": peak, "peak_db": 20 * np.log10(peak + 1e-12), "clipped_samples": clipped, "clip_events": runs,
            "clipping": runs > 0}


def enhance_speech(src: str, out: str, target_lufs: float = -16.0, denoise: bool = True,
                   start: float = 0.0, duration: float | None = None) -> str:
    """Speech clarity chain. Two-pass loudnorm for exact target loudness."""
    chain = ["highpass=f=80", "lowpass=f=15000"]
    if denoise:
        chain.append("afftdn=nr=12:nf=-40:tn=1")
    chain += ["equalizer=f=3000:t=q:w=1.2:g=2.5",  # presence
              "deesser=i=0.35",
              "acompressor=threshold=-20dB:ratio=3:attack=8:release=120:makeup=2",
              "alimiter=limit=0.89"]
    pre = ",".join(chain)
    base = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y"]
    if start:
        base += ["-ss", f"{start:.3f}"]
    base += ["-i", src]
    if duration:
        base += ["-t", f"{duration:.3f}"]
    p1 = run(base + ["-vn", "-af", f"{pre},loudnorm=I={target_lufs}:TP=-1.5:LRA=9:print_format=json",
                     "-f", "null", "-"], check=False)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p1.stderr.decode("utf-8", "replace"), re.S)
    if m:
        d = json.loads(m.group(0))
        ln = (f"loudnorm=I={target_lufs}:TP=-1.5:LRA=9:measured_I={d['input_i']}:measured_TP={d['input_tp']}:"
              f"measured_LRA={d['input_lra']}:measured_thresh={d['input_thresh']}:offset={d['target_offset']}:"
              f"linear=true")
    else:
        ln = f"loudnorm=I={target_lufs}:TP=-1.5:LRA=9"
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    run(base + ["-vn", "-af", f"{pre},{ln}", "-ar", str(OUT_SR), "-ac", "1", "-c:a", "pcm_s24le", out])
    return out


def gain_envelope(n: int, sr: int, speech: list[tuple[float, float]], duck_db: float = -14.0,
                  attack: float = 0.25, release: float = 0.6, pre_roll: float = 0.15) -> np.ndarray:
    """Gain (linear) that dips by ``duck_db`` during speech with smooth ramps."""
    g_db = np.zeros(n, np.float32)
    for a, b in speech:
        s = max(0, int((a - pre_roll - attack) * sr))
        s2 = max(0, int((a - pre_roll) * sr))
        e = min(n, int((b + 0.1) * sr))
        e2 = min(n, int((b + 0.1 + release) * sr))
        if s2 > s:
            g_db[s:s2] = np.minimum(g_db[s:s2], np.linspace(0, duck_db, s2 - s))
        g_db[s2:e] = np.minimum(g_db[s2:e], duck_db)
        if e2 > e:
            g_db[e:e2] = np.minimum(g_db[e:e2], np.linspace(duck_db, 0, e2 - e))
    return (10 ** (g_db / 20)).astype(np.float32)


def render_music_bed(music: str, out: str, start: float, duration: float, gain_db: float = -8.0,
                     fade_in: float = 1.0, fade_out: float = 3.0, speech: list[tuple[float, float]] | None = None,
                     duck_db: float = -14.0, segments: list[tuple[float, float, float]] | None = None) -> str:
    """Create the music bed for the timeline.

    ``segments`` optionally lists (music_start, timeline_start, length) pieces to
    stitch several musical sections (e.g. skip a long break) with 40 ms crossfades.
    Speech intervals are in timeline seconds.
    """
    y = load_audio(music, sr=OUT_SR, mono=False)
    total = int(duration * OUT_SR)
    bed = np.zeros((2, total), np.float32)
    segs = segments or [(start, 0.0, duration)]
    xf = int(0.04 * OUT_SR)
    for ms, ts, ln in segs:
        a, b = int(ms * OUT_SR), int((ms + ln) * OUT_SR)
        piece = y[:, a:b].copy()
        if piece.shape[1] == 0:
            continue
        if len(segs) > 1 and piece.shape[1] > 2 * xf:
            ramp = np.linspace(0, 1, xf, dtype=np.float32)
            piece[:, :xf] *= ramp
            piece[:, -xf:] *= ramp[::-1]
        t0 = int(ts * OUT_SR)
        L = min(piece.shape[1], total - t0)
        if L > 0:
            bed[:, t0:t0 + L] += piece[:, :L]
    g = np.full(total, 10 ** (gain_db / 20), np.float32)
    if fade_in > 0:
        k = min(total, int(fade_in * OUT_SR))
        g[:k] *= np.linspace(0, 1, k) ** 2
    if fade_out > 0:
        k = min(total, int(fade_out * OUT_SR))
        g[total - k:] *= np.linspace(1, 0, k) ** 1.5
    if speech:
        g *= gain_envelope(total, OUT_SR, speech, duck_db)
    bed *= g
    peak = np.abs(bed).max()
    if peak > 0.98:
        bed *= 0.98 / peak
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    sf.write(out, bed.T, OUT_SR, subtype="PCM_24")
    return out


def render_speech_track(src: str, out: str, keep: list[tuple[float, float]], target_lufs: float = -16.0,
                        crossfade: float = 0.01, enhance: bool = True) -> str:
    """Concatenate the kept source ranges (text-based edit) into one clean speech file."""
    tmp = str(Path(out).with_suffix(".enh.wav"))
    if enhance:
        enhance_speech(src, tmp, target_lufs)
        y = load_audio(tmp, sr=OUT_SR)
        Path(tmp).unlink(missing_ok=True)
    else:
        y = load_audio(src, sr=OUT_SR)
    xf = int(crossfade * OUT_SR)
    parts = []
    for a, b in keep:
        seg = y[int(a * OUT_SR): int(b * OUT_SR)].copy()
        if len(seg) > 2 * xf and xf:
            r = np.linspace(0, 1, xf, dtype=np.float32)
            seg[:xf] *= r
            seg[-xf:] *= r[::-1]
        parts.append(seg)
    res = np.concatenate(parts) if parts else np.zeros(1, np.float32)
    sf.write(out, res, OUT_SR, subtype="PCM_24")
    return out
