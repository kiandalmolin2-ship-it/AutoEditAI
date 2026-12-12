"""Schnittplanung: beat sync, pacing, drone rules, speed ramps, reframing, interview sync."""
import random
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import soundfile as sf

from autoedit.audio.music import analyze_music
from autoedit.config import ProfileStore
from autoedit.edit.interview import audio_offset
from autoedit.edit.montage import map_music, plan_montage
from autoedit.edit.reels import reframe
from autoedit.models import FaceTrack, MediaInfo, MotionInfo, PlanClip, QualityInfo, Shot, EditPlan
from autoedit.resolve.fcpxml import write_fcpxml, strip_private
from tests import media_gen as g

MOVES = {"forward": "push_in", "backward": "pull_out", "orbit": "orbit_left", "ascend": "tilt_up",
         "reveal": "pull_out", "lateral": "pan_left", "top_down": "pan_right", "flyover": "push_in"}


def drone_shots(n=20, seed=1, bad=0):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        mv = list(MOVES)[i % len(MOVES)]
        d = rnd.uniform(10, 25)
        q = QualityInfo(sharpness=0.85, exposure=0.8, colorfulness=0.5, brightness=0.45, contrast=0.5, saturation=0.4)
        s = Shot(id=f"d{i}", source=f"/media/drone_{i}.mp4", start=0.0, end=d,
                 motion=MotionInfo(kind=MOVES[mv], drone_move=mv, magnitude=rnd.uniform(1, 6),
                                   smoothness=rnd.uniform(0.8, 1.0), move_start=1.0, move_end=d - 1.0),
                 quality=q, framing="wide", shot_type="drone", score=rnd.uniform(0.55, 0.9), description=mv,
                 best_moment=d / 2)
        out.append(s)
    for i in range(bad):
        s = out[i]
        s.score, s.usable, s.reject_reason = 0.2, False, "stark verwackelt"
    return out


@pytest.fixture(scope="module")
def music(media):
    return analyze_music(str(media["music120"]))


def test_cuts_land_on_beats(music):
    rules = ProfileStore().get("cinematic_drone")
    rules["target_duration"] = 30
    plan = plan_montage(drone_shots(), music, rules)
    mm = map_music(music, 30)
    v = plan.clips_on("video", 1)
    cut_points = sorted({round(c.record, 3) for c in v})[1:]
    for t in cut_points:
        assert min(abs(t - b) for b in mm.beats + mm.drops) < 1 / 25 + 1e-3, t
    assert abs(plan.duration - mm.duration) < 0.05


def test_pacing_follows_music_energy(music):
    rules = ProfileStore().get("auto_cut")
    rules["target_duration"] = 40
    plan = plan_montage(drone_shots(30), music, rules)
    mm = map_music(music, 40)
    drop = mm.drops[0]
    shots = {}
    for c in plan.clips_on("video", 1):
        shots.setdefault(c.shot_id, []).append(c)
    lens = [(min(c.record for c in cs), sum(c.timeline_duration for c in cs)) for cs in shots.values()]
    before = [l for t, l in lens if 2 < t < drop - 3]
    after = [l for t, l in lens if drop <= t < mm.duration - 6]
    assert np.mean(before) > np.mean(after) * 1.3  # calm intro -> longer shots; drop -> faster cutting
    assert any(abs(c.record - drop) < 0.05 for c in plan.clips_on("video", 1))  # a cut exactly on the drop


def test_bad_shots_excluded_and_no_repeats(music):
    shots = drone_shots(20, bad=4)
    rules = ProfileStore().get("cinematic_drone")
    rules["target_duration"] = 30
    plan = plan_montage(shots, music, rules)
    used = [c.shot_id for c in plan.clips_on("video", 1)]
    assert not {"d0", "d1", "d2", "d3"} & set(used)
    ids = [u for i, u in enumerate(used) if i == 0 or used[i - 1] != u]
    assert len(ids) == len(set(ids))  # no shot used twice
    assert any("Aussortiert" in l for l in plan.log)


def test_drone_moves_not_cut_short(music):
    rules = ProfileStore().get("cinematic_drone")
    rules["target_duration"] = 30
    rules["speed_ramps"] = False
    shots = drone_shots(12)
    for s in shots:  # short, well-defined movements of 3 s
        s.motion.move_start, s.motion.move_end = 2.0, 5.0
    plan = plan_montage(shots, music, rules)
    by_id = {s.id: s for s in shots}
    for c in plan.clips_on("video", 1)[:-1]:
        s = by_id[c.shot_id]
        covered = min(c.src_out, s.motion.move_end) - max(c.src_in, s.motion.move_start)
        assert covered >= 0.7 * min(c.src_out - c.src_in, 3.0) - 1e-6


def test_speed_ramps_only_on_smooth_moves_and_hfr(music):
    rules = ProfileStore().get("cinematic_drone")
    rules["target_duration"] = 30
    shots = drone_shots(16)
    for s in shots[:8]:
        s.motion.smoothness = 0.3  # shaky -> must not be ramped
    rules["_fps_map"] = {s.source: (60.0 if i % 2 else 25.0) for i, s in enumerate(shots)}
    plan = plan_montage(shots, music, rules)
    by_id = {s.id: s for s in shots}
    for c in plan.clips:
        if c.speed != 1.0 and c.track_type == "video":
            s = by_id[c.shot_id]
            assert s.motion.smoothness >= 0.7
            if c.speed < 1.0:  # slow motion only from high-frame-rate sources
                assert rules["_fps_map"][s.source] >= 47


def test_music_mapping_ends_with_song_ending(music):
    mm = map_music(music, 20)
    seg_end = mm.segments[-1][0] + mm.segments[-1][2]
    assert abs(seg_end - (music.end_time or music.duration)) < 0.1
    assert abs(mm.duration - 20) < 2.5


def test_reframe_follows_face():
    shot = Shot(id="t", source="/v/talk.mp4", start=0, end=10,
                face_track=[FaceTrack(time=t / 5, x=(0.3 if t < 25 else 0.7), y=0.4, w=0.1, h=0.2)
                            for t in range(50)])
    clip = PlanClip(source="/v/talk.mp4", src_in=0, src_out=10, record=0)
    out = reframe([clip], [shot], {"/v/talk.mp4": 16 / 9}, 9 / 16)
    assert len(out) == 2
    assert out[0].pan < -0.2 and out[1].pan > 0.2  # window follows the person
    assert abs(sum(c.timeline_duration for c in out) - 10) < 1e-6
    win = (9 / 16) / (16 / 9)
    for c in out:
        assert abs(c.pan) <= (1 - win) + 1e-6  # never outside the source frame


def test_audio_offset_sync(tmp_path):
    p = g.speech_like(tmp_path / "a.wav", [(1, 3), (4, 4.6), (6, 9), (11, 12.5)], seconds=14)
    y, sr = sf.read(str(p))
    shift = 1.37
    sf.write(str(tmp_path / "b.wav"), y[int(shift * sr):], sr)
    off, conf = audio_offset(str(tmp_path / "a.wav"), str(tmp_path / "b.wav"))
    assert abs(off - shift) < 0.03 and conf > 0.3


def test_fcpxml_structure(tmp_path):
    plan = EditPlan(name="T", profile="x", fps=25, duration=11, clips=[
        PlanClip(source="/m/a.mp4", src_in=1, src_out=5, record=0),
        PlanClip(source="/m/b.mp4", src_in=0, src_out=4, record=4, transition_in="cross_dissolve",
                 transition_in_dur=0.5),
        PlanClip(source="/m/b.mp4", src_in=4, src_out=8, record=9, speed=2.0),
        PlanClip(source="/m/a.mp4", src_in=2, src_out=4, record=5, track=2, role="broll"),
        PlanClip(source="/m/music.wav", src_in=0, src_out=10, record=0, track_type="audio", track=3,
                 role="music")])
    media = {p: MediaInfo(path=p, duration=60, has_video=not p.endswith("wav"), has_audio=True, width=1920,
                          height=1080, fps=25) for p in ("/m/a.mp4", "/m/b.mp4", "/m/music.wav")}
    out = write_fcpxml(plan, media, str(tmp_path / "t.fcpxml"))
    strip_private(out)
    root = ET.parse(out).getroot()
    spine = root.find(".//spine")
    assert [e.tag for e in spine] == ["asset-clip", "transition", "asset-clip", "gap", "asset-clip"], [e.tag for e in spine]
    assert spine.findall("asset-clip")[2].find("timeMap") is not None
    lanes = sorted(e.get("lane") for e in root.iter("asset-clip") if e.get("lane"))
    assert lanes == ["-3", "1"]
    assert not any(k.startswith("_") for e in root.iter() for k in e.attrib)


def test_music_window_follows_fixed_bed(music):
    # YouTube intro: the bed already plays from timeline 0, the intro starts at 6.3 s -> beats must be the song's
    ma = music
    mm = map_music(ma, 8.0, window_start=6.3)
    assert mm.segments == [(6.3, 0.0, 8.0)]
    expect = [round(b - 6.3, 4) for b in ma.beats if 6.3 <= b < 6.3 + 8.0 - 0.05]
    assert mm.beats == expect
    rules = ProfileStore().get("youtube")
    rules.update(target_duration=8.0, base_pace="dynamic", _music_start=6.3)
    plan = plan_montage(drone_shots(), ma, rules)
    cuts = [c.record for c in plan.clips if c.track_type == "video"][1:]
    assert cuts and all(min(abs(c - b) for b in mm.beats) < 0.05 for c in cuts)


def test_long_take_highlights(music):
    """A 30-min take without cuts: the edit uses many different moments, prefers the exciting ones."""
    ts = np.arange(0, 1800, 0.2)
    peaks = [312.0, 905.0, 1504.0]  # known exciting moments
    ic = 0.3 + sum(0.6 * np.exp(-((ts - p) / 6.0) ** 2) for p in peaks)
    mc = 1.0 + sum(6.0 * np.exp(-((ts - p) / 6.0) ** 2) for p in peaks)
    q = QualityInfo(sharpness=0.8, exposure=0.8, colorfulness=0.5, brightness=0.45, contrast=0.5, saturation=0.4)
    take = Shot(id="lauf_s0", source="/media/lauf.mp4", start=0.0, end=1800.0, quality=q, framing="medium",
                motion=MotionInfo(kind="handheld", magnitude=2.0, smoothness=0.8, move_start=0, move_end=1800,
                                  curve=list(mc)),
                curve_times=list(ts), interest_curve=list(ic), score=0.7, best_moment=905.0)
    rules = ProfileStore().get("auto_cut")
    rules["target_duration"] = 30
    plan = plan_montage([take], music, rules)
    v = plan.clips_on("video", 1)
    ins = sorted(round(c.src_in, 1) for c in v)
    assert len(v) >= 6 and len(set(ins)) == len(ins)  # many cuts, never the same window twice
    assert len({c.shot_id for c in v}) == len(v)  # every cut from another section of the take
    for p in peaks:  # every exciting moment is in the edit
        assert any(c.src_in - 1 <= p <= c.src_out + 1 for c in v), p
    assert any("Abschnitte zerlegt" in line for line in plan.log)
