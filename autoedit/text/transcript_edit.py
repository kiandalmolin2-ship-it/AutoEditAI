"""Text-based editing: detect pauses, fillers, stutters, repetitions and
compute the ranges of the source to keep.

Safety rules (spec section 8):
* Content words are never removed automatically. Automatic removal is limited
  to (a) shortening silences, (b) immediate stutter repeats where the repeated
  words stay in, and optionally (c) isolated filler sounds ("äh", "ähm").
* Duplicate statements and false starts are only *suggested* (flagged), the
  user decides in the transcript editor.
* Cuts are placed in the gap between words (never inside a word) with padding.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict

from ..audio.speech import normalize_token
from ..models import Transcript, Word


@dataclass
class EditIssue:
    kind: str  # pause, filler, stutter, repetition, false_start, duplicate, uncertain, noise
    start: float
    end: float
    word_indices: list[int] = field(default_factory=list)
    auto_remove: bool = False
    text: str = ""
    reason: str = ""

    def to_dict(self):
        return asdict(self)


def find_issues(words: list[Word], rules: dict, segments_text: list[tuple[float, float, str]] | None = None
                ) -> list[EditIssue]:
    issues: list[EditIssue] = []
    max_pause = float(rules.get("max_pause", 0.7))
    keep_pause = float(rules.get("keep_pause", 0.25))
    remove_pauses = bool(rules.get("remove_pauses", True))
    remove_fillers = bool(rules.get("remove_fillers", False))
    norm = [normalize_token(w.text) for w in words]

    for i in range(1, len(words)):
        gap = words[i].start - words[i - 1].end
        if gap > max_pause:
            # keep `keep_pause` total: cut the middle of the silence
            a = words[i - 1].end + keep_pause / 2
            b = words[i].start - keep_pause / 2
            issues.append(EditIssue("pause", round(a, 3), round(b, 3), [], remove_pauses,
                                    reason=f"Pause {gap:.1f}s → {keep_pause:.2f}s"))
    for i, w in enumerate(words):
        if "filler" in w.flags:
            prev_gap = w.start - words[i - 1].end if i else 1.0
            next_gap = words[i + 1].start - w.end if i + 1 < len(words) else 1.0
            isolated = prev_gap > 0.05 or next_gap > 0.05
            issues.append(EditIssue("filler", w.start, w.end, [i], remove_fillers and isolated, w.text,
                                    "Füllwort" + ("" if isolated else " (eng verbunden, nur Vorschlag)")))
        if w.uncertain:
            issues.append(EditIssue("uncertain", w.start, w.end, [i], False, w.text,
                                    f"Unsicher erkannt ({w.probability:.0%}) – bitte prüfen"))
        if w.text.endswith("-") or w.text.endswith("—"):
            issues.append(EditIssue("false_start", w.start, w.end, [i], False, w.text, "Abgebrochenes Wort"))
    # stutters & immediate n-gram repetitions ("ich ich", "mir gönd mir gönd")
    i = 0
    while i < len(words):
        found = False
        for n in (5, 4, 3, 2, 1):
            if i + 2 * n > len(words):
                continue
            a, b = norm[i:i + n], norm[i + n:i + 2 * n]
            if a == b and all(a) and not all(t in ("", "ja", "jo", "nei", "nein") for t in a):
                gap_ok = words[i + n].start - words[i + n - 1].end < 1.2
                if gap_ok:
                    txt = " ".join(w.text for w in words[i:i + n])
                    issues.append(EditIssue("stutter" if n == 1 else "repetition", words[i].start,
                                            words[i + n].start, list(range(i, i + n)), True, txt,
                                            "Direkte Wiederholung – zweite Fassung bleibt erhalten"))
                    i += n
                    found = True
                    break
        if not found:
            i += 1
    # duplicate statements (suggestion only)
    if segments_text:
        seen: list[tuple[set, tuple]] = []
        for s, e, t in segments_text:
            toks = {normalize_token(x) for x in t.split() if len(normalize_token(x)) > 2}
            if len(toks) < 4:
                continue
            for prev_toks, (ps, pe, pt) in seen:
                j = len(toks & prev_toks) / len(toks | prev_toks)
                if j > 0.75:
                    issues.append(EditIssue("duplicate", s, e, [], False, t,
                                            f"Ähnliche Aussage wie bei {ps:.0f}s – nur Vorschlag"))
                    break
            seen.append((toks, (s, e, t)))
    return sorted(issues, key=lambda x: x.start)


def keep_ranges(words: list[Word], issues: list[EditIssue], media_duration: float,
                user_removed: list[tuple[int, int]] | None = None, user_restored: list[int] | None = None,
                pad: float = 0.08, head: float = 0.3, tail: float = 0.5, min_keep: float = 0.12
                ) -> list[tuple[float, float]]:
    """Compute source ranges to keep (seconds)."""
    if not words:
        return [(0.0, media_duration)]
    restored = set(user_restored or [])
    removed_words: set[int] = set()
    cut_spans: list[tuple[float, float]] = []
    for iss in issues:
        if not iss.auto_remove:
            continue
        if iss.kind == "pause":
            cut_spans.append((iss.start, iss.end))
        else:
            idx = [k for k in iss.word_indices if k not in restored]
            removed_words.update(idx)
    for a, b in user_removed or []:
        removed_words.update(range(a, b + 1))
    # spans from removed words: cut from midpoint of the gap before to midpoint of the gap after
    for k in sorted(removed_words):
        w = words[k]
        prev_end = words[k - 1].end if k > 0 else max(0.0, w.start - head)
        next_start = words[k + 1].start if k + 1 < len(words) else min(media_duration, w.end + tail)
        a = max(prev_end + min(pad, (w.start - prev_end) / 2), (prev_end + w.start) / 2 if k > 0 else prev_end)
        b = min(next_start - min(pad, (next_start - w.end) / 2), (w.end + next_start) / 2)
        a = min(a, w.start)
        b = max(b, w.end)
        cut_spans.append((a, b))
    start = max(0.0, words[0].start - head)
    end = min(media_duration, words[-1].end + tail)
    if 0 in removed_words:
        start = cut_spans and min(s for s, _ in cut_spans) or start
    spans = sorted(cut_spans)
    merged: list[list[float]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + 0.01:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    keeps, cur = [], start
    for a, b in merged:
        if b <= start or a >= end:
            continue
        if a - cur >= min_keep:
            keeps.append((round(cur, 3), round(a, 3)))
        cur = max(cur, b)
    if end - cur >= min_keep:
        keeps.append((round(cur, 3), round(end, 3)))
    return keeps


def map_time(t: float, keeps: list[tuple[float, float]]) -> float | None:
    """Source time -> edited time (None if t was removed)."""
    acc = 0.0
    for a, b in keeps:
        if a <= t <= b:
            return acc + (t - a)
        acc += b - a
    return None


def remap_words(words: list[Word], keeps: list[tuple[float, float]]) -> list[Word]:
    out = []
    for w in words:
        s, e = map_time(w.start, keeps), map_time(w.end, keeps)
        if s is None or e is None:
            continue
        out.append(Word(text=w.text, start=round(s, 3), end=round(e, 3), probability=w.probability,
                        speaker=w.speaker, uncertain=w.uncertain, flags=list(w.flags)))
    return out


def transcript_words(tr: Transcript) -> list[Word]:
    return tr.words
