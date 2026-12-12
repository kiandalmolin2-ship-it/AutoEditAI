"""Music library: scanning licensed local music (incl. Epidemic Sound downloads),
matching tracks to the video, and Epidemic Sound search briefs.

Epidemic Sound integration (honest scope, see docs/MACHBARKEIT.md):
Epidemic Sound offers no public API for end users and its Resolve plugin
exposes no documented automation interface. AutoEdit AI therefore
  1. scans the folder(s) where the user's licensed Epidemic downloads land,
  2. considers audio clips already in the Resolve media pool (the Epidemic
     plugin imports tracks there) - read via the documented Resolve API,
  3. ranks all candidates by tempo / energy / mood / length fit,
  4. generates a precise search brief (keywords, BPM, length, structure)
     that the user pastes into the Epidemic plugin when no local track fits.
No credentials are read, no plugin files are touched, nothing is scraped.
"""
from __future__ import annotations

import logging
import os
import re
import urllib.parse
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable, Iterable

from ..media.cache import Cache
from ..media.probe import AUDIO_EXT
from ..models import MusicAnalysis, VideoAnalysis
from .music import analyze_music

log = logging.getLogger(__name__)

MOOD_WORDS = {
    "cinematic": ["cinematic", "film", "score", "trailer", "orchestral"],
    "epic": ["epic", "heroic", "trailer", "anthem", "rise"],
    "emotional": ["emotional", "sentimental", "heart", "tender", "piano", "hope"],
    "atmospheric": ["ambient", "atmos", "dream", "space", "drift"],
    "energetic": ["energetic", "power", "drive", "action", "hype", "workout"],
    "electronic": ["electro", "edm", "synth", "house", "techno", "bass", "dubstep", "phonk"],
    "upbeat": ["upbeat", "happy", "fun", "bright", "summer", "sunny"],
    "calm": ["calm", "soft", "gentle", "relax", "lofi", "lo-fi", "acoustic", "chill"],
    "corporate": ["corporate", "business", "inspiring", "tech"],
    "travel": ["travel", "journey", "adventure", "explore", "wander"],
    "documentary": ["documentary", "story", "minimal", "pulse"],
    "chill": ["chill", "lofi", "lo-fi", "laid back", "groove"],
    "positive": ["positive", "happy", "uplift", "sunny", "good"],
    "powerful": ["power", "strong", "rock", "heavy", "aggressive"],
    "modern": ["modern", "pop", "trap", "future"],
    "ambient": ["ambient", "drone", "pad", "texture"],
}

# Expected audio-feature profile of each mood (energy, pace, dynamics, brightness)
MOOD_FEATURES = {
    "cinematic": {"dynamics": 0.7, "energy": 0.5}, "epic": {"dynamics": 0.8, "energy": 0.65},
    "emotional": {"energy": 0.4, "pace": 0.35}, "atmospheric": {"energy": 0.3, "pace": 0.3},
    "energetic": {"energy": 0.8, "pace": 0.7}, "electronic": {"bass": 0.6, "energy": 0.7},
    "upbeat": {"energy": 0.65, "pace": 0.6, "brightness": 0.5}, "calm": {"energy": 0.3, "pace": 0.3},
    "corporate": {"energy": 0.5, "pace": 0.5}, "travel": {"energy": 0.6, "pace": 0.55},
    "documentary": {"energy": 0.4, "dynamics": 0.4}, "chill": {"energy": 0.4, "pace": 0.35},
    "positive": {"energy": 0.6, "brightness": 0.5}, "powerful": {"energy": 0.85, "bass": 0.6},
    "modern": {"energy": 0.6, "bass": 0.5}, "ambient": {"energy": 0.25, "dynamics": 0.3},
}


@dataclass
class Track:
    path: str
    title: str
    artist: str = ""
    source: str = "local"  # local, epidemic, resolve_pool
    duration: float = 0.0
    bpm: float = 0.0
    mood: dict = field(default_factory=dict)
    keywords: list = field(default_factory=list)
    has_drop: bool = False
    score: float = 0.0
    reasons: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def parse_filename(path: str) -> tuple[str, str, bool]:
    """Epidemic downloads are usually named 'ES_<Title> - <Artist>.ext'."""
    stem = Path(path).stem
    is_es = stem.startswith("ES_") or "epidemic" in path.lower()
    stem = re.sub(r"^ES_", "", stem)
    stem = re.sub(r"\((?:STEMS?|Instrumental|Version \d+|\d+)\)", "", stem, flags=re.I).strip()
    if " - " in stem:
        title, artist = stem.split(" - ", 1)
    else:
        title, artist = stem, ""
    return title.strip(), artist.strip(), is_es


def scan_folders(folders: Iterable[str], epidemic_folder: str = "") -> list[str]:
    out = []
    for folder in [f for f in list(folders) + [epidemic_folder] if f]:
        if not os.path.isdir(folder):
            log.warning("Musikordner nicht gefunden: %s", folder)
            continue
        for root, _, files in os.walk(folder):
            for f in files:
                if Path(f).suffix.lower() in AUDIO_EXT and "stem" not in f.lower():
                    out.append(os.path.join(root, f))
    return sorted(set(out))


def build_library(paths: list[str], cache: Cache | None = None, epidemic_folder: str = "",
                  progress: Callable[[float, str], None] | None = None, extra_sources: dict | None = None
                  ) -> list[tuple[Track, MusicAnalysis]]:
    lib = []
    for i, p in enumerate(paths):
        try:
            ma = analyze_music(p, cache)
        except Exception as e:  # damaged file -> reported, skipped
            log.warning("Musik übersprungen (%s): %s", p, e)
            continue
        title, artist, is_es = parse_filename(p)
        src = (extra_sources or {}).get(p) or ("epidemic" if is_es or (epidemic_folder and
                                                                       p.startswith(epidemic_folder)) else "local")
        kw = [m for m, words in MOOD_WORDS.items() if any(w in p.lower() for w in words)]
        lib.append((Track(path=p, title=title, artist=artist, source=src, duration=ma.duration, bpm=ma.bpm,
                          mood=ma.mood, keywords=kw, has_drop=bool(ma.drops)), ma))
        if progress:
            progress((i + 1) / max(1, len(paths)), f"Musik analysiert: {title}")
    return lib


def video_energy(analyses: list[VideoAnalysis]) -> float:
    shots = [s for a in analyses for s in a.shots if s.usable]
    if not shots:
        return 0.5
    mot = sum(min(1.0, s.motion.magnitude / 8) for s in shots) / len(shots)
    act = sum(1 for s in shots if s.shot_type in ("action", "vehicle")) / len(shots)
    return round(min(1.0, 0.25 + 0.5 * mot + 0.4 * act), 3)


def rank_tracks(lib: list[tuple[Track, MusicAnalysis]], rules: dict, target_duration: float,
                content_energy: float = 0.5, wanted_moods: list[str] | None = None) -> list[Track]:
    moods = wanted_moods or rules.get("music_mood", [])
    bpm_lo, bpm_hi = rules.get("music_bpm", [60, 180])
    ranked = []
    for tr, ma in lib:
        reasons, score = [], 0.0
        # tempo fit (half/double time accepted)
        bpm = ma.bpm
        fit_bpm = min(abs(b - (bpm_lo + bpm_hi) / 2) for b in (bpm, bpm * 2, bpm / 2))
        in_range = any(bpm_lo <= b <= bpm_hi for b in (bpm, bpm * 2, bpm / 2))
        s_bpm = 1.0 if in_range else max(0.0, 1 - fit_bpm / 60)
        score += 0.22 * s_bpm
        if in_range:
            reasons.append(f"Tempo {bpm:.0f} BPM passt")
        # mood: audio features + keywords
        feat_scores = []
        for m in moods:
            exp = MOOD_FEATURES.get(m, {})
            if exp:
                feat_scores.append(1 - sum(abs(ma.mood.get(k, 0.5) - v) for k, v in exp.items()) / len(exp))
        s_mood = max(feat_scores) if feat_scores else 0.5
        kw_hit = [m for m in moods if m in tr.keywords]
        if kw_hit:
            s_mood = min(1.0, s_mood + 0.25)
            reasons.append("Stimmung: " + ", ".join(kw_hit))
        score += 0.30 * s_mood
        # energy fit to the footage
        s_energy = 1 - abs(ma.mood.get("energy", 0.5) - content_energy)
        score += 0.15 * s_energy
        # length: track should cover target (with loop/stitch possible but penalised)
        if target_duration > 0:
            usable = ma.end_time or ma.duration
            if usable >= target_duration:
                s_len = 1.0 - min(0.4, (usable - target_duration) / max(target_duration, 1) * 0.1)
                reasons.append("Länge ausreichend")
            else:
                s_len = max(0.0, usable / target_duration - 0.2)
            score += 0.18 * s_len
        else:
            score += 0.09
        # structure: drops desired? interviews must avoid them
        if not rules.get("music_drops_allowed", True):
            score += 0.15 * (0.3 if ma.drops else 1.0)
            if not ma.drops:
                reasons.append("ohne störende Drops")
        else:
            want_drop = rules.get("base_pace") in ("dynamic", "very_fast") or content_energy > 0.6
            score += 0.15 * (1.0 if bool(ma.drops) == want_drop else 0.5)
            if ma.drops and want_drop:
                reasons.append("hat Drop für Höhepunkt")
        if tr.source in ("epidemic", "resolve_pool"):
            score += 0.02
        tr.score = round(score, 4)
        tr.reasons = reasons
        ranked.append(tr)
    return sorted(ranked, key=lambda t: -t.score)


def search_brief(rules: dict, analyses: list[VideoAnalysis], target_duration: float,
                 description: str = "", wanted_moods: list[str] | None = None) -> dict:
    """Search description for the Epidemic Sound plugin / website."""
    moods = wanted_moods or rules.get("music_mood", [])
    energy = video_energy(analyses)
    lo, hi = rules.get("music_bpm", [80, 130])
    tags = [t for a in analyses for s in a.shots for t in s.tags]
    content = sorted(set(tags), key=tags.count, reverse=True)[:4]
    structure = "ruhiger Aufbau, Steigerung, klarer Höhepunkt, sauberes Ende" if rules.get("music_drops_allowed", True) \
        else "gleichmässig, dezent, keine Drops, kein Gesang"
    vocals = "instrumental" if rules.get("mode") in ("interview", "youtube") or rules.get("subtitles") else \
        "instrumental bevorzugt"
    terms = list(dict.fromkeys(moods + (["drone", "aerial"] if "drone" in content else [])))
    query = " ".join(terms[:4])
    text = (f"Suche: {query} | Tempo {lo}-{hi} BPM | Länge mind. {int(target_duration)} s | {structure} | "
            f"{vocals} | Material: {', '.join(content) or 'gemischt'} | Energie {int(energy * 100)}%")
    if description:
        text += f" | Wunsch: {description}"
    url = "https://www.epidemicsound.com/music/search/?" + urllib.parse.urlencode({"term": query})
    return {"query": query, "text": text, "bpm": [lo, hi], "moods": moods, "min_length": int(target_duration),
            "energy": energy, "web_url": url, "instructions": (
                "1. In Resolve das Epidemic-Sound-Panel öffnen (Workspace > Workflow Integrations > Epidemic Sound).\n"
                f"2. Nach '{query}' suchen, Filter BPM {lo}-{hi} setzen.\n"
                "3. Track in den Media Pool übernehmen oder in den überwachten Musikordner herunterladen.\n"
                "4. In AutoEdit AI 'Musik neu einlesen' klicken - der Track wird analysiert und automatisch verwendet.")}
