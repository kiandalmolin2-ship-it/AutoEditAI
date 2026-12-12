"""Music-driven montage planner (Auto Cut, Drone Editor, action/event profiles).

Decision process for every cut ("think like an editor"):
1. The music is mapped onto the timeline (window or intro+ending stitch so
   the edit ends with the song's real ending).
2. At timeline time t the *pace* is derived from the music section energy,
   build-ups (accelerating), drops (strong shot exactly on the drop) and the
   profile base pace. Pace -> guide range for the shot length (0.3-8 s).
3. The next shot is chosen by context: reserved hero shots for drop/climax,
   establishing wide shot first, calm ending shot last (pull-out / reveal /
   ascend preferred), framing variety (wide->medium->close, detail inserts),
   motion continuity, no same-source repetition, energy match.
4. The shot's own needs adjust the length: drone/camera moves should be
   seen (mostly) complete; static shots are cut around their best moment.
5. The cut is snapped to a beat (downbeat preferred for longer shots), never
   shorter than the minimum of the pace range.
6. Optional speed ramp on smooth moving shots that lead into a drop.
"""
from __future__ import annotations

import math
import copy
from dataclasses import dataclass

import numpy as np

from ..models import EditPlan, Marker, MusicAnalysis, PlanClip, Shot
from .color import suggest_color

PACES = ["very_fast", "dynamic", "normal", "calm"]
ENDING_MOVES = {"backward", "ascend", "reveal", "pull_out", "tilt_up"}
OPENING_MOVES = {"forward", "reveal", "flyover", "push_in", "descend", "orbit"}
MOTION_DIR = {"pan_left": -1, "pan_right": 1, "orbit_left": -1, "orbit_right": 1}


@dataclass
class MusicMap:
    """Maps music onto the timeline: list of (music_start, timeline_start, length)."""
    segments: list
    beats: list  # timeline seconds
    downbeats: list
    strength: list
    drops: list
    duration: float
    energy_t: np.ndarray
    energy_v: np.ndarray
    sections: list  # (tl_start, tl_end, label, energy)

    def energy_at(self, t: float) -> float:
        if len(self.energy_t) == 0:
            return 0.5
        return float(np.interp(t, self.energy_t, self.energy_v))

    def section_at(self, t: float):
        for s in self.sections:
            if s[0] <= t < s[1]:
                return s
        return self.sections[-1] if self.sections else (0, self.duration, "verse", 0.5)


def _map_music_time(ms: float, segs) -> float | None:
    for m0, t0, ln in segs:
        if m0 - 1e-6 <= ms < m0 + ln:
            return t0 + (ms - m0)
    return None


def map_music(ma: MusicAnalysis, target: float, allow_stitch: bool = True,
              window_start: float | None = None) -> MusicMap:
    """window_start: use the music exactly from this second on (the caller already placed the music,
    e.g. a continuous bed under a YouTube video), instead of choosing the best window."""
    end = ma.end_time or ma.duration
    db = ma.downbeats or ma.beats
    if window_start is not None and window_start < end - 1.0:
        ln = min(target, end - window_start) if target > 0 else end - window_start
        segs = [(float(window_start), 0.0, ln)]
        duration = ln
    elif target <= 0 or target >= end - 0.5:
        segs = [(0.0, 0.0, end)]
        duration = end
    else:
        # option A: last `target` seconds -> natural ending (snap start to a downbeat)
        start = end - target
        if db:
            later = [d for d in db if d >= start]
            start = later[0] if later else start
        climax_ok = start <= ma.climax <= end
        intro_long = start > 20
        if allow_stitch and intro_long and not climax_ok and len(db) > 8:
            # option B: intro (until a downbeat ~35 %) + ending part, both cut on downbeats
            a_target = target * 0.35
            A = min(db, key=lambda d: abs(d - a_target))
            rest = target - A
            B = min((d for d in db if d > A), key=lambda d: abs(d - (end - rest)), default=end - rest)
            segs = [(0.0, 0.0, A), (B, A, end - B)]
            duration = A + end - B
        elif climax_ok or not allow_stitch:
            segs = [(start, 0.0, end - start)]
            duration = end - start
        else:
            # option C: start at the beginning, end on a downbeat near target with fade
            stop = min(db, key=lambda d: abs(d - target)) if db else target
            segs = [(0.0, 0.0, stop)]
            duration = stop
    beats, strength = [], []
    for b, s in zip(ma.beats, ma.beat_strength or [1.0] * len(ma.beats)):
        t = _map_music_time(b, segs)
        if t is not None and t < duration - 0.05:
            beats.append(round(t, 4))
            strength.append(s)
    downs = [t for t in (_map_music_time(d, segs) for d in ma.downbeats) if t is not None and t < duration - 0.05]
    drops = [t for t in (_map_music_time(d, segs) for d in ma.drops) if t is not None and 2 < t < duration - 2]
    et, ev = [], []
    for t, v in zip(ma.energy_times, ma.energy_curve):
        tt = _map_music_time(t, segs)
        if tt is not None:
            et.append(tt)
            ev.append(v)
    order = np.argsort(et) if et else []
    sections = []
    for s in ma.sections:
        a, b = _map_music_time(s.start, segs), _map_music_time(max(s.start, s.end - 0.01), segs)
        if a is not None and b is not None and b > a:
            sections.append((a, b, s.label, s.energy))
    sections.sort()
    return MusicMap(segs, beats, sorted(downs), strength, drops, round(duration, 3),
                    np.array(et)[order] if len(et) else np.array([]),
                    np.array(ev)[order] if len(ev) else np.array([]), sections)


def synthetic_map(duration: float, bpm: float = 100.0) -> MusicMap:
    """Beat grid used when no music is wanted: cuts still get a regular rhythm."""
    period = 60.0 / bpm
    beats = list(np.round(np.arange(0, duration, period), 4))
    return MusicMap([(0.0, 0.0, duration)], beats, beats[::4], [1.0] * len(beats), [], duration,
                    np.array([0.0, duration]), np.array([0.5, 0.5]), [(0.0, duration, "verse", 0.5)])


# --------------------------------------------------------------------------- pacing
def pace_at(mm: MusicMap, t: float, base: str) -> str:
    e = float(np.mean([mm.energy_at(t + k * 0.5) for k in range(5)]))  # look ahead 2 s
    sec = mm.section_at(t + 0.5)
    level = 3 if e < 0.3 else 2 if e < 0.55 else 1 if e < 0.8 else 0
    base_shift = {"very_fast": -1.5, "dynamic": -0.7, "normal": 0, "calm": 1.0}.get(base, 0)
    lvl = level + base_shift
    if sec[2] == "build":  # accelerate through a build-up
        prog = (t - sec[0]) / max(0.1, sec[1] - sec[0])
        lvl -= prog * 1.2
    if any(0 < d - t < 3.0 for d in mm.drops):
        lvl -= 0.8  # tension right before a drop
    if sec[2] in ("break", "intro", "outro"):
        lvl += 0.6
    return PACES[int(np.clip(round(lvl), 0, 3))]


def snap(t: float, grid: list[float], lo: float, hi: float) -> float | None:
    cands = [g for g in grid if lo <= g <= hi]
    if not cands:
        return None
    return min(cands, key=lambda g: abs(g - t))


# --------------------------------------------------------------------------- shot choice
def _framing_rank(f: str) -> int:
    return {"extreme_wide": 0, "wide": 1, "medium": 2, "close": 3, "detail": 4}.get(f, 2)


def choose_shot(pool: list[Shot], used: dict, prev: Shot | None, t: float, mm: MusicMap, total: float,
                rules: dict, role: str, reserved: set[str]) -> Shot | None:
    best, best_v = None, -1e9
    energy = mm.energy_at(t)
    drone_mode = rules.get("mode") == "drone"
    for s in pool:
        uses = used.get(s.id, 0)
        if uses and not rules.get("allow_shot_reuse"):
            continue
        if s.id in reserved and role not in ("climax", "drop"):
            continue
        v = s.score * 2.0 - uses * 0.8
        dyn = min(1.0, s.motion.magnitude / 8.0 + s.motion.subject_motion * 0.5)
        v += 0.6 * (1 - abs(dyn - energy))  # energy match
        if drone_mode:
            v += 0.5 if s.shot_type == "drone" else -0.3
        if role == "open":
            v += 0.8 if s.framing in ("wide", "extreme_wide") else -0.4
            v += 0.5 if s.motion.drone_move in OPENING_MOVES else 0
        elif role == "end":
            v += 0.9 if (s.motion.drone_move in ENDING_MOVES or s.motion.kind in ("pull_out", "tilt_up")) else 0
            v += 0.4 if s.framing in ("wide", "extreme_wide") else -0.3
            v -= 0.5 * dyn
        elif role in ("climax", "drop"):
            v += 1.2 * s.score + 0.6 * dyn
        chrono = rules.get("_chrono", {}).get(s.id)
        if rules.get("story") and chrono is not None and role not in ("open", "end"):
            # storytelling: follow the recording order through the edit
            v += 0.9 * max(-1.0, 1 - abs(chrono - t / max(total, 1e-6)) * 3)
        if prev is not None:
            if s.source == prev.source and abs(s.start - prev.end) < 1.0:
                v -= 1.5  # continuous material looks like a jump cut
            elif s.source == prev.source:
                v -= 0.3
            fr_jump = abs(_framing_rank(s.framing) - _framing_rank(prev.framing))
            v += 0.25 if fr_jump in (1, 2) else (-0.2 if fr_jump == 0 and s.framing != "wide" else 0)
            if s.framing == "detail" and prev.framing == "detail":
                v -= 0.6
            d1, d2 = MOTION_DIR.get(prev.motion.kind, 0), MOTION_DIR.get(s.motion.kind, 0)
            if d1 and d2:
                v += 0.3 if d1 == d2 else -0.4  # motion continuity
            if prev.shot_type == s.shot_type == "drone" and prev.motion.drone_move == s.motion.drone_move:
                v += 0.1
            # semantic variety
            if prev.tags and s.tags and set(prev.tags) == set(s.tags):
                v -= 0.1
        if v > best_v:
            best, best_v = s, v
    return best


def natural_length(s: Shot, pace_rng: tuple[float, float], mode: str) -> float:
    lo, hi = pace_rng
    mid = (lo + hi) / 2
    if s.shot_type == "drone" or s.motion.kind not in ("static", "handheld"):
        move = s.motion.move_end - s.motion.move_start
        # let movements breathe: up to 1.6x range for drone moves
        cap = hi * (1.25 if (s.shot_type == "drone" or mode == "drone") else 1.1)
        want = max(mid, min(move * 0.85, cap))
    elif s.framing == "detail":
        want = lo + (hi - lo) * 0.3
    elif s.shot_type in ("landscape",):
        want = mid + (hi - mid) * 0.5
    else:
        want = mid
    return max(0.25, min(want, s.duration - 0.2))


def pick_window(s: Shot, length: float) -> tuple[float, float]:
    """Source in/out for ``length`` seconds of real time inside shot ``s``."""
    margin = min(0.15, max(0.0, (s.duration - length) / 2))
    lo, hi = s.start + margin, s.end - margin
    if hi - lo <= length:
        return lo, min(hi, lo + length)
    moving = s.motion.kind not in ("static", "handheld") and s.motion.move_end > s.motion.move_start
    if moving:
        ms, me = max(lo, s.motion.move_start), min(hi, s.motion.move_end)
        if me - ms <= length:  # whole move fits: centre it
            c = (ms + me) / 2
        else:  # move longer than slot: show the part with the most interest
            c = _best_centre(s, length, ms, me)
    else:
        c = _best_centre(s, length, lo, hi)
    a = min(max(lo, c - length / 2), hi - length)
    return round(a, 4), round(a + length, 4)


def _best_centre(s: Shot, length: float, lo: float, hi: float) -> float:
    if not s.interest_curve or not s.curve_times:
        return min(max(s.best_moment, lo + length / 2), hi - length / 2)
    ts, vs = np.array(s.curve_times), np.array(s.interest_curve)
    best_c, best_v = (lo + hi) / 2, -1.0
    for c in np.linspace(lo + length / 2, hi - length / 2, num=12):
        m = (ts >= c - length / 2) & (ts <= c + length / 2)
        v = float(vs[m].mean()) if m.any() else 0.0
        if v > best_v:
            best_c, best_v = c, v
    return float(best_c)


# --------------------------------------------------------------------------- long takes
def split_long_shots(shots: list[Shot], rules: dict, max_len: float = 20.0, chunk: float = 8.0) -> list[Shot]:
    """Cut long continuous takes (e.g. a 30-min recording without cuts) into sections of ~``chunk`` s.

    Without this a long take is one "shot": the planner could use it once (or repeat the same window).
    Every section gets its own interest, motion and score from the take's per-sample curves, so the
    planner picks the *interesting moments* of the take. Section borders are placed at interest minima.
    """
    out: list[Shot] = []
    chrono = rules.get("_chrono")
    for s in shots:
        if s.duration <= max_len or len(s.curve_times) < 4:
            out.append(s)
            continue
        ts = np.array(s.curve_times, float)
        ic = np.array(s.interest_curve or [0.5] * len(ts), float)
        mc = np.array(s.motion.curve if len(s.motion.curve) == len(ts) else [s.motion.magnitude] * len(ts), float)
        mean_i, std_i = float(ic.mean()), float(ic.std() + 1e-6)
        # borders: every ~chunk s, moved to the calmest sample within +-chunk/3
        borders = [s.start]
        t = s.start + chunk
        while t < s.end - chunk * 0.6:
            win = (ts >= t - chunk / 3) & (ts <= t + chunk / 3)
            b = float(ts[win][int(np.argmin(ic[win]))]) if win.any() else t
            if b - borders[-1] >= chunk * 0.5:
                borders.append(b)
            t = borders[-1] + chunk
        borders.append(s.end)
        for k in range(len(borders) - 1):
            a, b = borders[k], borders[k + 1]
            m = (ts >= a) & (ts < b)
            if b - a < 1.0 or not m.any():
                continue
            sub = copy.deepcopy(s)
            sub.id = f"{s.id}_t{int(a)}"
            sub.start, sub.end = round(a, 3), round(b, 3)
            sub.curve_times = [float(x) for x in ts[m]]
            sub.interest_curve = [float(x) for x in ic[m]]
            sub.motion.curve = [float(x) for x in mc[m]]
            sub.motion.magnitude = float(mc[m].mean())
            sub.motion.move_start, sub.motion.move_end = max(a, s.motion.move_start), min(b, s.motion.move_end)
            if sub.motion.move_end <= sub.motion.move_start:
                sub.motion.move_start, sub.motion.move_end = a, b
            sub.best_moment = float(ts[m][int(np.argmax(ic[m]))])
            rel = (float(ic[m].mean()) - mean_i) / std_i  # how interesting compared to the rest of the take
            sub.score = round(float(np.clip(s.score + 0.08 * np.clip(rel, -2, 2), 0, 1)), 4)
            sub.score_detail = dict(s.score_detail, section_interest=round(rel, 2))
            out.append(sub)
            if chrono is not None and s.id in chrono:
                chrono[sub.id] = chrono[s.id] + 1e-6 * (a - s.start)
    return out


# --------------------------------------------------------------------------- main
def plan_montage(shots: list[Shot], music: MusicAnalysis | None, rules: dict, name: str = "AutoEdit",
                 music_path: str | None = None, start_offset: float = 0.0, track: int = 1,
                 plan: EditPlan | None = None) -> EditPlan:
    target = float(rules.get("target_duration") or 60.0)
    plan = plan or EditPlan(name=name, profile=rules.get("id", ""), width=rules["width"], height=rules["height"],
                            fps=rules["fps"])
    n_before = len(shots)
    shots = split_long_shots(shots, rules)
    if len(shots) > n_before:
        plan.log.append(f"Lange Aufnahmen in {len(shots) - n_before} zusätzliche Abschnitte zerlegt – "
                        "die interessantesten Stellen werden gewählt.")
    pool_all = [s for s in shots if s.usable and not s.duplicate_of and s.duration >= 0.5]
    rejected = [s for s in shots if not s.usable or s.duplicate_of]
    for s in rejected:
        plan.log.append(f"Aussortiert: {s.id} ({s.reject_reason or 'Duplikat von ' + s.duplicate_of})")
    if not pool_all:
        plan.warnings.append("Keine brauchbaren Aufnahmen gefunden. Bitte Material prüfen.")
        return plan
    # quality gate, relaxed if there is not enough good material
    min_q = float(rules.get("min_quality", 0.35))
    pool = [s for s in pool_all if s.score >= min_q]
    if sum(s.duration for s in pool) < target * 1.3:
        pool = sorted(pool_all, key=lambda s: -s.score)
        plan.warnings.append("Wenig hochwertiges Material – auch schwächere Aufnahmen werden verwendet.")
    else:
        dropped = [s for s in pool_all if s.score < min_q]
        for s in dropped:
            plan.log.append(f"Nicht verwendet (Qualität {s.score:.2f} < {min_q:.2f}): {s.id}")

    if music is not None:
        mm = map_music(music, target, window_start=rules.get("_music_start"))
        plan.music = music_path or music.path
    else:
        mm = synthetic_map(target)
    total = mm.duration if music is not None else target
    if music is not None and abs(total - target) > 2 and target > 0:
        plan.log.append(f"Länge an Musik angepasst: {total:.1f}s (gewünscht {target:.0f}s)")
    beat_grid = mm.beats if rules.get("beat_sync", True) else []
    strong = sorted(set(mm.downbeats + mm.drops))

    # reserve hero shots for drop / climax
    hero_n = max(1, len(mm.drops) * 2) if mm.drops else 1
    reserved = {s.id for s in sorted(pool, key=lambda s: -(s.score + 0.3 * min(1, s.motion.magnitude / 8)))[:hero_n]}

    climax_t = _map_music_time(music.climax, mm.segments) if music is not None else None
    clips: list[PlanClip] = []
    used: dict[str, int] = {}
    t, prev = 0.0, None
    base = rules.get("base_pace", "normal")
    ranges = rules["cut_ranges"]
    guard = 0
    while t < total - 0.3 and guard < 2000:
        guard += 1
        remaining = total - t
        pace = pace_at(mm, t, base)
        lo, hi = ranges[pace]
        role = "mid"
        if t == 0:
            role = "open"
        elif remaining <= max(hi, 3.5) * 1.2:
            role = "end"
        elif any(abs(d - t) < 0.3 for d in mm.drops):
            role = "drop"
        elif climax_t is not None and abs(t - climax_t) < 4:
            role = "climax"
        s = choose_shot(pool, used, prev, t, mm, total, rules, role, reserved)
        if s is None:
            if not rules.get("allow_shot_reuse"):
                plan.log.append("Alle Aufnahmen verwendet – Wiederverwendung freigegeben.")
                rules = dict(rules, allow_shot_reuse=True)
                continue
            break
        want = natural_length(s, (lo, hi), rules.get("mode", "montage"))
        want = min(want, max(hi, total * 0.18))  # no single shot dominates the edit
        if role == "end" and s.duration - 0.1 >= remaining:
            want = remaining  # last shot runs to the end (music end / fade)
        # never stretch across a drop: cut exactly on it
        next_drop = next((d for d in mm.drops if t + 0.3 < d < t + want + 0.4), None)
        if next_drop is not None:
            cut = next_drop
        else:
            grid = strong if want >= 2.0 and rules.get("prefer_downbeats", True) else beat_grid
            cut = snap(t + want, grid, t + lo * 0.8, t + min(max(want * 1.25, hi), s.duration)) if grid else None
            if cut is None and beat_grid:
                cut = snap(t + want, beat_grid, t + max(0.25, lo * 0.7), t + max(want, lo) * 1.4)
            if cut is None:
                cut = t + want
        if role == "end" and want == remaining:
            cut = total
        cut = min(cut, total)
        if total - cut < lo * 0.8 and role != "end":  # avoid a tiny last shot
            cut = total
        length = cut - t
        avail = s.duration - 0.1
        speed = 1.0
        if length > avail:
            # slow motion only if the material was shot at a high frame rate (looks natural)
            fps_src = _src_fps(s, rules)
            max_slow = min(1.0, max(0.4, rules.get("fps", 25) / fps_src)) if fps_src >= 47 else 1.0
            if max_slow < 1.0 and avail / length >= max_slow:
                speed = round(avail / length, 3)
            else:
                new_cut = snap(t + avail, beat_grid, t + 0.25, t + avail) if beat_grid else None
                cut = new_cut or (t + avail)
                length = cut - t
        src_len = length * speed
        a, b = pick_window(s, src_len)
        piece = PlanClip(source=s.source, src_in=a, src_out=b, record=round(start_offset + t, 4), track=track,
                         speed=speed, shot_id=s.id, role="main", note=f"{role} · {pace} · {s.description}")
        pieces = [piece]
        if rules.get("speed_ramps") and role in ("mid", "drop", "climax") and speed == 1.0:
            ramped = speed_ramp(s, piece, length, mm, t, rules)
            if ramped:
                pieces = ramped
                plan.log.append(f"Speed-Ramp auf {s.id} vor {t + length:.1f}s")
        clips.extend(pieces)
        used[s.id] = used.get(s.id, 0) + 1
        plan.log.append(f"{t:6.2f}s  {s.id:<22} {length:4.2f}s  {role:<6} {pace:<9} {s.description}")
        prev = s
        t = cut
    apply_transitions(clips, rules, mm)
    if clips:
        clips[0].fade_in = 0.5 if rules.get("transitions") != "none" else 0.0
        clips[-1].fade_out = min(1.5, clips[-1].timeline_duration / 2)
    plan.clips.extend(clips)
    plan.duration = max(plan.duration, start_offset + total)
    # beat & structure markers
    for d in mm.downbeats:
        plan.markers.append(Marker(round(start_offset + d, 3), "Blue", "Takt", ""))
    for d in mm.drops:
        plan.markers.append(Marker(round(start_offset + d, 3), "Red", "Drop", "Musikalischer Höhepunkt"))
    for a, b, label, e in mm.sections:
        plan.markers.append(Marker(round(start_offset + a, 3), "Purple", f"Musik: {label}", f"Energie {e:.2f}"))
    if music is not None:
        for ms, ts, ln in mm.segments:
            plan.clips.append(PlanClip(source=plan.music or music.path, src_in=ms, src_out=ms + ln,
                                       record=round(start_offset + ts, 4), track_type="audio", track=3, role="music",
                                       fade_in=0.0 if ms > 0 else 0.3, fade_out=2.5 if ms + ln >= (music.end_time
                                                                                                   or music.duration) - 0.5
                                       else 0.04, note="Musik"))
    if rules.get("color_suggestions"):
        for s in {c.shot_id for c in clips}:
            sh = next(x for x in shots if x.id == s)
            sug = suggest_color(sh)
            if sug:
                plan.color_suggestions[s] = sug
    return plan


def _src_fps(s: Shot, rules: dict) -> float:
    return float(rules.get("_fps_map", {}).get(s.source, 25.0))


def speed_ramp(s: Shot, piece: PlanClip, length: float, mm: MusicMap, t: float, rules: dict) -> list[PlanClip] | None:
    """Ramp: normal -> fast -> normal (or slow-mo end if HFR), landing on a beat.

    Only for smooth moving shots (no shake) - speeding up shaky or static
    material looks artificial. Implemented as constant-speed sub-clips (the
    Resolve API cannot write retime curves; FCPXML import keeps them editable).
    """
    m = s.motion
    if m.kind in ("static", "handheld") or m.smoothness < 0.7 or length < 1.6:
        return None
    end_t = t + length
    is_lead_in = any(abs(d - end_t) < 0.3 for d in mm.drops) or (mm.section_at(t)[2] == "build")
    if not is_lead_in:
        return None
    fast = 2.5 if rules.get("base_pace") in ("dynamic", "very_fast") else 2.0
    fps_src = _src_fps(s, rules)
    slow = max(0.5, rules.get("fps", 25) / fps_src) if fps_src >= 47 else 1.0
    parts = [(0.40, 1.0), (0.35, fast), (0.25, slow)]
    src_need = sum(f * length * sp for f, sp in parts)
    if src_need > s.duration - 0.2:
        return None
    a, _ = pick_window(s, src_need)
    out, rec, src = [], piece.record, a
    for frac, sp in parts:
        tl = frac * length
        out.append(PlanClip(source=s.source, src_in=round(src, 4), src_out=round(src + tl * sp, 4),
                            record=round(rec, 4), track=piece.track, speed=sp, shot_id=s.id, role="main",
                            note=f"Speed-Ramp {int(sp * 100)}%"))
        src += tl * sp
        rec += tl
    return out


def apply_transitions(clips: list[PlanClip], rules: dict, mm: MusicMap) -> None:
    style = rules.get("transitions", "subtle")
    if style == "none":
        return
    prev_shot = None
    for i, c in enumerate(clips):
        if i == 0 or c.shot_id == prev_shot:
            prev_shot = c.shot_id
            continue
        prev_shot = c.shot_id
        t = c.record
        sec = mm.section_at(t)
        energy = mm.energy_at(t)
        at_section = any(abs(t - s[0]) < 0.3 for s in mm.sections[1:])
        calm = energy < 0.4 or sec[2] in ("intro", "break", "outro")
        if style == "subtle":
            if calm and c.timeline_duration >= 3.0 and clips[i - 1].timeline_duration >= 3.0:
                c.transition_in, c.transition_in_dur = "cross_dissolve", round(min(1.0, 60 / 100 * 1.2), 2)
            elif at_section and calm:
                c.transition_in, c.transition_in_dur = "cross_dissolve", 0.5
        elif style == "dynamic":
            if at_section and c.timeline_duration >= 1.0:
                c.transition_in, c.transition_in_dur = "cross_dissolve", 0.25
        if c.transition_in:  # a dissolve needs handles: shorten if source too short
            c.transition_in_dur = round(min(c.transition_in_dur, c.timeline_duration / 3,
                                            clips[i - 1].timeline_duration / 3), 3)
            if c.transition_in_dur < 0.12:
                c.transition_in, c.transition_in_dur = "", 0.0
