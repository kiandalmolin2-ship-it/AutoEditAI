"""Interview / talking-head planner: text-based edit, multicam by active speaker,
subtitles, music bed with ducking.

Multiple camera files of the same conversation are synchronised by
cross-correlating their audio envelopes (like Resolve's "Auto Sync Audio").
For every kept speech range the camera whose framed face shows the most
mouth movement (i.e. the active speaker) is chosen, with a minimum shot
length to avoid nervous switching.
"""
from __future__ import annotations

import numpy as np

from ..media.probe import load_audio
from ..models import EditPlan, Marker, PlanClip, Shot, Transcript, VideoAnalysis
from ..text import subtitles as subs
from ..text.transcript_edit import find_issues, keep_ranges, remap_words

ENV_SR = 100  # envelope sample rate for sync


def audio_offset(ref: str, other: str, max_offset: float = 120.0) -> tuple[float, float]:
    """Offset (s) such that other_time = ref_time - offset; plus confidence 0..1."""
    from scipy.signal import fftconvolve

    def env(p):
        y = load_audio(p, sr=8000)
        hop = 8000 // ENV_SR
        n = len(y) // hop
        e = np.abs(y[: n * hop]).reshape(n, hop).mean(1)
        e = np.log1p(e * 100)
        return (e - e.mean()) / (e.std() + 1e-9)

    a, b = env(ref), env(other)
    corr = fftconvolve(a, b[::-1], mode="full")
    lags = np.arange(-len(b) + 1, len(a))
    m = np.abs(lags) <= max_offset * ENV_SR
    corr, lags = corr[m], lags[m]
    k = int(np.argmax(corr))
    peak = corr[k] / min(len(a), len(b))
    return float(lags[k] / ENV_SR), float(np.clip(peak, 0, 1))


def speaking_score(shots: list[Shot], t0: float, t1: float) -> float:
    vals = [f.speaking for s in shots for f in s.face_track if t0 <= f.time <= t1]
    return float(np.mean(vals)) if vals else 0.0


def plan_interview(main: VideoAnalysis, transcript: Transcript, rules: dict, name: str = "Interview",
                   extra_cams: list[VideoAnalysis] | None = None, user_removed=None, user_restored=None,
                   plan: EditPlan | None = None, record_offset: float = 0.0, audio_source: str | None = None
                   ) -> tuple[EditPlan, list[tuple[float, float]]]:
    plan = plan or EditPlan(name=name, profile=rules.get("id", ""), width=rules["width"], height=rules["height"],
                            fps=rules["fps"])
    words = transcript.words
    seg_text = [(s.start, s.end, s.text) for s in transcript.segments]
    issues = find_issues(words, rules, seg_text)
    keeps = keep_ranges(words, issues, main.media.duration, user_removed, user_restored) \
        if rules.get("remove_pauses") or rules.get("remove_fillers") or user_removed else \
        [(max(0.0, words[0].start - 0.3), min(main.media.duration, words[-1].end + 0.5))] if words else \
        [(0.0, main.media.duration)]
    n_auto = sum(1 for i in issues if i.auto_remove)
    removed = sum(b - a for a, b in _invert(keeps, main.media.duration))
    plan.log.append(f"Interview: {len(words)} Wörter, {n_auto} automatische Kürzungen, "
                    f"{removed:.1f}s entfernt (nur Pausen/Wiederholungen/Füllwörter).")
    for iss in issues:
        if iss.kind in ("duplicate", "false_start", "uncertain"):
            plan.markers.append(Marker(0.0, "Yellow" if iss.kind == "uncertain" else "Orange",
                                       {"duplicate": "Doppelte Aussage?", "false_start": "Versprecher?",
                                        "uncertain": "Unsicheres Wort"}[iss.kind],
                                       f"{iss.text} – {iss.reason}"))
            plan.markers[-1].note += f" @src {iss.start:.2f}s"
            plan.markers[-1].time = -iss.start - 1  # resolved below to timeline time
    cams = [main] + list(extra_cams or [])
    offsets = {main.media.path: 0.0}
    for cam in cams[1:]:
        off, conf = audio_offset(main.media.path, cam.media.path)
        if conf < 0.15:
            plan.warnings.append(f"Kamera {cam.media.path} konnte nicht sicher synchronisiert werden "
                                 f"(Konfidenz {conf:.2f}) und wird nicht verwendet.")
            continue
        offsets[cam.media.path] = off
        plan.log.append(f"Kamera synchronisiert: {cam.media.path} Versatz {off:+.2f}s (Konfidenz {conf:.2f})")
    rec = record_offset
    current_cam, cam_since = main.media.path, 0.0
    for a, b in keeps:
        cam = current_cam
        if len(offsets) > 1:
            scores = {}
            for c in cams:
                if c.media.path not in offsets:
                    continue
                off = offsets[c.media.path]
                scores[c.media.path] = speaking_score(c.shots, a - off, b - off)
            best = max(scores, key=scores.get)  # type: ignore[arg-type]
            if best != current_cam and (rec - cam_since > 2.5) and scores[best] > scores.get(current_cam, 0) + 0.03:
                cam, cam_since = best, rec
            current_cam = cam
        off = offsets.get(cam, 0.0)
        ca, cb = a - off, b - off
        src_dur = next(c.media.duration for c in cams if c.media.path == cam)
        if ca < 0 or cb > src_dur:  # camera did not record this part -> main cam
            cam, ca, cb = main.media.path, a, b
        plan.clips.append(PlanClip(source=cam, src_in=round(ca, 4), src_out=round(cb, 4), record=round(rec, 4),
                                   track=1, role="main", note="Interview"))
        plan.clips.append(PlanClip(source=audio_source or main.media.path, src_in=round(a, 4), src_out=round(b, 4),
                                   record=round(rec, 4), track_type="audio", track=2, role="speech",
                                   note="Sprache"))
        rec += b - a
    # resolve marker times
    from ..text.transcript_edit import map_time
    for mk in plan.markers:
        if mk.time < 0:
            src = -mk.time - 1
            tt = map_time(src, keeps)
            mk.time = round(record_offset + tt, 3) if tt is not None else -1
    plan.markers = [m for m in plan.markers if m.time >= 0]
    plan.duration = max(plan.duration, rec)
    # subtitles on edited timeline
    if rules.get("subtitles", True):
        edited_words = remap_words(words, keeps)
        style = rules.get("subtitle_style", {})
        cues = subs.build_cues(edited_words, max_chars=style.get("max_chars", 42), max_lines=style.get("max_lines", 2),
                               mode=rules.get("subtitle_mode", "classic"))
        plan.subtitles.extend(subs.offset_cues(cues, record_offset))
    return plan, keeps


def _invert(keeps, duration):
    out, cur = [], 0.0
    for a, b in keeps:
        if a > cur:
            out.append((cur, a))
        cur = b
    if cur < duration:
        out.append((cur, duration))
    return out
