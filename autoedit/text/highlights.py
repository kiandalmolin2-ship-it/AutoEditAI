"""Highlight detection for short-form clips.

Candidate clips always start at a sentence start and end at a sentence end
(never mid-word). Each sentence gets an interest score from:
  * vocal excitement: loudness peaks and speech rate relative to the speaker
  * linguistic cues: questions, exclamations, laughter, emphatic words
    (German, Swiss German and English lists)
  * visual interest of the footage at that time (shot score / motion)
  * self-containedness: sentences that open/close a thought
A greedy non-overlapping selection then picks the best windows.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict

import numpy as np

from ..models import Segment, Shot

EMPHASIS = {
    # german / swiss german
    "wow", "krass", "mega", "huere", "hammer", "wahnsinn", "unglaublich", "verrückt", "genial", "geil", "nie",
    "immer", "wichtig", "geheimnis", "tipp", "fehler", "problem", "lösung", "warum", "plötzlich", "überraschung",
    "lustig", "ehrlich", "eigentlich", "stell", "vorstellen", "erstmals", "zum ersten mal", "schlimmste", "beste",
    "würkli", "würklich", "gopferdammi", "gopfertami", "lässig", "uhuere", "schaurig", "zmal", "plötzlech",
    # english
    "amazing", "crazy", "never", "secret", "mistake", "best", "worst", "why", "suddenly", "honestly", "insane",
}
LAUGH = re.compile(r"\b(ha(ha)+|hihi|hehe|\[lach\w*\]|\(lach\w*\)|lol)\b", re.I)


@dataclass
class Highlight:
    start: float
    end: float
    score: float
    text: str
    reasons: list = field(default_factory=list)
    hook: tuple | None = None  # (start, end, text) of teaser sentence

    def to_dict(self):
        return asdict(self)


def sentences(segments: list[Segment]) -> list[tuple[float, float, str, list]]:
    """Split segments into sentences using word punctuation; keeps word lists."""
    out = []
    for seg in segments:
        cur = []
        for w in seg.words:
            cur.append(w)
            if re.search(r"[.!?…]$", w.text):
                out.append((cur[0].start, cur[-1].end, " ".join(x.text for x in cur), cur))
                cur = []
        if cur:
            out.append((cur[0].start, cur[-1].end, " ".join(x.text for x in cur), cur))
    return out


def score_sentences(sents, loud_curve: tuple[np.ndarray, np.ndarray] | None = None,
                    shots: list[Shot] | None = None) -> list[tuple[float, list[str]]]:
    rates = [len(ws) / max(0.3, e - s) for s, e, _, ws in sents]
    med_rate = float(np.median(rates)) if rates else 2.5
    if loud_curve is not None:
        lt, lv = loud_curve
        med_loud = float(np.median(lv)) if len(lv) else 0.0
    res = []
    for (s, e, text, ws), rate in zip(sents, rates):
        reasons, sc = [], 0.0
        low = text.lower()
        if text.rstrip().endswith("?"):
            sc += 0.15
            reasons.append("Frage")
        if text.rstrip().endswith("!"):
            sc += 0.2
            reasons.append("Ausruf")
        if LAUGH.search(low):
            sc += 0.35
            reasons.append("Lachen")
        hits = [w for w in EMPHASIS if re.search(r"\b" + re.escape(w) + r"\b", low)]
        if hits:
            sc += min(0.35, 0.12 * len(hits))
            reasons.append("Schlüsselwörter: " + ", ".join(hits[:3]))
        if rate > med_rate * 1.25:
            sc += 0.1
            reasons.append("schnelles Sprechen")
        if loud_curve is not None and len(lt):
            m = (lt >= s) & (lt <= e)
            if m.any() and float(lv[m].max()) > med_loud + 6:
                sc += 0.2
                reasons.append("laute/betonte Stelle")
        if shots:
            vis = [sh.score for sh in shots if sh.start < e and sh.end > s and sh.usable]
            if vis:
                sc += 0.15 * max(vis)
        if len(ws) < 3:
            sc -= 0.1
        res.append((round(sc, 3), reasons))
    return res


def _eff_len(sent) -> float:
    """Sentence length after pause removal (inner gaps capped like the reel cutter does)."""
    s, e, _t, words = sent
    if not words:
        return e - s
    tot = words[-1].end - words[0].start
    for a, b in zip(words, words[1:]):
        gap = b.start - a.end
        if gap > 0.45:
            tot -= gap - 0.15
    return max(0.0, tot)


def find_highlights(segments: list[Segment], count: int = 3, min_len: float = 15.0, max_len: float = 60.0,
                    loud_curve=None, shots: list[Shot] | None = None, make_hook: bool = True) -> list[Highlight]:
    sents = sentences(segments)
    if not sents:
        return []
    scores = score_sentences(sents, loud_curve, shots)
    cands: list[Highlight] = []
    n = len(sents)
    for i in range(n):
        tot, reasons = 0.0, []
        dur = 0.0  # effective length after pause removal: speech + gaps capped at 0.45 s
        for j in range(i, n):
            s, e = sents[i][0], sents[j][1]
            gap = sents[j][0] - sents[j - 1][1] if j > i else 0.0
            if gap > 4.0:  # long silence = topic break
                break
            dur += _eff_len(sents[j]) + min(max(gap, 0.0), 0.45)
            tot += scores[j][0]
            reasons += scores[j][1]
            if dur > max_len:
                break
            if dur >= min_len:
                # mean interest, small bonus for clips that end on a strong sentence
                val = tot / (j - i + 1) + 0.15 * scores[j][0] + 0.05 * min(1.0, dur / max_len)
                text = " ".join(x[2] for x in sents[i:j + 1])
                cands.append(Highlight(round(s, 3), round(e, 3), round(val, 4), text,
                                       sorted(set(reasons))[:6]))
    cands.sort(key=lambda h: -h.score)
    chosen: list[Highlight] = []
    for c in cands:
        if all(c.end <= h.start - 1 or c.start >= h.end + 1 for h in chosen):
            chosen.append(c)
        if len(chosen) >= count:
            break
    if make_hook:
        for h in chosen:
            inner = [(sc, k) for k, ((s, e, t, _), (sc, _r)) in enumerate(zip(sents, scores))
                     if s >= h.start and e <= h.end and e - s <= 4.5 and s > h.start + 3]
            if inner:
                sc, k = max(inner)
                if sc >= 0.3:
                    h.hook = (sents[k][0], sents[k][1], sents[k][2])
    return sorted(chosen, key=lambda h: h.start)
