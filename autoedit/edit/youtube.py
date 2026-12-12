"""Long-form YouTube planner with storytelling structure.

Structure (only what the material supports - nothing is invented):
  1. Hook: strongest short statement (if there is speech) or best shots
  2. Intro montage on the beat (B-roll)
  3. Main part: A-roll (speech) edited text-based, B-roll overlays on V2
     matched to spoken keywords; or, without speech, a chronological
     montage that follows the recording order
  4. Highlights near the music climax / ending shot + fade
"""
from __future__ import annotations

import os
import re

from ..models import EditPlan, MusicAnalysis, PlanClip, Shot, Transcript, VideoAnalysis
from ..text.highlights import find_highlights, sentences, score_sentences
from .interview import plan_interview
from .montage import plan_montage, pick_window

# German / Swiss keyword -> shot tag (for B-roll matching)
KEYWORD_TAGS = {
    r"berg|alp|gipfel|bärg": "mountains", r"meer|see|küste|strand|wasser|fluss|aare|rhy|rhein": "water",
    r"stadt|altstadt|strasse|gasse|basel|züri|zürich|bern|luzern": "city", r"auto|fahr|wagen|car": "car",
    r"essen|restaurant|kafi|kaffee|zmittag|znacht": "food", r"wald|baum|natur": "forest",
    r"sonne|sonnenuntergang|abend": "sunset", r"nacht": "night", r"drohne|luft|flug|vogel": "drone",
    r"haus|gebäude|kirche|münster|brugg|brücke": "building", r"leute|menschen|fest|party|event": "crowd",
    r"produkt|gerät|kamera|handy": "product",
}


def chrono_map(analyses: list[VideoAnalysis]) -> dict[str, float]:
    """0..1 position of every shot in recording order (file mtime, then time in file)."""
    files = sorted(analyses, key=lambda a: (os.path.getmtime(a.media.path) if os.path.exists(a.media.path) else 0,
                                            a.media.path))
    order = [s for a in files for s in a.shots]
    n = max(1, len(order) - 1)
    return {s.id: i / n for i, s in enumerate(order)}


def plan_youtube(analyses: list[VideoAnalysis], transcripts: dict[str, Transcript], music: MusicAnalysis | None,
                 rules: dict, name: str = "YouTube") -> EditPlan:
    plan = EditPlan(name=name, profile=rules.get("id", ""), width=rules["width"], height=rules["height"],
                    fps=rules["fps"])
    aroll = [a for a in analyses if a.media.path in transcripts and len(transcripts[a.media.path].words) > 20]
    broll_shots = [s for a in analyses if a not in aroll for s in a.shots] + \
                  [s for a in aroll for s in a.shots if s.shot_type not in ("talking_head", "people")]
    rules = dict(rules, _chrono=chrono_map(analyses))
    if not aroll:
        plan.log.append("Kein Sprachmaterial erkannt – chronologische Musikmontage mit Storyaufbau.")
        rules["story"] = True
        return plan_montage(broll_shots, music, rules, name=name, plan=plan)

    t = 0.0
    # 1. hook
    if rules.get("hook", True):
        all_segs = [s for a in aroll for s in transcripts[a.media.path].segments]
        hl = find_highlights(all_segs, count=1, min_len=2.5, max_len=9.0, make_hook=False)
        if hl:
            h = hl[0]
            src = next(a.media.path for a in aroll if any(seg.start <= h.start <= seg.end + 0.01
                                                          for seg in transcripts[a.media.path].segments))
            plan.clips.append(PlanClip(source=src, src_in=max(0, h.start - 0.1), src_out=h.end + 0.2, record=0.0,
                                       role="main", note="Hook / Einstieg"))
            plan.clips.append(PlanClip(source=src, src_in=max(0, h.start - 0.1), src_out=h.end + 0.2, record=0.0,
                                       track_type="audio", track=2, role="speech", note="Hook"))
            t = h.end + 0.3 - max(0, h.start - 0.1)
            plan.log.append(f"Einstieg (Hook): „{h.text[:80]}“")
    # 2. intro montage (8 s, dynamic, best b-roll)
    if broll_shots:
        # the music bed runs from timeline 0 (src 0), so the intro is cut on the beats that actually play at t
        intro_rules = dict(rules, target_duration=8.0, base_pace="dynamic", transitions="subtle", story=False,
                           _music_start=t if music is not None else None)
        intro = plan_montage(broll_shots, music, intro_rules, name="intro")
        for c in intro.clips:
            if c.track_type == "video":
                c.record = round(c.record + t, 4)
                c.note = "Intro-Montage · " + c.note
                plan.clips.append(c)
        used_intro = {c.shot_id for c in intro.clips}
        broll_shots = [s for s in broll_shots if s.id not in used_intro] or broll_shots
        t += intro.duration if intro.clips else 0
    # 3. main part: A-roll per file in recording order
    target = float(rules.get("target_duration") or 0)
    for a in sorted(aroll, key=lambda x: rules["_chrono"].get(x.shots[0].id, 0) if x.shots else 0):
        tr = transcripts[a.media.path]
        user_removed = None
        if target > 0:
            user_removed = _shorten_to_target(tr, target - t, plan)
        sub, keeps = plan_interview(a, tr, rules, plan=plan, record_offset=t, user_removed=user_removed)
        t = plan.duration
    # B-roll overlays (V2) during long A-roll stretches
    _add_broll(plan, broll_shots, transcripts, rules)
    # 4. ending shot
    end_pool = [s for s in broll_shots if s.usable]
    if end_pool:
        end = max(end_pool, key=lambda s: s.score + (0.3 if s.motion.drone_move in ("backward", "ascend", "reveal")
                                                      else 0))
        ln = min(5.0, end.duration - 0.2)
        a, b = pick_window(end, ln)
        plan.clips.append(PlanClip(source=end.source, src_in=a, src_out=b, record=round(t, 4), role="main",
                                   fade_out=1.5, shot_id=end.id, note="Abschluss"))
        t += ln
    plan.duration = t
    if music is not None and rules.get("music", True):
        # one continuous bed; ducking is rendered later from the speech clips
        ln = min(t, music.end_time or music.duration)
        plan.clips.append(PlanClip(source=music.path, src_in=0.0, src_out=ln, record=0.0, track_type="audio",
                                   track=3, role="music", fade_in=0.5, fade_out=3.0, note="Musik (wird geduckt)"))
        if ln < t:
            plan.warnings.append(f"Musik ({ln:.0f}s) kürzer als Video ({t:.0f}s) – zweiten Track wählen "
                                 "oder Musik wird am Ende ausgeblendet.")
        plan.music = music.path
    return plan


def _shorten_to_target(tr: Transcript, budget: float, plan: EditPlan):
    """If the talk is much longer than the target, drop whole low-interest paragraphs.

    Returns word index ranges to remove (whole sentences only; order kept).
    """
    words = tr.words
    total = (words[-1].end - words[0].start) if words else 0
    if budget <= 0 or total <= budget * 1.25:
        return None
    sents = sentences(tr.segments)
    sc = score_sentences(sents)
    # paragraph = sentences separated by pauses < 1.5 s
    paras, cur = [], [0]
    for i in range(1, len(sents)):
        if sents[i][0] - sents[i - 1][1] > 1.5:
            paras.append(cur)
            cur = []
        cur.append(i)
    paras.append(cur)
    ranked = sorted(range(len(paras)), key=lambda p: -sum(sc[i][0] for i in paras[p]) / len(paras[p]))
    keep, acc = set(), 0.0
    for p in ranked:
        d = sents[paras[p][-1]][1] - sents[paras[p][0]][0]
        if acc + d <= budget or not keep:
            keep.add(p)
            acc += d
    idx_of = {id(w): k for k, w in enumerate(words)}
    removed = []
    for p, sl in enumerate(paras):
        if p in keep:
            continue
        ws = [w for i in sl for w in sents[i][3]]
        if ws:
            removed.append((idx_of[id(ws[0])], idx_of[id(ws[-1])]))
    plan.warnings.append(f"Sprachmaterial ({total / 60:.1f} min) länger als Ziel: {len(paras) - len(keep)} "
                         f"Absätze mit geringerer Relevanz weggelassen (ganze Sätze, Reihenfolge unverändert). "
                         f"Bitte im Transkript-Editor prüfen.")
    return removed


def _add_broll(plan: EditPlan, broll: list[Shot], transcripts: dict[str, Transcript], rules: dict) -> None:
    if not rules.get("broll", True) or not broll:
        return
    speech = sorted([c for c in plan.clips if c.role == "speech"], key=lambda c: c.record)
    used: set[str] = set()
    last_broll_end = 0.0
    words_by_src = {k: v.words for k, v in transcripts.items()}
    for c in speech:
        dur = c.timeline_duration
        t = c.record + 3.0  # show the speaker first
        while t + 3.0 < c.record + dur - 1.0:
            if t - last_broll_end < 8.0:
                t = last_broll_end + 8.0
                continue
            # spoken words around t -> wanted tags
            src_t = c.src_in + (t - c.record)
            near = " ".join(w.text.lower() for w in words_by_src.get(c.source, [])
                            if src_t - 2 <= w.start <= src_t + 6)
            want = {tag for pat, tag in KEYWORD_TAGS.items() if re.search(pat, near)}
            cands = [s for s in broll if s.id not in used and s.usable and s.duration >= 2.5]
            if not cands:
                return
            best = max(cands, key=lambda s: s.score + (0.6 if want & set(s.tags) else 0))
            ln = min(4.5, best.duration - 0.2, c.record + dur - t - 0.5)
            if ln < 2.0:
                break
            a, b = pick_window(best, ln)
            match = ", ".join(sorted(want & set(best.tags)))
            plan.clips.append(PlanClip(source=best.source, src_in=a, src_out=b, record=round(t, 4), track=2,
                                       role="broll", shot_id=best.id,
                                       note="B-Roll" + (f" passend zu: {match}" if match else "")))
            used.add(best.id)
            last_broll_end = t + ln
            t = last_broll_end + 8.0
