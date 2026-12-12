"""Single-pass video analysis: shots, motion, quality, faces, content, score.

Each source is decoded once at low resolution (``analysis_fps``,
``analysis_width``); all metrics are computed from that stream. Results are
cached by file identity so re-analysis of unchanged media is instant.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Optional

import cv2
import numpy as np

from ..media.cache import Cache, file_key
from ..media import probe as probe_mod
from ..media.probe import probe, iter_frames
from ..models import FaceTrack, QualityInfo, Shot, VideoAnalysis
from . import quality as Q
from .faces import FaceDetector, framing_from_faces, mouth_activity
from .motion import FrameMotion, frame_motion, summarize
from .semantics import describe, get_model

log = logging.getLogger(__name__)
ANALYSIS_VERSION = 3

Progress = Callable[[float, str], None]


@dataclass
class _Sample:
    t: float
    hist: np.ndarray
    sharp: float
    exp: dict
    col: dict
    comp: float
    sky: float
    lines: float
    motion: FrameMotion
    faces: list = field(default_factory=list)
    persons: list = field(default_factory=list)
    mouth: list = field(default_factory=list)
    cps: tuple = (0.0, 0.0)
    gray_small: Optional[np.ndarray] = None
    rgb_key: Optional[np.ndarray] = None


def detect_cuts(hists: list[np.ndarray], times: list[float], min_len: float = 0.6,
                sensitivity: float = 1.0) -> list[float]:
    """Adaptive-threshold histogram cut detection. Returns cut times."""
    if len(hists) < 3:
        return []
    d = np.array([cv2.compareHist(hists[i - 1], hists[i], cv2.HISTCMP_BHATTACHARYYA) for i in range(1, len(hists))])
    med = float(np.median(d))
    mad = float(np.median(np.abs(d - med))) + 1e-3
    thr = max(0.30, med + 7.0 * mad / sensitivity)
    cuts: list[float] = []
    for i, v in enumerate(d):
        local = d[max(0, i - 3): i + 4]
        if v >= thr and v == local.max():
            t = times[i + 1]
            if not cuts or t - cuts[-1] >= min_len:
                if t - times[0] >= min_len and times[-1] - t >= min_len * 0.5:
                    cuts.append(t)
    return cuts


def refine_cut(path: str, approx: float, fps: float, window: float = 0.5) -> float:
    """Find the exact cut frame at native frame rate around ``approx``."""
    start = max(0.0, approx - window)
    prev = None
    best, best_t = -1.0, approx
    for t, fr in iter_frames(path, fps=max(fps, 1.0), width=96, start=start, duration=window * 2, gray=True):
        if prev is not None:
            dv = float(np.abs(fr.astype(np.int16) - prev.astype(np.int16)).mean())
            if dv > best:
                best, best_t = dv, t
        prev = fr
    return best_t


class VideoAnalyzer:
    def __init__(self, settings=None, cache: Cache | None = None):
        self.settings = settings
        self.fps = float(settings.get("analysis_fps", 5.0)) if settings else 5.0
        self.width = int(settings.get("analysis_width", 384)) if settings else 384
        if settings:
            probe_mod.set_still_duration(settings.get("still_duration", 5.0))
        self.cache = cache or Cache()
        self.faces = FaceDetector()
        self.semantic = get_model(settings.get("semantic_model", "auto") if settings else "auto")

    # ------------------------------------------------------------------ public
    def analyze(self, path: str, progress: Progress | None = None, use_cache: bool = True) -> VideoAnalysis:
        extra = f"-still{probe_mod.STILL_SECONDS}" if probe_mod.is_image(path) else ""
        key = file_key(path, f"v{ANALYSIS_VERSION}-{self.fps}-{self.width}{extra}")
        if use_cache:
            hit = self.cache.get("video", key)
            if hit:
                return VideoAnalysis.from_dict(hit)
        info = probe(path)
        result = VideoAnalysis(media=info, analysis_version=ANALYSIS_VERSION)
        if not info.has_video:
            return result
        samples = self._sample(path, info.duration, progress)
        if not samples:
            return result
        times = [s.t for s in samples]
        if info.is_image:
            cuts = []  # a photo is one still shot
        else:
            cuts = detect_cuts([s.hist for s in samples], times)
            cuts = [refine_cut(path, c, info.fps) for c in cuts] if info.fps else cuts
        bounds = [0.0] + cuts + [info.duration]
        for i in range(len(bounds) - 1):
            a, b = bounds[i], bounds[i + 1]
            ss = [s for s in samples if a <= s.t < b]
            if b - a < 0.2 or not ss:
                continue
            shot = self._shot(path, i, a, b, ss, info)
            if info.is_image:
                shot.tags = ["foto"] + [t for t in shot.tags if t != "foto"]
                shot.description = ("Foto: " + shot.description) if shot.description else "Foto"
            result.shots.append(shot)
        mark_duplicates(result.shots)
        self.cache.put("video", key, result.to_dict())
        return result

    # ------------------------------------------------------------------ internals
    def _sample(self, path: str, duration: float, progress: Progress | None) -> list[_Sample]:
        out: list[_Sample] = []
        prev_gray = None
        total = max(1, int(duration * self.fps))
        person_every = max(1, int(self.fps))  # HOG ~ once per second
        for i, (t, bgr) in enumerate(iter_frames(path, self.fps, self.width, start=0.0)):
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, (gray.shape[1] // 2, gray.shape[0] // 2), interpolation=cv2.INTER_AREA)
            mot = frame_motion(prev_gray, small) if prev_gray is not None else FrameMotion()
            faces = self.faces.faces(bgr)
            mouth = [mouth_activity(out[-1].gray_full, gray, f) if out and hasattr(out[-1], "gray_full") else 0.0
                     for f in faces]
            s = _Sample(t=t, hist=Q.hsv_hist(bgr), sharp=Q.sharpness(gray), exp=Q.exposure(gray),
                        col=Q.color_stats(bgr), comp=Q.composition(gray), sky=Q.sky_fraction(bgr),
                        lines=Q.line_structure(gray) if i % 5 == 0 else (out[-1].lines if out else 0.0),
                        motion=mot, faces=faces, mouth=mouth, cps=Q.center_periphery_sharpness(gray),
                        gray_small=small)
            s.gray_full = gray  # type: ignore[attr-defined]
            if i % person_every == 0:
                s.persons = self.faces.persons(bgr)
            elif out:
                s.persons = out[-1].persons
            s.rgb_key = cv2.cvtColor(cv2.resize(bgr, (224, int(224 * bgr.shape[0] / bgr.shape[1]))), cv2.COLOR_BGR2RGB)
            # free memory of older full grays
            if out and hasattr(out[-1], "gray_full") and len(out) > 1:
                try:
                    del out[-2].gray_full  # type: ignore[attr-defined]
                except AttributeError:
                    pass
            out.append(s)
            prev_gray = small
            if progress and i % 10 == 0:
                progress(min(0.99, i / total), f"Analysiere Bild {i}/{total}")
        for s in out:
            if hasattr(s, "gray_full"):
                del s.gray_full  # type: ignore[attr-defined]
        return out

    def _shot(self, path: str, idx: int, start: float, end: float, ss: list[_Sample], info) -> Shot:
        shot = Shot(id=f"{_short(path)}_{idx:03d}", source=path, start=round(start, 4), end=round(end, 4))
        # ---- quality
        sharp = np.array([s.sharp for s in ss])
        expo = np.array([s.exp["exposure"] for s in ss])
        comp = np.array([s.comp for s in ss])
        q = QualityInfo(sharpness=float(np.percentile(sharp, 60)), exposure=float(np.median(expo)),
                        clipped_highlights=float(np.median([s.exp["clipped_highlights"] for s in ss])),
                        crushed_shadows=float(np.median([s.exp["crushed_shadows"] for s in ss])),
                        contrast=float(np.median([s.exp["contrast"] for s in ss])),
                        saturation=float(np.median([s.col["saturation"] for s in ss])),
                        colorfulness=float(np.median([s.col["colorfulness"] for s in ss])),
                        composition=float(np.median(comp)),
                        brightness=float(np.median([s.exp["brightness"] for s in ss])),
                        color_temp_bias=float(np.median([s.col["color_temp_bias"] for s in ss])))
        if q.sharpness < 0.45:
            q.issues.append("unscharf")
        if q.exposure < 0.35:
            q.issues.append("überbelichtet" if q.brightness > 0.6 else "unterbelichtet" if q.brightness < 0.25
                            else "flaches Bild")
        if q.clipped_highlights > 0.08:
            q.issues.append("ausgefressene Lichter")
        shot.quality = q
        # ---- faces / persons / framing
        face_counts = [len(s.faces) for s in ss]
        shot.faces = int(np.median(face_counts)) if face_counts else 0
        shot.persons = int(np.median([len(s.persons) for s in ss]))
        sizes = [f[3] for s in ss for f in s.faces]
        speaking = []
        for s in ss:
            if s.faces:
                # active speaker: face with most mouth movement, else the largest face
                if len(s.faces) > 1 and s.mouth and max(s.mouth) > 0.1:
                    k = int(np.argmax(s.mouth))
                else:
                    k = int(np.argmax([f[2] * f[3] for f in s.faces]))
                f = s.faces[k]
                m = s.mouth[k] if k < len(s.mouth) else 0.0
                shot.face_track.append(FaceTrack(time=round(s.t, 3), x=f[0], y=f[1], w=f[2], h=f[3], speaking=m))
                speaking.append(m)
        aerial = 0.0
        sky = float(np.median([s.sky for s in ss]))
        lines = float(np.median([s.lines for s in ss]))
        c_sharp, p_sharp = np.median([s.cps[0] for s in ss]), np.median([s.cps[1] for s in ss])
        framing = framing_from_faces(sizes)
        if framing is None:
            if shot.persons:
                framing = "medium"
            elif c_sharp > 2.2 * p_sharp:
                framing = "detail"
            else:
                framing = "wide"
        shot.framing = framing
        # ---- motion
        sm = summarize([s.motion for s in ss], [s.t for s in ss], self.width // 2, self.fps)
        smooth_cam = sm.smoothness > 0.6
        if shot.faces == 0 and framing == "wide" and smooth_cam:
            aerial = 0.3 + 0.4 * min(1.0, sky * 2.5) + (0.3 if sm.kind != "static" else 0.0)
        top_down = sky < 0.02 and framing == "wide" and shot.faces == 0 and lines < 0.5 and \
            sm.kind in ("tilt_up", "tilt_down", "pan_left", "pan_right", "static") and smooth_cam and \
            abs(np.mean([s.motion.rot for s in ss])) > 0.002
        sm = summarize([s.motion for s in ss], [s.t for s in ss], self.width // 2, self.fps,
                       aerial_hint=aerial, top_down_hint=top_down)
        # reveal: pull-out or ascend where visual interest grows over time
        interest = [0.45 * s.sharp + 0.3 * s.col["colorfulness"] + 0.25 * s.comp for s in ss]
        if sm.drone_move in ("backward", "ascend", "lateral") and len(interest) > 4:
            if np.mean(interest[-len(interest) // 3:]) > np.mean(interest[: len(interest) // 3]) + 0.06:
                sm.drone_move = "reveal"
        if sm.drone_move and sm.subject_motion > 0.45 and sm.kind != "static":
            sm.drone_move = "follow"
        shot.motion = sm
        # ---- type
        talking = shot.faces >= 1 and framing in ("medium", "close") and sm.magnitude < 3 and \
            (np.mean(speaking) if speaking else 0) > 0.08
        if sm.drone_move:
            stype = "drone"
        elif talking:
            stype = "talking_head"
        elif framing == "detail":
            stype = "detail"
        elif sm.subject_motion > 0.5 or (sm.magnitude > 6 and sm.shake < 0.5):
            stype = "action"
        elif lines > 0.45 and shot.faces == 0:
            stype = "city"
        elif shot.faces or shot.persons:
            stype = "people"
        elif framing == "wide":
            stype = "landscape"
        else:
            stype = "general"
        tags = None
        if self.semantic is not None:
            try:
                keys = [s.rgb_key for s in ss[:: max(1, len(ss) // 3)]][:3]
                tags = self.semantic.classify(keys)
                if tags.get("car", 0) + tags.get("sports_car", 0) > 0.3 and stype in ("action", "general", "landscape"):
                    stype = "vehicle"
            except Exception as e:  # never fail the whole analysis because of the optional model
                log.warning("CLIP fehlgeschlagen: %s", e)
        shot.shot_type = stype
        shot.description, shot.tags = describe(stype, tags, sm.kind, sm.drone_move, shot.faces, shot.persons,
                                               talking)
        # ---- interest curve and best moment
        shot.curve_times = [round(s.t, 3) for s in ss]
        mot_curve = np.array(sm.curve) if sm.curve else np.zeros(len(ss))
        mot_n = mot_curve / (mot_curve.max() + 1e-6)
        face_bonus = np.array([0.15 if s.faces else 0.0 for s in ss])
        ic = np.array(interest) + 0.15 * mot_n + face_bonus
        shot.interest_curve = [round(float(v), 3) for v in ic]
        # avoid picking the first/last 10 % (often transitions or shaky starts)
        lo, hi = int(len(ic) * 0.1), max(int(len(ic) * 0.9), int(len(ic) * 0.1) + 1)
        shot.best_moment = float(ss[lo + int(np.argmax(ic[lo:hi]))].t)
        mid = ss[len(ss) // 2]
        shot.phash = Q.dhash(mid.gray_small) if mid.gray_small is not None else ""
        score_shot(shot)
        return shot


def score_shot(shot: Shot, style: str = "general") -> None:
    q, m = shot.quality, shot.motion
    stability = m.smoothness if shot.shot_type != "action" else max(m.smoothness, 0.6)
    content = 0.5
    if shot.shot_type in ("drone", "landscape"):
        content = 0.55 + 0.35 * min(1.0, q.colorfulness * 1.5)
    elif shot.shot_type in ("talking_head", "people"):
        content = 0.6 + 0.2 * min(1, shot.faces)
    elif shot.shot_type in ("action", "vehicle"):
        content = 0.55 + 0.4 * min(1.0, m.magnitude / 10)
    elif shot.shot_type == "detail":
        content = 0.55
    peak = max(shot.interest_curve) if shot.interest_curve else 0.5
    emotion = min(1.0, 0.4 * q.colorfulness + 0.3 * q.saturation + 0.3 * (1 if shot.faces else 0.4))
    detail = {
        "sharpness": round(q.sharpness, 3), "exposure": round(q.exposure, 3), "stability": round(stability, 3),
        "composition": round(q.composition, 3), "content": round(content, 3), "interest": round(min(1, peak), 3),
        "emotion": round(emotion, 3),
    }
    w = {"sharpness": 0.22, "exposure": 0.16, "stability": 0.18, "composition": 0.12, "content": 0.14,
         "interest": 0.10, "emotion": 0.08}
    score = sum(detail[k] * w[k] for k in w)
    if shot.duration < 0.8:
        score *= 0.7
    shot.score_detail = detail
    shot.score = round(float(score), 4)
    shot.usable, shot.reject_reason = True, ""
    if q.sharpness < 0.30:
        shot.usable, shot.reject_reason = False, "zu unscharf"
    elif q.exposure < 0.15:
        shot.usable, shot.reject_reason = False, "Belichtung unbrauchbar"
    elif m.shake > 0.75 and shot.shot_type != "action":
        shot.usable, shot.reject_reason = False, "stark verwackelt"
    elif shot.duration < 0.4:
        shot.usable, shot.reject_reason = False, "zu kurz"


def mark_duplicates(shots: list[Shot], max_dist: int = 6) -> None:
    """Mark near-identical shots (perceptual hash); keep the better one."""
    order = sorted(shots, key=lambda s: -s.score)
    kept: list[Shot] = []
    for s in order:
        dup = next((k for k in kept if s.phash and k.phash and Q.hamming(s.phash, k.phash) <= max_dist
                    and s.motion.kind == k.motion.kind), None)
        if dup:
            s.duplicate_of = dup.id
        else:
            kept.append(s)


def _short(path: str) -> str:
    import hashlib
    import os
    base = "".join(c for c in os.path.splitext(os.path.basename(path))[0] if c.isalnum())[:16]
    return f"{base}_{hashlib.md5(path.encode()).hexdigest()[:4]}"
