"""Export via Resolve's native render queue (documented Project render API)."""
from __future__ import annotations

import os
import time

from ..errors import TimelineError
from .connection import current_project

EXPORT_PRESETS = {
    "youtube_4k": {"label": "YouTube 4K (3840×2160, H.265)", "format": "mp4", "codec": ["H265", "H.265", "HEVC"],
                   "width": 3840, "height": 2160, "bitrate_kbps": 45000, "audio": "aac", "audio_kbps": 320},
    "youtube_1080": {"label": "YouTube 1080p (1920×1080, H.264)", "format": "mp4", "codec": ["H264", "H.264"],
                     "width": 1920, "height": 1080, "bitrate_kbps": 16000, "audio": "aac", "audio_kbps": 320},
    "reels": {"label": "Reels / TikTok / Shorts (1080×1920, H.264)", "format": "mp4", "codec": ["H264", "H.264"],
              "width": 1080, "height": 1920, "bitrate_kbps": 12000, "audio": "aac", "audio_kbps": 256},
    "reels_hevc": {"label": "Reels HEVC (1080×1920, H.265)", "format": "mp4", "codec": ["H265", "H.265", "HEVC"],
                   "width": 1080, "height": 1920, "bitrate_kbps": 9000, "audio": "aac", "audio_kbps": 256},
}


def _pick_codec(project, fmt: str, wanted: list[str]) -> str | None:
    codecs = project.GetRenderCodecs(fmt) or {}
    # GetRenderCodecs returns {description: codec_name}; prefer NVIDIA encoders when available
    names = list(codecs.items())
    for w in wanted:
        for desc, name in names:
            if w.lower() in desc.lower() and "nvidia" in desc.lower():
                return name
    for w in wanted:
        for desc, name in names:
            if w.lower() in desc.lower() or w.lower() == str(name).lower():
                return name
    return None


def queue_render(resolve, timeline_name: str, preset: str | dict, target_dir: str, file_name: str | None = None,
                 fps: float | None = None, start: bool = True) -> dict:
    proj = current_project(resolve)
    p = EXPORT_PRESETS[preset] if isinstance(preset, str) else preset
    tl = None
    for i in range(1, proj.GetTimelineCount() + 1):
        if proj.GetTimelineByIndex(i).GetName() == timeline_name:
            tl = proj.GetTimelineByIndex(i)
    if tl is None:
        raise TimelineError(f"Timeline '{timeline_name}' nicht gefunden.")
    proj.SetCurrentTimeline(tl)
    codec = _pick_codec(proj, p["format"], p["codec"])
    if not codec or not proj.SetCurrentRenderFormatAndCodec(p["format"], codec):
        raise TimelineError(f"Render-Codec {p['codec'][0]} in {p['format']} nicht verfügbar.",
                            hint="In Resolve unter Deliver prüfen, welche Codecs verfügbar sind.")
    os.makedirs(target_dir, exist_ok=True)
    settings = {"SelectAllFrames": True, "TargetDir": target_dir,
                "CustomName": file_name or timeline_name, "FormatWidth": int(p["width"]),
                "FormatHeight": int(p["height"]), "ExportVideo": True, "ExportAudio": True,
                "VideoQuality": int(p.get("bitrate_kbps", 0)) or 0, "AudioCodec": p.get("audio", "aac"),
                "AudioBitDepth": 16, "AudioSampleRate": 48000}
    if fps:
        settings["FrameRate"] = fps
    if not proj.SetRenderSettings(settings):
        # retry without optional keys that older versions reject
        for k in ("AudioBitDepth", "AudioSampleRate", "AudioCodec", "VideoQuality"):
            settings.pop(k, None)
        if not proj.SetRenderSettings(settings):
            raise TimelineError("Render-Einstellungen wurden von Resolve abgelehnt.")
    job = proj.AddRenderJob()
    if not job:
        raise TimelineError("Render-Job konnte nicht angelegt werden.")
    if start:
        proj.StartRendering([job], False)
    return {"job": job, "codec": codec, "target": os.path.join(target_dir, settings["CustomName"])}


def render_status(resolve, job: str) -> dict:
    proj = current_project(resolve)
    st = proj.GetRenderJobStatus(job) or {}
    return {"status": st.get("JobStatus", "?"), "progress": st.get("CompletionPercentage", 0),
            "eta": st.get("EstimatedTimeRemainingInMs"), "rendering": bool(proj.IsRenderingInProgress())}


def wait(resolve, job: str, timeout: float = 3600, poll: float = 2.0) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = render_status(resolve, job)
        if st["status"] in ("Complete", "Failed", "Cancelled"):
            return st
        time.sleep(poll)
    return render_status(resolve, job)
