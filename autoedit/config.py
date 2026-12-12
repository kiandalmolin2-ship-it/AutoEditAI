"""Settings, paths and editing profiles."""
from __future__ import annotations

import copy
import json
import os
import platform
from pathlib import Path
from typing import Any

APP_NAME = "AutoEdit AI"
VERSION = "1.2.0"


def data_dir() -> Path:
    """Per-user data directory (cache, profiles, backups, logs)."""
    env = os.environ.get("AUTOEDIT_HOME")
    if env:
        base = Path(env)
    elif platform.system() == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "AutoEditAI"
    else:
        base = Path.home() / ".autoedit_ai"
    base.mkdir(parents=True, exist_ok=True)
    return base


DEFAULT_SETTINGS: dict[str, Any] = {
    "language": "de",
    "music_folders": [],            # scanned for licensed music (e.g. Epidemic Sound downloads)
    "epidemic_folder": "",          # explicit Epidemic Sound download folder
    "sfx_folders": [],
    "whisper_model": "large-v3",    # or a path to a CTranslate2 model (e.g. Swiss-German fine-tune)
    "whisper_compute_type": "auto",  # auto -> float16 on GPU, int8 on CPU
    "device": "auto",               # auto, cuda, cpu
    "still_duration": 5.0,          # length of a photo "clip" in seconds (should match Resolve's still duration)
    "analysis_fps": 5.0,            # frames per second sampled for vision analysis
    "analysis_width": 384,
    "use_proxies": True,
    "semantic_model": "auto",       # auto: use CLIP if installed, else heuristic
    "diarization": "auto",          # auto, pyannote, local, off
    "hf_token": "",                 # optional, only for pyannote (user supplied)
    "llm": {"provider": "none", "model": "", "api_key_env": "ANTHROPIC_API_KEY"},
    "timeline_builder": "auto",     # auto, api, fcpxml
    "append_end_inclusive": True,   # Resolve AppendToTimeline endFrame semantics
    "backup_before_edit": True,
    "loudness_target_lufs": -14.0,
    "speech_target_lufs": -16.0,
    "duck_db": -14.0,
    "levels_db": {"original": -6.0, "speech": 0.0, "music": -8.0, "sfx": -10.0},
    "subtitle_style": {
        "mode": "classic",          # classic, dynamic, social
        "font": "Arial", "size": 0.06, "color": "#FFFFFF", "highlight": "#FFD400",
        "background": "#000000A0", "position": "bottom", "animation": "none",
        "max_chars": 42, "max_lines": 2,
    },
    "recent_projects": [],
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "settings.json"
        self.data = copy.deepcopy(DEFAULT_SETTINGS)
        if self.path.exists():
            try:
                self.data = _merge(DEFAULT_SETTINGS, json.loads(self.path.read_text("utf-8")))
            except (OSError, json.JSONDecodeError):
                # Corrupt settings: keep a copy and start from defaults (reported in log)
                self.path.rename(self.path.with_suffix(".corrupt.json"))

    def __getitem__(self, k):
        return self.data[k]

    def get(self, k, default=None):
        return self.data.get(k, default)

    def update(self, values: dict) -> None:
        self.data = _merge(self.data, values)
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    def add_recent(self, entry: dict) -> None:
        rec = [r for r in self.data.get("recent_projects", []) if r.get("name") != entry.get("name")]
        self.data["recent_projects"] = ([entry] + rec)[:10]
        self.save()


# --------------------------------------------------------------------------- profiles
# Cut rules per profile. ``cut_ranges`` are the guide values from the spec, the
# planner adapts them to music energy and shot content.
BASE_RULES = {
    "mode": "montage",          # montage, interview, youtube, reels, drone
    "aspect": "16:9", "width": 1920, "height": 1080, "fps": 25.0,
    "target_duration": 60.0,
    "cut_ranges": {"very_fast": [0.3, 0.8], "dynamic": [0.8, 2.0], "normal": [2.0, 4.0], "calm": [4.0, 8.0]},
    "base_pace": "normal",
    "beat_sync": True,
    "prefer_downbeats": True,
    "transitions": "subtle",    # none, subtle, dynamic
    "speed_ramps": False,
    "music": True, "music_mood": ["cinematic"], "music_bpm": [70, 130],
    "music_drops_allowed": True,
    "subtitles": False, "subtitle_mode": "classic",
    "remove_pauses": False, "max_pause": 0.7, "keep_pause": 0.25,
    "remove_fillers": False,
    "broll": False, "reframe": False, "ducking": True,
    "min_quality": 0.35,
    "allow_shot_reuse": False,
    "color_suggestions": True,
    "hook": False, "end_card": False,
    "clip_count": 1, "clip_length": [15, 60],
    "story": False,
}

BUILTIN_PROFILES: dict[str, dict] = {
    "cinematic_drone": {"label": "Cinematic Drone", "mode": "drone", "width": 3840, "height": 2160,
                        "base_pace": "calm", "transitions": "subtle", "speed_ramps": True,
                        "music_mood": ["cinematic", "epic", "emotional", "atmospheric"], "music_bpm": [60, 120]},
    "instagram_reel": {"label": "Instagram Reel", "mode": "reels", "aspect": "9:16", "width": 1080, "height": 1920,
                       "fps": 30.0, "base_pace": "dynamic", "subtitles": True, "subtitle_mode": "social",
                       "reframe": True, "target_duration": 30.0, "transitions": "dynamic",
                       "music_mood": ["energetic", "modern", "upbeat"], "music_bpm": [100, 140],
                       "hook": True, "end_card": True, "clip_length": [15, 45]},
    "interview_ch": {"label": "Interview Schweiz", "mode": "interview", "subtitles": True, "subtitle_mode": "classic",
                     "remove_pauses": True, "remove_fillers": False, "music": True,
                     "music_mood": ["calm", "ambient", "corporate"], "music_drops_allowed": False,
                     "beat_sync": False, "target_duration": 0.0, "transitions": "none", "dialect": "ch"},
    "youtube": {"label": "YouTube", "mode": "youtube", "story": True, "broll": True, "subtitles": True,
                "remove_pauses": True, "target_duration": 300.0, "music_mood": ["upbeat", "modern", "positive"],
                "music_drops_allowed": False, "hook": True},
    # YouTube sub-profiles
    "yt_cinematic": {"label": "Cinematic YouTube", "mode": "youtube", "story": True, "broll": True,
                     "base_pace": "calm", "music_mood": ["cinematic", "emotional"], "target_duration": 300.0},
    "yt_travel": {"label": "Travel Vlog", "mode": "youtube", "story": True, "broll": True, "base_pace": "dynamic",
                  "music_mood": ["positive", "upbeat", "travel"], "target_duration": 480.0, "remove_pauses": True},
    "yt_lifestyle": {"label": "Lifestyle", "mode": "youtube", "story": True, "broll": True,
                     "music_mood": ["chill", "modern"], "remove_pauses": True, "target_duration": 420.0},
    "yt_documentary": {"label": "Documentary", "mode": "youtube", "story": True, "broll": True, "base_pace": "calm",
                       "music_mood": ["documentary", "ambient"], "music_drops_allowed": False, "target_duration": 600.0,
                       "transitions": "subtle", "remove_pauses": True},
    "yt_talking_head": {"label": "Talking Head", "mode": "youtube", "story": True, "broll": True,
                        "remove_pauses": True, "remove_fillers": True, "subtitles": True,
                        "music_mood": ["calm", "corporate"], "music_drops_allowed": False, "target_duration": 0.0},
    "yt_interview": {"label": "Interview", "mode": "interview", "subtitles": True, "remove_pauses": True,
                     "beat_sync": False, "music_drops_allowed": False, "transitions": "none", "target_duration": 0.0},
    "yt_action": {"label": "Action", "mode": "montage", "base_pace": "dynamic", "transitions": "dynamic",
                  "speed_ramps": True, "music_mood": ["energetic", "electronic", "powerful"], "music_bpm": [120, 175]},
    "yt_event": {"label": "Eventfilm", "mode": "montage", "base_pace": "normal", "transitions": "subtle",
                 "music_mood": ["upbeat", "emotional"], "target_duration": 180.0},
    # Social profiles
    "reel_fast": {"label": "Fast & Dynamic", "mode": "reels", "aspect": "9:16", "width": 1080, "height": 1920, "fps": 30.0,
                  "base_pace": "very_fast", "subtitles": True, "subtitle_mode": "social", "reframe": True,
                  "target_duration": 20.0, "transitions": "dynamic", "speed_ramps": True, "hook": True,
                  "music_mood": ["energetic", "electronic"], "music_bpm": [115, 160]},
    "reel_cinematic": {"label": "Cinematic Reel", "mode": "reels", "aspect": "9:16", "width": 1080, "height": 1920,
                       "fps": 30.0, "base_pace": "normal", "reframe": True, "target_duration": 30.0,
                       "music_mood": ["cinematic", "emotional"]},
    "reel_talking_head": {"label": "Talking Head Reel", "mode": "reels", "aspect": "9:16", "width": 1080, "height": 1920,
                          "fps": 30.0, "subtitles": True, "subtitle_mode": "social", "reframe": True,
                          "remove_pauses": True, "beat_sync": False, "music_drops_allowed": False,
                          "target_duration": 45.0, "clip_count": 3},
    "reel_podcast": {"label": "Podcast Clips", "mode": "reels", "aspect": "9:16", "width": 1080, "height": 1920, "fps": 30.0,
                     "subtitles": True, "subtitle_mode": "social", "reframe": True, "remove_pauses": True,
                     "beat_sync": False, "music": False, "clip_count": 3, "clip_length": [20, 60]},
    "reel_interview": {"label": "Interview Clips", "mode": "reels", "aspect": "9:16", "width": 1080, "height": 1920,
                       "fps": 30.0, "subtitles": True, "subtitle_mode": "social", "reframe": True,
                       "remove_pauses": True, "beat_sync": False, "music_drops_allowed": False, "clip_count": 3,
                       "dialect": "ch"},
    "reel_travel": {"label": "Travel Reel", "mode": "reels", "aspect": "9:16", "width": 1080, "height": 1920, "fps": 30.0,
                    "base_pace": "dynamic", "reframe": True, "target_duration": 25.0, "hook": True,
                    "music_mood": ["upbeat", "travel", "positive"]},
    "reel_drone": {"label": "Drone Reel", "mode": "drone", "aspect": "9:16", "width": 1080, "height": 1920, "fps": 30.0,
                   "base_pace": "normal", "reframe": True, "target_duration": 25.0, "speed_ramps": True,
                   "music_mood": ["cinematic", "epic"]},
    "reel_lifestyle": {"label": "Lifestyle Reel", "mode": "reels", "aspect": "9:16", "width": 1080, "height": 1920,
                       "fps": 30.0, "base_pace": "dynamic", "reframe": True, "subtitles": True,
                       "subtitle_mode": "social", "target_duration": 30.0, "music_mood": ["chill", "modern"]},
    "auto_cut": {"label": "Auto Cut (Musikmontage)", "mode": "montage", "base_pace": "normal",
                 "music_mood": ["cinematic", "upbeat"]},
}


class ProfileStore:
    def __init__(self, directory: Path | None = None):
        self.dir = directory or data_dir() / "profiles"
        self.dir.mkdir(parents=True, exist_ok=True)

    def names(self) -> list[dict]:
        out = [{"id": k, "label": v["label"], "builtin": True, "mode": v["mode"]} for k, v in BUILTIN_PROFILES.items()]
        for p in sorted(self.dir.glob("*.json")):
            try:
                d = json.loads(p.read_text("utf-8"))
                out.append({"id": p.stem, "label": d.get("label", p.stem), "builtin": False,
                            "mode": d.get("mode", "montage")})
            except (OSError, json.JSONDecodeError):
                continue
        return out

    def get(self, pid: str) -> dict:
        rules = copy.deepcopy(BASE_RULES)
        user = self.dir / f"{pid}.json"
        if user.exists():
            data = json.loads(user.read_text("utf-8"))
            base = BUILTIN_PROFILES.get(data.get("based_on", ""), {})
            rules = _merge(_merge(rules, base), data)
        elif pid in BUILTIN_PROFILES:
            rules = _merge(rules, BUILTIN_PROFILES[pid])
        else:
            raise KeyError(f"Unbekanntes Profil: {pid}")
        rules["id"] = pid
        return rules

    def save(self, pid: str, rules: dict) -> Path:
        safe = "".join(c for c in pid if c.isalnum() or c in "-_").strip() or "profil"
        if safe in BUILTIN_PROFILES:
            safe += "_custom"
        path = self.dir / f"{safe}.json"
        path.write_text(json.dumps(rules, indent=2, ensure_ascii=False), "utf-8")
        return path

    def delete(self, pid: str) -> bool:
        path = self.dir / f"{pid}.json"
        if path.exists():
            path.unlink()
            return True
        return False
