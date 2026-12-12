"""Transcript editing, subtitles, instructions and highlights."""
from autoedit.models import Segment, Word
from autoedit.text import subtitles as subs
from autoedit.text.highlights import find_highlights, sentences
from autoedit.text.instructions import apply, parse
from autoedit.text.transcript_edit import find_issues, keep_ranges, map_time, remap_words
from autoedit.audio.speech import make_word


def words_from(text, start=0.0, wdur=0.3, gap=0.05, gaps=None, probs=None):
    out, t = [], start
    for i, tok in enumerate(text.split()):
        t += (gaps or {}).get(i, 0.0)
        out.append(make_word(tok, t, t + wdur, (probs or {}).get(i, 0.95)))
        t += wdur + gap
    return out


SWISS = "Jo, mir gönd hüt zäme uf Basel und lueged, was mir dört chönd mache."


def test_long_pause_shortened_content_kept():
    w = words_from("Ich ha das gmacht. Und denn simmer heicho.", gaps={4: 2.5})
    rules = {"remove_pauses": True, "max_pause": 0.7, "keep_pause": 0.25}
    iss = find_issues(w, rules)
    assert [i.kind for i in iss if i.auto_remove] == ["pause"]
    keeps = keep_ranges(w, iss, 10.0)
    # every word fully inside a kept range
    for x in w:
        assert any(a <= x.start and x.end <= b for a, b in keeps), x.text
    removed = 10.0 - sum(b - a for a, b in keeps)
    edited = remap_words(w, keeps)
    assert len(edited) == len(w)
    assert abs((edited[4].start - edited[3].end) - 0.25) < 0.06  # pause now ~0.25 s
    assert removed > 2.0


def test_stutter_removed_second_occurrence_kept():
    w = words_from("ich ich ha gmeint mir mir gönd")
    iss = [i for i in find_issues(w, {"remove_pauses": True}) if i.auto_remove]
    assert {i.kind for i in iss} == {"stutter"}
    keeps = keep_ranges(w, find_issues(w, {"remove_pauses": True}), 5.0)
    kept = [x.text for x in remap_words(w, keeps)]
    assert kept == ["ich", "ha", "gmeint", "mir", "gönd"]


def test_phrase_repetition():
    w = words_from("mir gönd uf mir gönd uf Basel")
    iss = [i for i in find_issues(w, {}) if i.kind == "repetition"]
    assert iss and iss[0].word_indices == [0, 1, 2]


def test_fillers_only_removed_when_enabled():
    w = words_from("Das isch äh würkli guet", gaps={2: 0.2, 3: 0.2})
    off = find_issues(w, {"remove_fillers": False})
    on = find_issues(w, {"remove_fillers": True})
    assert any(i.kind == "filler" and not i.auto_remove for i in off)
    assert any(i.kind == "filler" and i.auto_remove for i in on)
    kept = [x.text for x in remap_words(w, keep_ranges(w, on, 5))]
    assert kept == ["Das", "isch", "würkli", "guet"]


def test_duplicates_and_uncertain_are_suggestions_only():
    w = words_from(SWISS, probs={4: 0.3})
    segs = [(0, 3, "Mir gönd hüt zäme uf Basel und lueged was mir mache"),
            (10, 13, "Mir gönd hüt zäme uf Basel und lueged was mir mache")]
    iss = find_issues(w, {}, segs)
    assert any(i.kind == "duplicate" and not i.auto_remove for i in iss)
    assert any(i.kind == "uncertain" and not i.auto_remove and i.text == "zäme" for i in iss)


def test_user_removal_and_restore():
    w = words_from("eins zwei drei vier fünf")
    keeps = keep_ranges(w, [], 3.0, user_removed=[(1, 2)])
    assert [x.text for x in remap_words(w, keeps)] == ["eins", "vier", "fünf"]
    iss = find_issues(words_from("ich ich gang"), {})
    keeps = keep_ranges(words_from("ich ich gang"), iss, 2.0, user_restored=[0])
    assert len(remap_words(words_from("ich ich gang"), keeps)) == 3


def test_map_time():
    keeps = [(0.0, 1.0), (3.0, 4.0)]
    assert map_time(0.5, keeps) == 0.5 and map_time(3.5, keeps) == 1.5 and map_time(2.0, keeps) is None


def test_subtitles_verbatim_swiss():
    w = words_from(SWISS)
    cues = subs.build_cues(w)
    assert " ".join(c.text.replace("\n", " ") for c in cues) == SWISS
    for c in cues:
        assert all(len(line) <= 42 for line in c.text.split("\n"))
        assert len(c.text.split("\n")) <= 2


def test_subtitle_timing_no_overlap_and_sync():
    w = words_from(" ".join([SWISS] * 4), gaps={12: 1.5, 30: 1.0})
    cues = subs.build_cues(w)
    for a, b in zip(cues, cues[1:]):
        assert a.end <= b.start
    for c in cues:
        assert c.start == c.words[0].start  # starts exactly with the first spoken word
        assert c.end >= c.words[-1].end


def test_subtitle_speaker_change_breaks_cue():
    w = words_from("Grüezi mitenand. Hoi zäme.")
    for x in w[:2]:
        x.speaker = "S1"
    for x in w[2:]:
        x.speaker = "S2"
    cues = subs.build_cues(w)
    assert [c.speaker for c in cues] == ["S1", "S2"]


def test_social_mode_short_cues():
    cues = subs.build_cues(words_from(SWISS), mode="social")
    assert all(len(c.words) <= 3 for c in cues)


def test_srt_roundtrip():
    cues = subs.build_cues(words_from(SWISS))
    back = subs.parse_srt(subs.to_srt(cues))
    assert [c.text for c in back] == [c.text for c in cues]
    assert all(abs(a.start - b.start) < 0.002 for a, b in zip(cues, back))
    assert subs.to_vtt(cues).startswith("WEBVTT")


def test_instruction_examples_from_spec():
    a = parse("Erstelle ein cineastisches Drohnenvideo von ungefähr 60 Sekunden. Verwende die besten Aufnahmen, "
              "schneide passend zur Musik und verwende einen emotionalen Aufbau.")
    assert a["target_duration"] == 60 and a["mode"] == "drone" and "cinematic" in a["moods"]
    assert "emotional" in a["moods"] and a["beat_sync"] and "best_only" in a["flags"] and "build_up" in a["flags"]
    b = parse("Erstelle aus diesem Interview ein fünfminütiges Video. Entferne lange Pausen, aber verändere den "
              "gesprochenen Inhalt nicht. Erstelle Schweizerdeutsche Untertitel.")
    assert b["mode"] == "interview" and b["remove_pauses"] and b["subtitles"] and b["dialect"] == "ch"
    assert "preserve_content" in b["flags"] and not b.get("remove_fillers")
    assert b["target_duration"] == 300
    c = parse("Erstelle aus diesem Video drei Instagram-Reels. Verwende dynamische Schnitte, passende Musik und gut "
              "lesbare Untertitel.")
    assert c["mode"] == "reels" and c["clip_count"] == 3 and c["base_pace"] == "dynamic" and c["subtitles"]
    d = parse("Erstelle ein professionelles YouTube-Video mit ungefähr fünf Minuten Länge. Verwende die besten "
              "Szenen, passende Hintergrundmusik, B-Roll und einen dynamischen Einstieg.")
    assert d["mode"] == "youtube" and d["target_duration"] == 300 and d["broll"] and d["hook"]
    rules = apply({"music_mood": ["calm"], "aspect": "16:9", "width": 1920, "height": 1080}, c)
    assert rules["width"] == 1080 and rules["height"] == 1920 and rules["clip_count"] == 3


def test_instruction_variants():
    assert parse("ca. 1:30 min")["target_duration"] == 90
    assert parse("zwischen 30 bis 60 Sekunden")["target_duration"] == 45
    assert parse("baseldeutsch transkribieren")["dialect"] == "basel"
    assert parse("")["moods"] == []


def _segs():
    texts = ["Hüt gömmer uf Basel.", "Das isch e schöni Stadt.", "Wow, das isch würkli unglaublich!",
             "Mir hend dört gässe.", "Warum isch das so tüür?", "Haha, das isch lustig gsi!",
             "Denn simmer heigange.", "Es isch spat worde."]
    segs, t = [], 0.0
    for tx in texts:
        w = words_from(tx, start=t)
        segs.append(Segment(start=w[0].start, end=w[-1].end, text=tx, words=w))
        t = w[-1].end + 0.6
    return segs


def test_highlights_sentence_boundaries():
    segs = _segs()
    sents = sentences(segs)
    starts = {round(s[0], 3) for s in sents}
    ends = {round(s[1], 3) for s in sents}
    hl = find_highlights(segs, count=2, min_len=3, max_len=8)
    assert 1 <= len(hl) <= 2
    for h in hl:
        assert round(h.start, 3) in starts and round(h.end, 3) in ends
        assert 3 <= h.end - h.start <= 8
    assert any("unglaublich" in h.text or "Haha" in h.text for h in hl)


def test_caption_overlay_alpha_duration_and_pop(tmp_path):
    import numpy as np
    from autoedit.media.probe import probe
    from autoedit.models import SubtitleCue
    from autoedit.text.caption_render import draw_state, render_overlay
    words = [Word(text=t, start=0.5 + i * 0.4, end=0.85 + i * 0.4) for i, t in enumerate(["Jo", "mir", "gönd"])]
    cues = [SubtitleCue(start=0.5, end=1.75, text="Jo mir gönd", words=words)]
    out = render_overlay(cues, 3.0, 540, 960, 25, {"mode": "social", "animation": "pop"}, str(tmp_path / "c.mov"))
    info = probe(out)
    assert abs(info.duration - 3.0) < 0.1 and (info.width, info.height) == (540, 960)
    pop = np.array(draw_state((540, 960), ["Jo", "mir", "gönd"], 1, {"animation": "pop"}))
    flat = np.array(draw_state((540, 960), ["Jo", "mir", "gönd"], 1, {"animation": "highlight"}))
    assert (pop != flat).any()
    assert np.array(draw_state((540, 960), [], None, {}))[..., 3].max() == 0  # empty state is transparent


def test_highlight_length_counts_removed_pauses():
    # 6 sentences of 1.5 s speech separated by 2 s pauses: raw span 19 s, after pause removal ~11.25 s
    segs = []
    for k in range(6):
        t0 = k * 3.5
        ws = [Word(text=w, start=t0 + i * 0.5, end=t0 + i * 0.5 + 0.45) for i, w in enumerate(["Das", "isch", "guet."])]
        segs.append(Segment(start=t0, end=t0 + 1.45, text="Das isch guet.", words=ws))
    hl = find_highlights(segs, count=1, min_len=10, max_len=30, make_hook=False)
    assert hl and hl[0].end - hl[0].start > 14  # needs more raw time because the pauses get cut
