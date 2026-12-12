"""Media inspection with ffprobe and frame/audio decoding with FFmpeg.

Decoding happens through FFmpeg pipes at analysis resolution so each source is
decoded exactly once per analysis (vision and audio are separate streams).
Originals are only ever *read*.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Iterator

import numpy as np

from ..errors import DependencyMissing, MediaMissing, UnsupportedMedia, AudioCorrupt
from ..models import MediaInfo

VIDEO_EXT = {".mp4", ".mov", ".mxf", ".mkv", ".avi", ".m4v", ".mts", ".m2ts", ".braw", ".insv", ".lrv", ".webm"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp", ".heic", ".heif"}
# Resolve places stills with the "Standard still duration" (default 5 s); stills are planned within that.
# Overridden from the setting "still_duration" via set_still_duration().
STILL_SECONDS = 5.0
STILL_FPS = 25.0
AUDIO_EXT = {".wav", ".mp3", ".aac", ".m4a", ".flac", ".ogg", ".aif", ".aiff", ".opus"}

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW on Windows


def ffmpeg_bin(name: str = "ffmpeg") -> str:
    env = os.environ.get("AUTOEDIT_FFMPEG_DIR")
    if env:
        cand = Path(env) / (name + (".exe" if os.name == "nt" else ""))
        if cand.exists():
            return str(cand)
    exe = shutil.which(name)
    if not exe:
        raise DependencyMissing(f"{name} wurde nicht gefunden.")
    return exe


def run(cmd: list[str], timeout: float | None = None, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
    if check and proc.returncode != 0:
        raise UnsupportedMedia("FFmpeg-Verarbeitung fehlgeschlagen.",
                               detail=proc.stderr.decode("utf-8", "replace")[-2000:])
    return proc


def _fps(s: str | None) -> float:
    if not s or s in ("0/0", "N/A"):
        return 0.0
    try:
        return float(Fraction(s))
    except (ValueError, ZeroDivisionError):
        return 0.0


def set_still_duration(seconds) -> float:
    global STILL_SECONDS
    try:
        STILL_SECONDS = min(60.0, max(0.5, float(seconds)))
    except (TypeError, ValueError):
        STILL_SECONDS = 5.0
    return STILL_SECONDS


def is_image(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in IMAGE_EXT


def load_image(path: str) -> np.ndarray:
    """Photo as BGR uint8, rotated according to its EXIF orientation (phones store portrait photos
    as landscape pixels + orientation tag). HEIC needs the optional package pillow-heif."""
    from PIL import Image, ImageOps
    if os.path.splitext(path)[1].lower() in (".heic", ".heif"):
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except ImportError as e:
            raise UnsupportedMedia(f"HEIC-Foto kann nicht gelesen werden: {os.path.basename(path)}",
                                   hint="Paket pillow-heif installieren oder das Foto als JPEG exportieren.") from e
    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            arr = np.asarray(im)
    except UnsupportedMedia:
        raise
    except Exception as e:  # noqa: BLE001 - PIL raises many types for broken files
        raise UnsupportedMedia(f"Foto kann nicht gelesen werden: {os.path.basename(path)}", detail=str(e)) from e
    return np.ascontiguousarray(arr[:, :, ::-1])


def _probe_image(path: str) -> MediaInfo:
    from PIL import Image, ImageOps
    if os.path.splitext(path)[1].lower() in (".heic", ".heif"):
        h, w = load_image(path).shape[:2]
    else:
        try:
            with Image.open(path) as im:
                w, h = ImageOps.exif_transpose(im).size
        except Exception as e:  # noqa: BLE001
            raise UnsupportedMedia(f"Foto kann nicht gelesen werden: {os.path.basename(path)}",
                                   detail=str(e)) from e
    return MediaInfo(path=os.path.abspath(path), duration=STILL_SECONDS, has_video=True, has_audio=False,
                     width=int(w), height=int(h), fps=STILL_FPS, codec="image", is_image=True,
                     size_bytes=os.path.getsize(path))


def probe(path: str) -> MediaInfo:
    if not os.path.exists(path):
        raise MediaMissing(f"Datei nicht gefunden: {path}")
    if is_image(path):
        return _probe_image(path)
    proc = subprocess.run([ffmpeg_bin("ffprobe"), "-v", "error", "-print_format", "json", "-show_format",
                           "-show_streams", path], capture_output=True, creationflags=_NO_WINDOW)
    if proc.returncode != 0:
        raise UnsupportedMedia(f"Datei kann nicht gelesen werden: {os.path.basename(path)}",
                               detail=proc.stderr.decode("utf-8", "replace"))
    data = json.loads(proc.stdout or b"{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(fmt.get("duration") or (v or a or {}).get("duration") or 0.0)
    info = MediaInfo(path=os.path.abspath(path), duration=duration, has_video=v is not None,
                     has_audio=a is not None, size_bytes=int(fmt.get("size") or 0))
    if v:
        info.width, info.height = int(v.get("width", 0)), int(v.get("height", 0))
        r = _fps(v.get("r_frame_rate"))
        avg = _fps(v.get("avg_frame_rate"))
        info.fps = avg or r
        info.is_variable_fps = bool(r and avg and abs(r - avg) / r > 0.02)
        info.codec = v.get("codec_name", "")
        rot = v.get("tags", {}).get("rotate")
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = sd["rotation"]
        info.rotation = int(float(rot)) % 360 if rot is not None else 0
        if info.rotation in (90, 270):
            info.width, info.height = info.height, info.width
        info.is_high_frame_rate = info.fps >= 47.0
    if a:
        info.audio_channels = int(a.get("channels", 0))
        info.sample_rate = int(a.get("sample_rate", 0) or 0)
    if duration <= 0:
        raise UnsupportedMedia(f"Datei hat keine lesbare Dauer: {os.path.basename(path)}")
    return info


def iter_frames(path: str, fps: float, width: int, start: float = 0.0, duration: float | None = None,
                gray: bool = False) -> Iterator[tuple[float, np.ndarray]]:
    """Yield (timestamp, frame) sampled at ``fps`` and scaled to ``width``.

    Frames are BGR uint8 (or gray). Uses hardware decoding when available.
    """
    info = probe(path)
    if not info.has_video:
        return
    height = int(round(width * info.height / max(info.width, 1) / 2) * 2)
    if info.is_image:
        import cv2
        # a photo is a still "clip" of STILL_SECONDS: the same frame at every sample time
        img = cv2.resize(load_image(path), (width, height), interpolation=cv2.INTER_AREA)
        if gray:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        end = min(info.duration, start + duration) if duration else info.duration
        n = max(0, int(np.ceil((end - start) * fps - 1e-6)))
        for i in range(n):
            yield start + i / fps, img
        return
    pix = "gray" if gray else "bgr24"
    cmd = [ffmpeg_bin(), "-v", "error", "-nostdin"]
    if os.environ.get("AUTOEDIT_HWACCEL", "auto") != "off":
        cmd += ["-hwaccel", "auto"]
    if start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", path]
    if duration:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-vf", f"fps={fps},scale={width}:{height}:flags=area", "-an", "-f", "rawvideo", "-pix_fmt", pix, "-"]
    chans = 1 if gray else 3
    frame_bytes = width * height * chans
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
                            bufsize=frame_bytes * 4)
    try:
        i = 0
        while True:
            buf = proc.stdout.read(frame_bytes)  # type: ignore[union-attr]
            if len(buf) < frame_bytes:
                break
            arr = np.frombuffer(buf, np.uint8).reshape((height, width) if gray else (height, width, 3))
            yield start + i / fps, arr
            i += 1
    finally:
        proc.stdout.close()  # type: ignore[union-attr]
        proc.kill()
        proc.wait()


def load_audio(path: str, sr: int = 16000, mono: bool = True, start: float = 0.0,
               duration: float | None = None) -> np.ndarray:
    """Decode audio to float32 numpy (FFmpeg handles every container)."""
    if not os.path.exists(path):
        raise MediaMissing(f"Datei nicht gefunden: {path}")
    cmd = [ffmpeg_bin(), "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", path]
    if duration:
        cmd += ["-t", f"{duration:.3f}"]
    channels = 1
    if not mono:  # keep the native layout (an up-mix would scale levels by the pan law)
        info = probe(path)
        channels = 2 if info.audio_channels >= 2 else 1
    cmd += ["-vn", "-ac", str(channels), "-ar", str(sr), "-f", "f32le", "-"]
    proc = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
    if proc.returncode != 0:
        raise AudioCorrupt(f"Audio konnte nicht dekodiert werden: {os.path.basename(path)}",
                           detail=proc.stderr.decode("utf-8", "replace")[-1500:])
    data = np.frombuffer(proc.stdout, np.float32)
    if not mono:
        data = data.reshape(-1, 2).T if channels == 2 else np.vstack([data, data])
    return data.copy()


def make_proxy(path: str, out_dir: Path, height: int = 540) -> str:
    """Create (or reuse) a small H.264 proxy for faster repeated analysis."""
    out_dir.mkdir(parents=True, exist_ok=True)
    st = os.stat(path)
    out = out_dir / f"{Path(path).stem}_{int(st.st_mtime)}_{st.st_size % 100000}_p{height}.mp4"
    if out.exists() and out.stat().st_size > 0:
        return str(out)
    tmp = out.with_suffix(".part.mp4")
    run([ffmpeg_bin(), "-y", "-v", "error", "-i", path, "-vf", f"scale=-2:{height}", "-c:v", "libx264",
         "-preset", "veryfast", "-crf", "28", "-g", "12", "-c:a", "aac", "-b:a", "96k", str(tmp)])
    tmp.replace(out)
    return str(out)
