"""Subtitle generation: readable cues with exact (dialect) wording.

Words are only *grouped*; their text is joined unchanged. Cue boundaries
prefer sentence ends, then commas, then pauses and speaker changes. Line
length and reading speed follow common broadcast rules (max 42 chars/line,
2 lines, 1-7 s, <= 20 chars/s where timing allows).
"""
from __future__ import annotations

import re

from ..models import SubtitleCue, Word

_END = re.compile(r"[.!?…]$")
_SOFT = re.compile(r"[,;:–-]$")


def build_cues(words: list[Word], max_chars: int = 42, max_lines: int = 2, min_dur: float = 1.0,
               max_dur: float = 7.0, pause_break: float = 0.6, mode: str = "classic") -> list[SubtitleCue]:
    if not words:
        return []
    if mode in ("social", "dynamic"):
        return _social_cues(words, max_words=3 if mode == "social" else 5, max_chars=18 if mode == "social" else 30)
    limit = max_chars * max_lines
    cues: list[SubtitleCue] = []
    cur: list[Word] = []

    def flush():
        if cur:
            cues.append(SubtitleCue(start=cur[0].start, end=cur[-1].end, text=_layout(cur, max_chars, max_lines),
                                    words=list(cur), speaker=cur[0].speaker))
            cur.clear()

    for i, w in enumerate(words):
        if cur:
            text_len = len(" ".join(x.text for x in cur + [w]))
            gap = w.start - cur[-1].end
            dur = w.end - cur[0].start
            speaker_change = bool(w.speaker and cur[-1].speaker and w.speaker != cur[-1].speaker)
            if text_len > limit or gap > pause_break or dur > max_dur or speaker_change:
                flush()
            elif _END.search(cur[-1].text) and (cur[-1].end - cur[0].start) >= min_dur * 0.8:
                flush()
            elif _SOFT.search(cur[-1].text) and text_len > limit * 0.6:
                flush()
        cur.append(w)
    flush()
    # timing polish: minimum duration, no overlap, small gap
    for i, c in enumerate(cues):
        nxt = cues[i + 1].start if i + 1 < len(cues) else c.end + 10
        if c.end - c.start < min_dur:
            c.end = min(c.start + min_dur, nxt - 0.04)
        # reading speed: extend into following silence when possible
        need = len(c.text) / 20.0
        if c.end - c.start < need:
            c.end = min(c.start + need, nxt - 0.04, c.start + max_dur)
        c.end = max(c.end, c.words[-1].end if c.words else c.end)
        c.start, c.end = round(c.start, 3), round(c.end, 3)
    return cues


def _layout(ws: list[Word], max_chars: int, max_lines: int) -> str:
    text = " ".join(w.text for w in ws)
    if len(text) <= max_chars or max_lines < 2:
        return text
    # balanced split at the word boundary closest to the middle, preferring punctuation
    tokens = [w.text for w in ws]
    best, best_cost = 1, 1e9
    for k in range(1, len(tokens)):
        a, b = " ".join(tokens[:k]), " ".join(tokens[k:])
        if len(a) > max_chars or len(b) > max_chars:
            cost = 1000 + abs(len(a) - len(b))
        else:
            cost = abs(len(a) - len(b)) - (8 if _SOFT.search(tokens[k - 1]) or _END.search(tokens[k - 1]) else 0)
        if cost < best_cost:
            best, best_cost = k, cost
    return " ".join(tokens[:best]) + "\n" + " ".join(tokens[best:])


def _social_cues(words: list[Word], max_words: int, max_chars: int) -> list[SubtitleCue]:
    cues, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or len(" ".join(x.text for x in cur + [w])) > max_chars
                    or w.start - cur[-1].end > 0.4 or _END.search(cur[-1].text)):
            cues.append(SubtitleCue(cur[0].start, cur[-1].end, " ".join(x.text for x in cur), list(cur),
                                    cur[0].speaker))
            cur = []
        cur.append(w)
    if cur:
        cues.append(SubtitleCue(cur[0].start, cur[-1].end, " ".join(x.text for x in cur), list(cur), cur[0].speaker))
    for i, c in enumerate(cues):  # close tiny gaps so captions don't flicker
        if i + 1 < len(cues) and cues[i + 1].start - c.end < 0.25:
            c.end = cues[i + 1].start
    return cues


def _ts(t: float, sep: str = ",") -> str:
    t = max(0.0, t)
    h, rem = divmod(int(round(t * 1000)), 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def to_srt(cues: list[SubtitleCue], speaker_labels: bool = False) -> str:
    out = []
    for i, c in enumerate(cues, 1):
        txt = f"[{c.speaker}] {c.text}" if speaker_labels and c.speaker else c.text
        out.append(f"{i}\n{_ts(c.start)} --> {_ts(c.end)}\n{txt}\n")
    return "\n".join(out)


def to_vtt(cues: list[SubtitleCue]) -> str:
    return "WEBVTT\n\n" + "\n".join(f"{_ts(c.start, '.')} --> {_ts(c.end, '.')}\n{c.text}\n" for c in cues)


def parse_srt(text: str) -> list[SubtitleCue]:
    cues = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.strip().splitlines()
        if len(lines) < 2:
            continue
        m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", lines[1] if "-->" in lines[1]
                     else lines[0])
        if not m:
            continue
        g = list(map(int, m.groups()))
        s = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        e = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        body = lines[2:] if "-->" in lines[1] else lines[1:]
        cues.append(SubtitleCue(s, e, "\n".join(body)))
    return cues


def offset_cues(cues: list[SubtitleCue], offset: float) -> list[SubtitleCue]:
    out = []
    for c in cues:
        ws = [Word(w.text, w.start + offset, w.end + offset, w.probability, w.speaker, w.uncertain, list(w.flags))
              for w in c.words]
        out.append(SubtitleCue(round(c.start + offset, 3), round(c.end + offset, 3), c.text, ws, c.speaker))
    return out
