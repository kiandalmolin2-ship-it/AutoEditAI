"""Acceptance scenarios A-E of the specification, end-to-end through the pipeline.

Real: media generation, decoding, vision analysis, VAD, diarisation, music
analysis, planning, audio rendering, captions, FCPXML, Resolve API calls
(against the stand-in). Simulated: the Whisper model output (no model
download in CI) - transcripts are synthesised from the known speech timing.
"""
import os

import numpy as np
import pytest
import soundfile as sf

import autoedit.pipeline as pipeline_mod
from autoedit.config import Settings
from autoedit.models import Segment, Transcript
from autoedit.audio.speech import make_word
from autoedit.pipeline import JobRequest, Pipeline
from tests import media_gen as g
from tests.fake_resolve import FakeResolve

SWISS_SENTENCES = [
    "Jo, mir gönd hüt zäme uf Basel und lueged, was mir dört chönd mache.",
    "Das isch würkli e schöni Stadt, gäll?",
    "Ich ich ha gmeint, mir hend no chli Zyt.",
    "Wow, das isch jo unglaublich gsi!",
    "Am Rhy isch es im Summer am schönste.",
    "Denn simmer no in d Altstadt gange.",
    "Äh, das Münster isch huere eidrücklich.",
    "Mir chömed sicher wieder emol uf Basel.",
]


@pytest.fixture(scope="module")
def drone_set(tmp_path_factory):
    d = tmp_path_factory.mktemp("drone")
    files = []
    for i in range(20):
        p = d / f"DJI_{i:04d}.mp4"
        if i % 4 == 0:
            g.zoom_clip(p, seconds=5, size="320x180")
        else:
            g.pan_clip(p, seconds=5, size="320x180", speed=40 + 7 * i, direction=1 if i % 2 else -1, blur=(i == 7))
        files.append(str(p))
    music = g.click_music(d / "ES_Epic Rise - Test Artist.wav", bpm=96, seconds=75, drop_at=36)
    return files, str(music)


@pytest.fixture(scope="module")
def interview(tmp_path_factory):
    """15-sentence two-speaker 'Basel interview' with known timing (video + audio)."""
    d = tmp_path_factory.mktemp("iv")
    sr, t, pattern, segs = 16000, 0.6, [], []
    y = np.random.default_rng(1).normal(0, 0.003, int(60 * sr)).astype(np.float32)
    for k in range(15):
        text = SWISS_SENTENCES[k % len(SWISS_SENTENCES)]
        n = len(text.split())
        dur = n * 0.32
        spk = k % 2
        tmp = g.speech_like(d / "x.wav", [(0, dur)], seconds=dur + 0.01, pitch=105 if spk == 0 else 225)
        seg, _ = sf.read(str(tmp))
        y[int(t * sr): int(t * sr) + len(seg)] += seg.astype(np.float32)
        words, wt = [], t
        for tok in text.split():
            words.append(make_word(tok, wt, wt + 0.28, 0.9 if tok != "huere" else 0.4))
            wt += 0.32
        segs.append(Segment(start=t, end=t + dur, text=text, words=words))
        pattern.append((t, t + dur))
        t += dur + (2.4 if k in (3, 9) else 0.45)  # two long thinking pauses
    y = y[: int((t + 1) * sr)]
    sf.write(str(d / "iv.wav"), y, sr)
    g.static_clip(d / "iv_v.mp4", seconds=t + 1, size="320x180", src="mandelbrot")
    out = g.mux(d / "interview.mp4", d / "iv_v.mp4", d / "iv.wav")
    tr = Transcript(source=str(out), language="de", segments=segs, model="simulated", dialect="basel")
    return str(out), tr, t


@pytest.fixture
def fake_stt(monkeypatch, interview):
    path, tr, _ = interview

    def fake(p, settings, cache=None, dialect="ch", progress=None, vocabulary=None):
        assert dialect in ("basel", "ch")
        return Transcript.from_dict({**tr.to_dict(), "source": p})
    monkeypatch.setattr(pipeline_mod, "transcribe_cached", fake)
    return tr


def run(req, resolve=None):
    return Pipeline(Settings(), resolve=resolve).run(req)


def test_A_drone_video(drone_set):
    files, music = drone_set
    resolve = FakeResolve()
    r = run(JobRequest(files=files, profile="cinematic_drone", target_duration=60, music=music,
                       description="Erstelle ein cineastisches Drohnenvideo von ungefähr 60 Sekunden mit emotionalem "
                                   "Aufbau."), resolve)
    plan = r.plans[0]
    v1 = [c for c in plan["clips"] if c["track_type"] == "video" and c["track"] == 1]
    assert 55 <= plan["duration"] <= 66
    assert len({c["shot_id"] for c in v1}) >= 8
    assert not any("DJI_0007" in c["source"] for c in v1)  # the blurred take was rejected
    assert r.music_analysis and abs(r.music_analysis["bpm"] - 96) < 2
    tl = resolve.pm.project.timelines[0]
    assert r.timelines and tl.items["video"][1] and tl.items["audio"][3]
    assert os.path.exists(r.files[plan["name"]]["fcpxml"]) and os.path.exists(r.files[plan["name"]]["music_bed"])
    assert any(m["name"] == "Drop" for m in plan["markers"])


def test_A2_music_proposal_without_local_music(drone_set):
    files, _ = drone_set
    r = run(JobRequest(files=files[:6], profile="cinematic_drone", target_duration=20, music="auto",
                       build_timeline=False))
    assert r.needs_music_confirmation and "cinematic" in r.music_brief["query"]
    assert r.music_brief["web_url"].startswith("https://www.epidemicsound.com/")
    assert r.plans and r.plans[0]["clips"]


def test_A3_music_library_ranking(drone_set, tmp_path):
    files, music = drone_set
    s = Settings()
    s.update({"epidemic_folder": os.path.dirname(music)})
    try:
        r = Pipeline(s).run(JobRequest(files=files[:6], profile="cinematic_drone", target_duration=30,
                                       music="auto", build_timeline=False))
        assert r.music_candidates and r.music_candidates[0]["source"] == "epidemic"
        assert r.music_analysis is not None
    finally:
        s.update({"epidemic_folder": ""})


def test_B_swiss_interview(interview, fake_stt):
    path, tr, total = interview
    resolve = FakeResolve()
    s = Settings()
    s.update({"diarization": "local"})
    r = Pipeline(s, resolve=resolve).run(JobRequest(files=[path], profile="interview_ch", music="none",
                                                     dialect="basel", n_speakers=2))
    plan = r.plans[0]
    out_tr = r.transcripts[path]
    # speakers alternate S1/S2 as recorded
    assert [sg["speaker"] for sg in out_tr["segments"]][:6] == ["S1", "S2"] * 3
    # verbatim dialect subtitles, nothing translated / normalised
    sub_text = " ".join(c["text"].replace("\n", " ") for c in plan["subtitles"])
    assert "Jo, mir gönd hüt zäme uf Basel und lueged, was mir dört chönd mache." in sub_text
    assert "huere" in sub_text and "würkli" in sub_text
    # long pauses shortened, content kept: every content word is still present
    all_words = [w["text"] for sg in out_tr["segments"] for w in sg["words"]]
    assert len(sub_text.split()) == len(all_words) - all_words.count("Ich")  # only stutters ("Ich ich") removed
    assert plan["duration"] < total - 3.5
    assert any(m["name"] == "Unsicheres Wort" for m in plan["markers"])
    assert os.path.exists(r.files[plan["name"]]["srt"]) and os.path.exists(r.files[plan["name"]]["speech"])
    tl = resolve.pm.project.timelines[0]
    assert tl.tracks["subtitle"] == 1 and tl.items["audio"][2]


def test_C_youtube(drone_set):
    files, music = drone_set
    resolve = FakeResolve()
    r = run(JobRequest(files=files[:12], profile="youtube", music=music, target_duration=45,
                       description="Erstelle ein professionelles YouTube-Video mit ungefähr 45 Sekunden Länge. "
                                   "Verwende die besten Szenen, passende Hintergrundmusik, B-Roll und einen "
                                   "dynamischen Einstieg."), resolve)
    plan = r.plans[0]
    assert 35 <= plan["duration"] <= 60
    assert any("Kein Sprachmaterial" in l for l in plan["log"])  # honest: no speech -> no invented A-roll
    assert resolve.pm.project.timelines


def test_C2_youtube_with_interview_and_broll(drone_set, interview, monkeypatch):
    files, music = drone_set
    path, tr, _ = interview

    def fake(p, settings, cache=None, dialect="ch", progress=None, vocabulary=None):
        if p == path:
            return Transcript.from_dict({**tr.to_dict(), "source": p})
        return Transcript(source=p, language="de", segments=[], model="simulated")
    monkeypatch.setattr(pipeline_mod, "transcribe_cached", fake)
    resolve = FakeResolve()
    r = run(JobRequest(files=[path] + files[:10], profile="youtube", music=music), resolve)
    plan = r.plans[0]
    notes = [c["note"] for c in plan["clips"]]
    assert any("Hook" in n for n in notes) and any(n.startswith("Intro-Montage") for n in notes)
    assert any(c["track_type"] == "audio" and c["track"] == 2 for c in plan["clips"])  # speech on A2
    # intro cuts sit on beats of the music that really plays there (bed starts at timeline 0, src 0)
    bed = next(c for c in plan["clips"] if c["role"] == "music")
    assert bed["record"] == 0 and bed["src_in"] == 0
    beats = r.music_analysis["beats"]
    intro = sorted(c["record"] for c in plan["clips"] if c["note"].startswith("Intro-Montage"))
    for t in intro[1:]:
        assert min(abs(t - b) for b in beats) < 0.05, t
    assert plan["subtitles"] and resolve.pm.project.timelines


def test_D_reels_from_talk(interview, fake_stt):
    path, _, _ = interview
    resolve = FakeResolve()
    r = run(JobRequest(files=[path], profile="reel_interview", music="none", clip_count=2,
                       overrides={"clip_length": [8, 25]}), resolve)
    assert len(r.plans) == 2
    for p in r.plans:
        assert (p["width"], p["height"]) == (1080, 1920)
        assert p["subtitles"] and all(len(c["words"]) <= 3 for c in p["subtitles"])
        assert 8 <= p["duration"] <= 30
        assert os.path.exists(r.files[p["name"]]["captions_overlay"])
    assert len(resolve.pm.project.timelines) == 2


def test_D2_reels_montage_vertical(drone_set):
    files, music = drone_set
    r = run(JobRequest(files=files[:10], profile="reel_fast", music=music, clip_count=2, build_timeline=False))
    assert len(r.plans) == 2
    a = {c["shot_id"] for c in r.plans[0]["clips"] if c["track_type"] == "video"}
    b = {c["shot_id"] for c in r.plans[1]["clips"] if c["track_type"] == "video"}
    assert len(a & b) <= len(a) // 2  # second reel mostly uses other material


def test_E_one_click_default(drone_set):
    files, music = drone_set
    resolve = FakeResolve()
    r = run(JobRequest(files=files[:8] + [music], profile="auto_cut"), resolve)  # audio file auto-used as music
    assert r.music_analysis and r.timelines and r.timelines[0]["items"] > 0


def test_F_photos_mixed_with_video(drone_set, tmp_path):
    """Reisevideo aus Fotos (u. a. Hochformat-JPEG vom Handy) und Videoclips."""
    from PIL import Image
    files, music = drone_set
    photos = []
    for k in range(6):
        arr = np.zeros((300, 400, 3), np.uint8)
        arr[:, :, k % 3] = 60 + 30 * k
        arr[100:200, 50 + 40 * k: 150 + 40 * k] = 255  # some structure -> sharp
        im = Image.fromarray(arr)
        ex = im.getexif()
        ex[0x0112] = 6 if k % 2 else 1
        p = tmp_path / f"IMG_08{k:02d}.jpeg"
        im.save(p, exif=ex)
        photos.append(str(p))
    resolve = FakeResolve()
    r = run(JobRequest(files=photos + files[:6], profile="auto_cut", music=music, target_duration=30), resolve)
    plan = r.plans[0]
    used = [c for c in plan["clips"] if c["track_type"] == "video" and c["source"] in photos]
    assert used, "Fotos werden verwendet"
    assert all(c["src_out"] <= 5.0 + 1e-6 and c["speed"] == 1.0 for c in used)
    assert resolve.pm.project.timelines
