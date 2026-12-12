"""Free-text instructions -> structured editing parameters.

Offline rule-based parser for German (incl. Swiss spellings) and English.
If an LLM provider is configured (optional, e.g. Claude via the user's own
API key) it is asked for the same JSON schema and its answer is merged; the
rule-based result is always the fallback so the feature works offline.
"""
from __future__ import annotations

import json
import logging
import os
import re

log = logging.getLogger(__name__)

NUM_WORDS = {
    "ein": 1, "eins": 1, "eine": 1, "einen": 1, "one": 1, "zwei": 2, "zwo": 2, "two": 2, "drei": 3, "three": 3,
    "vier": 4, "four": 4, "fünf": 5, "fuenf": 5, "five": 5, "sechs": 6, "six": 6, "sieben": 7, "seven": 7,
    "acht": 8, "eight": 8, "neun": 9, "nine": 9, "zehn": 10, "ten": 10, "zwölf": 12, "zwoelf": 12, "fünfzehn": 15,
    "zwanzig": 20, "twenty": 20, "dreissig": 30, "dreißig": 30, "thirty": 30, "vierzig": 40, "fünfzig": 50,
    "sechzig": 60, "sixty": 60, "neunzig": 90, "halbe": 0.5, "anderthalb": 1.5, "eineinhalb": 1.5,
}
_NUM = r"(\d+(?:[.,]\d+)?|" + "|".join(sorted(map(re.escape, NUM_WORDS), key=len, reverse=True)) + r")"

STYLE_MOODS = {
    r"cine|kino|filmisch": ["cinematic"], r"emotion|gefühl|berühr": ["emotional"], r"episch|epic": ["epic"],
    r"ruhig|calm|entspannt|chill": ["calm"], r"dynamisch|dynamic|schnell|fast|energ": ["energetic"],
    r"atmosph": ["atmospheric"], r"modern": ["modern"], r"positiv|fröhlich|happy|upbeat": ["upbeat", "positive"],
    r"elektro|electronic|edm": ["electronic"], r"dokument": ["documentary"], r"reise|travel": ["travel"],
    r"kraftvoll|powerful|action": ["powerful", "energetic"],
}

DIALECTS = {r"basel|baseldeutsch|baslerdytsch": "basel", r"bern|bärndütsch|berndeutsch": "bern",
            r"zür|zuer|zürideutsch|zuerich": "zuerich", r"luzern": "luzern", r"st\.? ?gall|sanggall": "stgallen",
            r"schweizerdeutsch|schwiizerdütsch|mundart|dialekt|swiss german": "ch"}


def _num(tok: str) -> float:
    tok = tok.lower()
    if tok in NUM_WORDS:
        return float(NUM_WORDS[tok])
    return float(tok.replace(",", "."))


def parse(text: str) -> dict:
    t = (text or "").lower()
    res: dict = {"moods": [], "flags": []}
    if not t.strip():
        return res
    # duration
    m = re.search(r"(\d+):(\d{2})\s*(?:min)?", t)
    compound = re.search(r"\b" + _NUM + r"[- ]?(minütig|minuetig|sekündig|minute-?long|second-?long)", t)
    unit_re = r"(sekunden|sek\.?|sec|seconds|s\b|minuten|min\.?|minutes|minute)"
    if m:
        res["target_duration"] = int(m.group(1)) * 60 + int(m.group(2))
    elif compound:
        v = _num(compound.group(1))
        res["target_duration"] = v * 60 if compound.group(2).startswith("min") else v
    else:
        rng = re.search(r"\b" + _NUM + r"\s*(?:-|bis|to)\s*" + _NUM + r"\s*" + unit_re, t)
        one = re.search(r"\b" + _NUM + r"\s*" + unit_re, t)
        if rng:
            v, unit = (_num(rng.group(1)) + _num(rng.group(2))) / 2, rng.group(3)
        elif one:
            v, unit = _num(one.group(1)), one.group(2)
        else:
            v, unit = None, ""
        if v is not None:
            res["target_duration"] = v * 60 if unit.startswith("min") else v
    # count of clips / reels
    m = re.search(_NUM + r"\s*(?:instagram[- ]?|kurze?n?\s*)?(reels?|shorts?|clips?|tiktoks?|videos?)", t)
    if m and m.group(2) != "videos" and m.group(2) != "video":
        res["clip_count"] = int(_num(m.group(1)))
    # mode
    if re.search(r"drohn|drone|luftaufnahm|aerial", t):
        res["mode"] = "drone"
    if re.search(r"interview|gespräch|podcast", t):
        res["mode"] = "interview"
    if re.search(r"youtube|vlog", t):
        res["mode"] = "youtube"
    if re.search(r"reel|short|tiktok|9:16|hochformat|vertikal|vertical", t):
        res["mode"] = "reels"
        res["aspect"] = "9:16"
        if res.get("clip_count") and re.search(r"interview|podcast", t):
            res["flags"].append("from_interview")
    # moods
    for pat, moods in STYLE_MOODS.items():
        if re.search(pat, t):
            res["moods"] += [m for m in moods if m not in res["moods"]]
    if re.search(r"dynamisch|dynamic|schnelle schnitte|fast cuts|schnell", t):
        res["base_pace"] = "dynamic"
    if re.search(r"ruhig|langsam|slow|calm|cineastisch|cinematic", t) and "base_pace" not in res:
        res["base_pace"] = "calm"
    # subtitles
    if re.search(r"untertitel|subtitle|caption|text einblend", t):
        res["subtitles"] = True
        if re.search(r"dynamisch|animiert|social|wort für wort|word", t):
            res["subtitle_mode"] = "social"
    if re.search(r"keine untertitel|ohne untertitel|no subtitles", t):
        res["subtitles"] = False
    for pat, d in DIALECTS.items():
        if re.search(pat, t):
            res["dialect"] = d
            break
    if re.search(r"pausen\s*(entfern|raus|kürz|weg)|remove pauses|lange pausen", t):
        res["remove_pauses"] = True
    if re.search(r"(äh|ähm|füllwört|filler)", t) and re.search(r"entfern|raus|weg|remove", t):
        res["remove_fillers"] = True
    if re.search(r"inhalt nicht|nicht verändern|sinn erhalten|don't change|do not change|wortgetreu", t):
        res["flags"].append("preserve_content")
        res["remove_fillers"] = res.get("remove_fillers", False)
    if re.search(r"b-?roll|zwischenschnitt|cutaway", t):
        res["broll"] = True
    if re.search(r"einstieg|hook|intro|aufhänger", t):
        res["hook"] = True
    if re.search(r"musik|music|beat|takt", t):
        res["music"] = not re.search(r"ohne musik|keine musik|no music", t)
        if re.search(r"beat|takt|rhythm|zur musik", t):
            res["beat_sync"] = True
    if re.search(r"speed.?ramp|zeitlupe|slow.?mo|zeitraffer", t):
        res["speed_ramps"] = True
    if re.search(r"aufbau|steiger|build", t):
        res["flags"].append("build_up")
    if re.search(r"beste[n]? (aufnahmen|szenen|shots)|best (shots|scenes)", t):
        res["flags"].append("best_only")
    if re.search(r"4k|uhd|2160", t):
        res["width"], res["height"] = 3840, 2160
    return res


def apply(rules: dict, parsed: dict) -> dict:
    out = dict(rules)
    for k in ("target_duration", "clip_count", "base_pace", "subtitles", "subtitle_mode", "remove_pauses",
              "remove_fillers", "broll", "hook", "music", "beat_sync", "speed_ramps", "dialect", "width", "height"):
        if k in parsed:
            out[k] = parsed[k]
    if parsed.get("aspect") == "9:16" and out.get("aspect") != "9:16":
        out.update(aspect="9:16", width=1080, height=1920, reframe=True)
    if parsed.get("moods"):
        out["music_mood"] = parsed["moods"] + [m for m in out.get("music_mood", []) if m not in parsed["moods"]]
    out["instruction_flags"] = parsed.get("flags", [])
    return out


def parse_with_llm(text: str, settings) -> dict:
    """Optional: ask a configured LLM for the same schema. Falls back silently to rules."""
    base = parse(text)
    llm = (settings.get("llm") or {}) if settings else {}
    if llm.get("provider") != "anthropic":
        return base
    key = os.environ.get(llm.get("api_key_env", "ANTHROPIC_API_KEY"), "")
    if not key:
        return base
    try:
        import anthropic  # type: ignore
        client = anthropic.Anthropic(api_key=key)
        schema = ("Return ONLY JSON with optional keys: target_duration (seconds, number), clip_count (int), "
                  "mode (drone|interview|youtube|reels|montage), base_pace (very_fast|dynamic|normal|calm), "
                  "subtitles (bool), subtitle_mode (classic|social), dialect (ch|basel|bern|zuerich|luzern|stgallen), "
                  "remove_pauses (bool), remove_fillers (bool), broll (bool), hook (bool), music (bool), "
                  "beat_sync (bool), speed_ramps (bool), moods (list of english mood words), flags (list).")
        msg = client.messages.create(model=llm.get("model") or "claude-sonnet-5-5", max_tokens=400,
                                     messages=[{"role": "user", "content": f"{schema}\n\nInstruction:\n{text}"}])
        raw = msg.content[0].text
        data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        base.update({k: v for k, v in data.items() if v is not None})
    except Exception as e:  # network / key / parsing problems -> rule-based result
        log.warning("LLM-Auswertung nicht möglich, regelbasierte Auswertung verwendet: %s", e)
    return base
