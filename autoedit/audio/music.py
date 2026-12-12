"""Music analysis: tempo, beats, downbeats, sections, drops, breaks, climax, mood.

Built on librosa. Downbeats are estimated by choosing the beat phase (0..3 in
a 4/4 bar) with the strongest low-frequency onset accent. Sections come from
agglomerative segmentation of beat-synchronous chroma+MFCC features and are
labelled by their relative energy and energy change.
"""
from __future__ import annotations

import numpy as np

from ..errors import AudioCorrupt
from ..media.cache import Cache, file_key
from ..media.probe import load_audio
from ..models import MusicAnalysis, MusicSection

SR = 22050
VERSION = 2


def analyze_music(path: str, cache: Cache | None = None, use_cache: bool = True) -> MusicAnalysis:
    cache = cache or Cache()
    key = file_key(path, f"music{VERSION}")
    if use_cache:
        hit = cache.get("music", key)
        if hit:
            return MusicAnalysis.from_dict(hit)
    y = load_audio(path, sr=SR)
    if len(y) < SR:
        raise AudioCorrupt(f"Musikdatei zu kurz oder leer: {path}")
    res = analyze_signal(y, SR, path)
    cache.put("music", key, res.to_dict())
    return res


def analyze_signal(y: np.ndarray, sr: int, path: str = "") -> MusicAnalysis:
    import librosa

    duration = len(y) / sr
    hop = 512
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    tempo, beat_frames = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, hop_length=hop, units="frames",
                                                 tightness=120)
    tempo = float(np.atleast_1d(tempo)[0])
    beat_frames = np.asarray(beat_frames, int)
    if len(beat_frames) < 4 and tempo > 0:  # sparse music: synthesize grid from tempo
        beat_frames = librosa.time_to_frames(np.arange(0, duration, 60.0 / tempo), sr=sr, hop_length=hop)
    beats = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop)
    beats = _extend_grid(beats, duration)
    # Phase check: kick drum / bass usually sit on the beat, hi-hats between beats.
    # If the low-band onset is stronger half a period later, shift the grid.
    S_low = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    f_low = librosa.fft_frequencies(sr=sr, n_fft=2048) < 200
    low_env = librosa.onset.onset_strength(S=librosa.amplitude_to_db(S_low[f_low] + 1e-9), sr=sr, hop_length=hop)
    if len(beats) >= 8:
        period = _period(beats)

        def _acc(ts):
            fr = np.clip(librosa.time_to_frames(ts, sr=sr, hop_length=hop), 0, len(low_env) - 1)
            return float(np.mean([low_env[max(0, f - 2): f + 3].max() for f in fr]))
        if _acc(beats + period / 2) > 1.15 * _acc(beats):
            beats = _extend_grid(beats + period / 2, duration)
            beats = beats[beats < duration]
    beat_frames = librosa.time_to_frames(beats, sr=sr, hop_length=hop)
    if len(beats) >= 8:  # finer tempo estimate than tempogram bins / frame quantisation
        tempo = 60.0 / _period(beats)
    # tempo octave correction: prefer 70..160 BPM range used for editing
    if tempo > 0:
        while tempo < 70:
            tempo *= 2
        while tempo > 180:
            tempo /= 2

    # beat strength = onset strength at beat (normalised)
    strength = onset_env[np.clip(beat_frames, 0, len(onset_env) - 1)] if len(beat_frames) else np.array([])
    strength = strength / (strength.max() + 1e-9) if len(strength) else strength

    # downbeats via low-frequency accent per phase
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    low = S[freqs < 150].sum(0)
    low_on = np.maximum(0, np.diff(low, prepend=low[:1]))
    downbeats = []
    if len(beat_frames) >= 8:
        bf = np.clip(beat_frames, 0, len(low_on) - 1)
        acc = [low_on[bf[p::4]].mean() + 0.5 * onset_env[bf[p::4]].mean() / (onset_env.max() + 1e-9) * low_on.max()
               for p in range(4)]
        phase = int(np.argmax(acc))
        downbeats = beats[phase::4]

    # energy (RMS) curve, 2 Hz resolution
    rms = librosa.feature.rms(S=S, frame_length=2048, hop_length=hop)[0]
    rms_t = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=hop)
    step = max(1, int(0.5 * sr / hop))
    e_curve = np.array([rms[i:i + step].mean() for i in range(0, len(rms), step)])
    e_times = rms_t[::step][: len(e_curve)]
    e_db = 20 * np.log10(e_curve + 1e-6)
    lo, hi = np.percentile(e_db, 5), np.percentile(e_db, 98)
    e_norm = np.clip((e_db - lo) / (hi - lo + 1e-6), 0, 1)
    e_smooth = np.convolve(e_norm, np.ones(5) / 5, mode="same")

    # real end of the music (trailing silence ignored)
    active = np.where(e_db > hi - 35)[0]
    end_time = float(e_times[active[-1]] + 0.5) if len(active) else duration
    end_time = min(end_time, duration)

    # sections
    sections = _sections(y, sr, beat_frames, hop, e_times, e_smooth, duration)

    # drops: strong positive energy jumps (>0.3 within 2 s) after a lower part
    drops, breaks = [], []
    win = 4  # 2 s at 2 Hz
    for i in range(win, len(e_smooth) - 2):
        before = e_smooth[i - win:i].mean()
        after = e_smooth[i:i + win].mean()
        t = float(e_times[i])
        if after - before > 0.28 and after > 0.6:
            if not drops or t - drops[-1] > 8:
                # refine to the steepest raw energy rise within +-2.5 s
                lo_i, hi_i = max(1, i - 5), min(len(e_norm) - 1, i + 6)
                j = lo_i + int(np.argmax(np.diff(e_norm[lo_i - 1:hi_i])))
                drops.append(_snap(float(e_times[j]), downbeats if len(downbeats) else beats))
        if before - after > 0.28 and after < 0.45 and t < end_time - 3:
            if not breaks or t - breaks[-1] > 8:
                breaks.append(_snap(t, beats))
    # climax: centre of the highest-energy 8 s window
    w8 = 16
    if len(e_smooth) > w8:
        sums = np.convolve(e_smooth, np.ones(w8), mode="valid")
        climax = float(e_times[int(np.argmax(sums)) + w8 // 2])
    else:
        climax = duration / 2
    if drops:
        climax = drops[int(np.argmax([e_smooth[min(len(e_smooth) - 1, int(d * 2))] for d in drops]))]

    mood = _mood(y, sr, tempo, e_norm, S, freqs)
    key = _key(y, sr)
    return MusicAnalysis(path=path, duration=round(duration, 3), bpm=round(tempo, 2),
                         beats=[round(float(b), 4) for b in beats], downbeats=[round(float(b), 4) for b in downbeats],
                         beat_strength=[round(float(s), 3) for s in strength],
                         onsets=[round(float(t), 3) for t in librosa.onset.onset_detect(
                             onset_envelope=onset_env, sr=sr, hop_length=hop, units="time")],
                         sections=sections, drops=[round(d, 3) for d in drops], breaks=[round(b, 3) for b in breaks],
                         climax=round(climax, 3), energy_curve=[round(float(v), 3) for v in e_smooth],
                         energy_times=[round(float(t), 3) for t in e_times], end_time=round(end_time, 3),
                         mood=mood, key=key)


def _period(beats) -> float:
    """Beat period by regressing beat time on beat index (robust to frame quantisation)."""
    beats = np.asarray(beats, float)
    d = np.diff(beats)
    p0 = float(np.median(d))
    regular = d[(d > 0.75 * p0) & (d < 1.25 * p0)]  # ignore missed / doubled beats
    p = float(regular.mean()) if len(regular) else p0
    for _ in range(2):  # index assignment + least squares, refined twice
        k = np.round((beats - beats[0]) / p)
        if len(set(k)) <= 2:
            break
        p = float(np.polyfit(k, beats, 1)[0])
    return p


def _extend_grid(beats: np.ndarray, duration: float) -> np.ndarray:
    """Beat trackers often start late in quiet intros / stop early: extend the grid
    with the median beat period in both directions."""
    if len(beats) < 4:
        return np.asarray(beats, float)
    period = _period(beats)
    head = []
    t = beats[0] - period
    while t >= -0.02:
        head.append(max(t, 0.0))
        t -= period
    tail = []
    t = beats[-1] + period
    while t < duration - 0.05:
        tail.append(t)
        t += period
    return np.concatenate([np.array(head[::-1]), beats, np.array(tail)])


def _snap(t: float, grid) -> float:
    if grid is None or len(grid) == 0:
        return float(t)
    g = np.asarray(grid)
    return float(g[np.argmin(np.abs(g - t))])


def _sections(y, sr, beat_frames, hop, e_times, e_smooth, duration) -> list[MusicSection]:
    import librosa

    if len(beat_frames) < 16:
        return [MusicSection(0.0, duration, "verse", float(e_smooth.mean()) if len(e_smooth) else 0.5)]
    chroma = librosa.feature.chroma_stft(S=np.abs(librosa.stft(y, n_fft=2048, hop_length=hop)) ** 2, sr=sr, hop_length=hop)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, hop_length=hop, n_mfcc=13)
    feat = np.vstack([librosa.util.normalize(chroma, axis=1), librosa.util.normalize(mfcc, axis=1)])
    sync = librosa.util.sync(feat, beat_frames, aggregate=np.median)
    k = int(np.clip(round(duration / 20), 2, 10))
    bounds = librosa.segment.agglomerative(sync, k)
    bt = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop)
    times = sorted(set([0.0] + [float(bt[min(b, len(bt) - 1)]) for b in bounds if b > 0] + [duration]))
    # merge very short sections (< 4 s)
    merged = [times[0]]
    for t in times[1:]:
        if t - merged[-1] >= 4 or t == duration:
            merged.append(t)
        else:
            continue
    if len(merged) >= 2 and merged[-1] - merged[-2] < 4 and len(merged) > 2:
        merged.pop(-2)
    out: list[MusicSection] = []
    energies = []
    for a, b in zip(merged[:-1], merged[1:]):
        m = (e_times >= a) & (e_times < b)
        energies.append(float(e_smooth[m].mean()) if m.any() else 0.0)
    mean_e = float(np.mean(energies)) if energies else 0.5
    for i, (a, b) in enumerate(zip(merged[:-1], merged[1:])):
        e = energies[i]
        prev = energies[i - 1] if i else e
        if i == 0 and e < mean_e:
            label = "intro"
        elif i == len(energies) - 1 and e < mean_e:
            label = "outro"
        elif e >= max(energies) - 0.05 or (e > mean_e + 0.1 and e - prev > 0.15):
            label = "drop" if e - prev > 0.2 else "chorus"
        elif e < mean_e - 0.15:
            label = "break"
        elif i + 1 < len(energies) and energies[i + 1] - e > 0.15:
            label = "build"
        else:
            label = "verse"
        feel = "fast" if e > 0.7 else "calm" if e < 0.4 else "normal"
        out.append(MusicSection(round(a, 3), round(b, 3), label, round(e, 3), feel))
    return out


def _mood(y, sr, tempo, e_norm, S, freqs) -> dict[str, float]:
    """Simple interpretable mood descriptors (0..1) used for music matching."""
    import librosa
    cent = float(librosa.feature.spectral_centroid(S=S, sr=sr).mean())
    brightness = float(np.clip((cent - 1000) / 3000, 0, 1))
    dyn = float(np.clip(np.percentile(e_norm, 90) - np.percentile(e_norm, 20), 0, 1))
    energy = float(np.mean(e_norm))
    low = float(S[freqs < 150].sum() / (S.sum() + 1e-9))
    pace = float(np.clip((tempo - 70) / 100, 0, 1))
    return {
        "energy": round(energy, 3), "pace": round(pace, 3), "brightness": round(brightness, 3),
        "dynamics": round(dyn, 3), "bass": round(float(np.clip(low * 4, 0, 1)), 3),
        "calm": round(float(np.clip(1 - 0.6 * energy - 0.4 * pace, 0, 1)), 3),
        "epic": round(float(np.clip(0.5 * dyn + 0.3 * energy + 0.2 * (1 - brightness), 0, 1)), 3),
    }


_KEYS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def _key(y, sr) -> str:
    import librosa
    chroma = librosa.feature.chroma_stft(y=y[: sr * 60], sr=sr).mean(1)
    major = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    minor = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    best, name = -9.0, ""
    for i in range(12):
        for prof, suf in ((major, ""), (minor, "m")):
            c = float(np.corrcoef(np.roll(prof, i), chroma)[0, 1])
            if c > best:
                best, name = c, _KEYS[i] + suf
    return name
