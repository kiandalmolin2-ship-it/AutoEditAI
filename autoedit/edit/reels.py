"""Reels / Shorts / TikTok (9:16) planner and automatic vertical reframing."""
from __future__ import annotations

import numpy as np

from ..models import EditPlan, MusicAnalysis, PlanClip, Shot, Transcript, VideoAnalysis, Segment
from ..text import subtitles as subs
from ..text.highlights import find_highlights
from ..text.transcript_edit import find_issues, keep_ranges, remap_words
from .montage import split_long_shots, plan_montage


def face_x_series(shots: list[Shot], source: str, a: float, b: float) -> tuple[np.ndarray, np.ndarray]:
    pts = [(f.time, f.x) for s in shots if s.source == source for f in s.face_track if a - 0.3 <= f.time <= b + 0.3]
    if not pts:
        return np.array([]), np.array([])
    pts.sort()
    return np.array([p[0] for p in pts]), np.array([p[1] for p in pts])


def reframe(clips: list[PlanClip], shots: list[Shot], src_aspect: dict[str, float], tgt_aspect: float,
            split_threshold: float = 0.12, min_piece: float = 1.0) -> list[PlanClip]:
    """Set pan (and split clips) so the face / active speaker stays in the 9:16 window.

    Pan is a normalised offset of the window centre: 0 = centre, -1 / +1 = left /
    right edge of the source. Without faces, the composition centre is kept.
    """
    out: list[PlanClip] = []
    for c in clips:
        if c.track_type != "video":
            out.append(c)
            continue
        asp = src_aspect.get(c.source, 16 / 9)
        if asp <= tgt_aspect * 1.05:  # already vertical
            out.append(c)
            continue
        ts, xs = face_x_series(shots, c.source, c.src_in, c.src_out)
        if len(xs) == 0:
            out.append(c)
            continue
        # smooth to avoid jitter, then split where the subject moves away
        k = min(5, len(xs))
        xs = np.convolve(np.pad(xs, (k // 2, k - 1 - k // 2), mode="edge"), np.ones(k) / k, mode="valid")
        pieces = []
        cur_start, cur_x = c.src_in, float(np.median(xs[: max(1, len(xs) // 4)]))
        for t, x in zip(ts, xs):
            if t <= c.src_in or t >= c.src_out:
                continue
            if abs(x - cur_x) > split_threshold and (t - cur_start) >= min_piece and c.src_out - t >= min_piece:
                pieces.append((cur_start, float(t), cur_x))
                # settle on where the subject *goes* (ignore the smoothing transition)
                ahead = xs[(ts >= t) & (ts <= t + min_piece)]
                cur_start, cur_x = float(t), float(np.median(ahead)) if len(ahead) else float(x)
        pieces.append((cur_start, c.src_out, cur_x))
        rec = c.record
        for a, b, x in pieces:
            # window width in source-normalised units
            win = tgt_aspect / asp
            centre = float(np.clip(x, win / 2, 1 - win / 2))
            nc = PlanClip(**{**c.to_dict(), "src_in": round(a, 4), "src_out": round(b, 4), "record": round(rec, 4),
                             "pan": round((centre - 0.5) * 2, 4), "transition_in": c.transition_in if a == c.src_in
                             else "", "transition_in_dur": c.transition_in_dur if a == c.src_in else 0.0,
                             "fade_in": c.fade_in if a == c.src_in else 0.0,
                             "fade_out": c.fade_out if b == c.src_out else 0.0})
            out.append(nc)
            rec += (b - a) / c.speed
    return out


def plan_reels_from_speech(analysis: VideoAnalysis, transcript: Transcript, rules: dict,
                           music: MusicAnalysis | None = None, base_name: str = "Reel") -> list[EditPlan]:
    count = int(rules.get("clip_count", 3))
    lo, hi = rules.get("clip_length", [15, 60])
    hls = find_highlights(transcript.segments, count=count, min_len=lo, max_len=hi, shots=analysis.shots,
                          make_hook=rules.get("hook", True))
    plans = []
    asp = {analysis.media.path: analysis.media.aspect or 16 / 9}
    tgt = rules["width"] / rules["height"]
    for n, h in enumerate(hls, 1):
        plan = EditPlan(name=f"{base_name} {n}", profile=rules.get("id", ""), width=rules["width"],
                        height=rules["height"], fps=rules["fps"])
        plan.log.append(f"Highlight {n}: {h.start:.1f}-{h.end:.1f}s, Score {h.score:.2f} ({', '.join(h.reasons)})")
        words = [w for w in transcript.words if h.start - 0.01 <= w.start and w.end <= h.end + 0.01]
        seg_words = [Segment(start=h.start, end=h.end, text=h.text, words=words)]
        rec = 0.0
        all_words = []
        if h.hook:
            ha, hb, ht = h.hook
            plan.log.append(f"Hook vorangestellt: „{ht}“")
            hook_words = [w for w in words if ha - 0.01 <= w.start and w.end <= hb + 0.01]
            a, b = max(0.0, ha - 0.08), hb + 0.15
            plan.clips.append(PlanClip(source=analysis.media.path, src_in=a, src_out=b, record=0.0, role="main",
                                       with_audio=True, note="Hook"))
            plan.clips.append(PlanClip(source=analysis.media.path, src_in=a, src_out=b, record=0.0,
                                       track_type="audio", track=2, role="speech", note="Hook"))
            all_words += [type(w)(**{**w.to_dict(), "start": w.start - a, "end": w.end - a}) for w in hook_words]
            rec = b - a
        issues = find_issues(seg_words[0].words, {**rules, "remove_pauses": True, "max_pause": 0.45,
                                                  "keep_pause": 0.15})
        keeps = keep_ranges(seg_words[0].words, issues, analysis.media.duration, head=0.08, tail=0.25)
        start_rec = rec
        for a, b in keeps:
            plan.clips.append(PlanClip(source=analysis.media.path, src_in=a, src_out=b, record=round(rec, 4),
                                       role="main", note="Highlight"))
            plan.clips.append(PlanClip(source=analysis.media.path, src_in=a, src_out=b, record=round(rec, 4),
                                       track_type="audio", track=2, role="speech"))
            rec += b - a
        for w in remap_words(seg_words[0].words, keeps):
            all_words.append(type(w)(**{**w.to_dict(), "start": w.start + start_rec, "end": w.end + start_rec}))
        if plan.clips:
            plan.clips[0].fade_in = 0.0
            last_v = [c for c in plan.clips if c.track_type == "video"][-1]
            last_v.fade_out = 0.4  # end sequence: short fade out
        plan.duration = rec
        if rules.get("subtitles", True):
            plan.subtitles = subs.build_cues(all_words, mode=rules.get("subtitle_mode", "social"))
            plan.subtitle_style = {**rules.get("subtitle_style", {}), "mode": rules.get("subtitle_mode", "social")}
        if rules.get("reframe", True):
            plan.clips = reframe(plan.clips, analysis.shots, asp, tgt)
        if music is not None and rules.get("music", True):
            ln = min(plan.duration, music.end_time or music.duration)
            plan.clips.append(PlanClip(source=music.path, src_in=0.0, src_out=ln, record=0.0, track_type="audio",
                                       track=3, role="music", volume_db=-20.0, fade_in=0.5, fade_out=1.5))
            plan.music = music.path
        plans.append(plan)
    return plans


def plan_reels_montage(shots: list[Shot], music: MusicAnalysis | None, rules: dict, base_name: str = "Reel",
                       src_aspect: dict[str, float] | None = None) -> list[EditPlan]:
    plans = []
    shots = split_long_shots(shots, rules)  # sections of long takes, so each reel can use other moments
    remaining = list(shots)
    tgt = rules["width"] / rules["height"]
    for n in range(1, int(rules.get("clip_count", 1)) + 1):
        plan = plan_montage(remaining, music, dict(rules), name=f"{base_name} {n}")
        if not plan.clips:
            break
        # hook: the strongest shot is moved to the very start (first beat) by the planner's
        # "open" role; for reels we additionally punch-in on drops for energy
        for c in plan.clips:
            if c.track_type == "video" and ("drop" in c.note or "climax" in c.note):
                c.zoom = 1.08
        if rules.get("reframe", True):
            plan.clips = reframe(plan.clips, shots, src_aspect or {}, tgt)
        used = {c.shot_id for c in plan.clips}
        remaining = [s for s in remaining if s.id not in used] or list(shots)
        plans.append(plan)
    return plans
