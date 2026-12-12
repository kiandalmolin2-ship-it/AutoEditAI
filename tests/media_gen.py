"""Synthetic, reproducible test media generated with FFmpeg (no external downloads).

Every clip has a *known ground truth* (cut positions, motion direction, tempo,
speech/silence pattern) so tests can verify results objectively.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

FF = ["ffmpeg", "-y", "-v", "error", "-nostdin"]


def _run(args):
    subprocess.run(FF + args, check=True)


def pan_clip(out: Path, seconds=4.0, fps=25, size="640x360", speed=120, direction=1, blur=False):
    """Camera pans over a large detailed image. direction=1 -> content moves left (camera pans right)."""
    w, h = map(int, size.split("x"))
    x = f"{'' if direction > 0 else '800-'}t*{speed}"
    vf = f"crop={w}:{h}:x='{x}':y=200"
    if blur:
        vf += ",boxblur=10:2"
    _run(["-f", "lavfi", "-i", f"mandelbrot=s=1920x1080:rate={fps}:start_scale=0.3:end_scale=0.3",
          "-t", str(seconds), "-vf", vf, "-r", str(fps), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset",
          "ultrafast", str(out)])
    return out


def zoom_clip(out: Path, seconds=4.0, fps=25, size="640x360"):
    """Push-in (content grows) using the zooming mandelbrot source."""
    _run(["-f", "lavfi", "-i", f"mandelbrot=s={size}:rate={fps}:end_scale=0.05",
          "-t", str(seconds), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(out)])
    return out


def static_clip(out: Path, seconds=3.0, fps=25, size="640x360", src="testsrc2", dark=False):
    vf = "eq=brightness=-0.45" if dark else "null"
    _run(["-f", "lavfi", "-i", f"{src}=s={size}:rate={fps}", "-t", str(seconds), "-vf", vf,
          "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(out)])
    return out


def concat(out: Path, parts: list[Path], fps=25, size="640x360"):
    """Hard-cut concatenation; returns list of cut times (ground truth)."""
    inputs, filt, durs = [], "", []
    for i, p in enumerate(parts):
        inputs += ["-i", str(p)]
        filt += f"[{i}:v]scale={size.replace('x', ':')},fps={fps},setsar=1[v{i}];"
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                  str(p)], capture_output=True, text=True).stdout)
        durs.append(d)
    filt += "".join(f"[v{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=0[out]"
    _run(inputs + ["-filter_complex", filt, "-map", "[out]", "-pix_fmt", "yuv420p", "-c:v", "libx264",
                   "-preset", "ultrafast", str(out)])
    return list(np.cumsum(durs)[:-1])


def click_music(out: Path, bpm=120.0, seconds=30.0, sr=22050, drop_at: float | None = 16.0,
                break_at: float | None = None):
    """Drum-machine style track with a known tempo, downbeat accents and an energy drop."""
    t = np.arange(int(seconds * sr)) / sr
    y = np.zeros_like(t)
    beat = 60.0 / bpm
    n = int(seconds / beat)
    for i in range(n):
        s = int(i * beat * sr)
        L = int(0.12 * sr)
        env = np.exp(-np.arange(L) / (0.02 * sr))
        freq = 60 if i % 4 == 0 else 120
        amp = 0.9 if i % 4 == 0 else 0.5
        if drop_at and i * beat >= drop_at:
            amp *= 1.0
        elif drop_at:
            amp *= 0.45
        if break_at and break_at <= i * beat < break_at + 4 * beat:
            amp *= 0.1
        tt = np.arange(L) / sr
        sweep = 2 * np.pi * (freq * tt + 90 * (1 - np.exp(-tt / 0.01)) * 0.01)  # pitch-drop kick
        click = np.random.default_rng(1000 + i).normal(0, 1, L) * np.exp(-tt / 0.003)
        seg = amp * (env * np.sin(sweep) + 0.5 * click)
        y[s:s + L] += seg[: len(y[s:s + L])]
        # hi-hat on off-beats
        hs = int((i + 0.5) * beat * sr)
        noise = np.random.default_rng(i).normal(0, 0.08, int(0.03 * sr)) * (1.6 if drop_at and i * beat >= drop_at else 1)
        y[hs:hs + len(noise)] += noise[: len(y[hs:hs + len(noise)])]
    pad = 0.15 * np.sin(2 * np.pi * 220 * t) * (1.0 if not drop_at else np.where(t >= drop_at, 1.0, 0.3))
    y = (y + pad) / 1.6
    sf.write(str(out), y.astype(np.float32), sr)
    return out


def speech_like(out: Path, pattern: list[tuple[float, float]], seconds: float, sr=16000, noise=0.003,
                pitch=140.0):
    """Voiced, formant-like bursts at given (start, end) intervals - ground truth for VAD/pause tests."""
    t = np.arange(int(seconds * sr)) / sr
    y = np.random.default_rng(0).normal(0, noise, len(t))
    for a, b in pattern:
        idx = (t >= a) & (t < b)
        tt = t[idx]
        f0 = pitch * (1 + 0.1 * np.sin(2 * np.pi * 3 * tt))
        ph = 2 * np.pi * np.cumsum(f0) / sr
        sig = sum(np.sin(k * ph) / k for k in range(1, 12))
        syll = 0.5 + 0.5 * np.sin(2 * np.pi * 4.5 * tt) ** 2
        y[idx] += 0.25 * sig * syll
    sf.write(str(out), y.astype(np.float32), sr)
    return out


def mux(out: Path, video: Path, audio: Path):
    _run(["-i", str(video), "-i", str(audio), "-c:v", "copy", "-c:a", "aac", "-shortest", str(out)])
    return out
