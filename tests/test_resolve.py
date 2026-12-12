"""Timeline builder / render / undo against the API stand-in (tests/fake_resolve.py).

These tests verify that AutoEdit AI calls the documented Resolve API with the
right arguments (frames, tracks, names, backup, fallbacks). Whether Resolve
itself accepts them must be confirmed with the manual acceptance test in
Resolve Studio (docs/TESTBERICHT.md, section "Resolve").
"""
import pytest

from autoedit.errors import MediaMissing
from autoedit.models import EditPlan, Marker, PlanClip, SubtitleCue
from autoedit.resolve.builder import Journal, TimelineBuilder
from autoedit.resolve.render import queue_render, render_status
from tests.fake_resolve import FakeResolve


@pytest.fixture
def files(tmp_path):
    out = {}
    for n in ("a.mp4", "b.mp4", "music.wav", "a_4k.mp4"):
        p = tmp_path / n
        p.write_bytes(b"x")
        out[n] = str(p)
    return out


def plan_for(files, **kw):
    clips = [PlanClip(source=files["a.mp4"], src_in=1.0, src_out=3.0, record=0.0, role="main"),
             PlanClip(source=files["b.mp4"], src_in=0.5, src_out=2.5, record=2.0, role="main", with_audio=True),
             PlanClip(source=files["a.mp4"], src_in=5.0, src_out=6.0, record=1.0, track=2, role="broll"),
             PlanClip(source=files["music.wav"], src_in=0.0, src_out=4.0, record=0.0, track_type="audio", track=3,
                      role="music")]
    return EditPlan(name="Test Edit", profile="x", fps=25, duration=4.0, clips=clips,
                    markers=[Marker(2.0, "Red", "Drop")], **kw)


def builder(tmp_path):
    r = FakeResolve()
    return r, TimelineBuilder(r, {"append_end_inclusive": True}, Journal(tmp_path / "j.json"))


def test_builds_tracks_frames_and_names(tmp_path, files):
    r, tb = builder(tmp_path)
    info = tb.build(plan_for(files))
    proj = r.pm.project
    tl = proj.timelines[0]
    assert info["timeline"] == "Test Edit" and info["mode"] == "api"
    assert tl.track_names[("video", 1)] == "V1 Hauptvideo" and tl.track_names[("audio", 3)] == "A3 Musik"
    assert tl.track_names[("video", 2)] == "V2 B-Roll"
    first = proj.pool.appended[0]
    assert first["startFrame"] == 25 and first["endFrame"] == 74  # 1.0 s..3.0 s @25fps, inclusive end
    assert first["recordFrame"] == 90000 and first["mediaType"] == 1 and first["trackIndex"] == 1
    linked_audio = [i for i in proj.pool.appended if i["mediaType"] == 2 and i["trackIndex"] == 1]
    assert linked_audio and linked_audio[0]["recordFrame"] == 90000 + 50
    assert 50 in tl.markers and tl.markers[50][1] == "Drop"
    assert r.page == "edit" and r.pm.exports  # backup exported before editing
    assert info["backup"].endswith(".drp")


def test_existing_media_reused_and_unique_names(tmp_path, files):
    r, tb = builder(tmp_path)
    tb.build(plan_for(files))
    n_imported = len(r.pm.project.pool.imported)
    tb2 = TimelineBuilder(r, {}, Journal(tmp_path / "j.json"))
    info = tb2.build(plan_for(files), backup=False)
    assert info["timeline"] == "Test Edit v2"
    assert len(r.pm.project.pool.imported) == n_imported  # nothing imported twice


def test_vertical_reframe_pan_is_clamped(tmp_path, files):
    r, tb = builder(tmp_path)
    plan = EditPlan(name="Reel", profile="x", width=1080, height=1920, fps=30, duration=2, clips=[
        PlanClip(source=files["a.mp4"], src_in=0, src_out=1, record=0, pan=-0.43),
        PlanClip(source=files["b.mp4"], src_in=0, src_out=1, record=1, pan=5.0)])
    tb.build(plan, backup=False)
    tl = r.pm.project.timelines[0]
    assert tl.settings["timelineResolutionWidth"] == "1080" and tl.settings["timelineResolutionHeight"] == "1920"
    assert tl.settings["timelineInputResMismatchBehavior"] == "scaleToFill"
    items = tl.items["video"][1]
    scaled_w = 1920 * 1920 / 1080
    assert abs(items[0].props["Pan"] - 0.215 * scaled_w) < 1
    assert abs(items[1].props["Pan"]) <= (scaled_w - 1080) / 2 + 1e-6


def test_speed_and_transitions_without_fcpxml_are_reported(tmp_path, files):
    r, tb = builder(tmp_path)
    plan = plan_for(files)
    plan.clips[1].speed = 2.0
    plan.clips[1].transition_in, plan.clips[1].transition_in_dur = "cross_dissolve", 0.5
    info = tb.build(plan, backup=False, fcpxml_path=str(tmp_path / "x.fcpxml"))
    assert r.pm.project.fcpxml_imports  # FCPXML attempted first
    assert info["mode"] == "api"  # fake importer refuses -> API fallback
    assert any("FCPXML-Import fehlgeschlagen" in w for w in info["warnings"])
    assert any("Geschwindigkeit" in w for w in info["warnings"])
    assert any("Übergänge" in w for w in info["warnings"])


def test_missing_media_raises(tmp_path, files):
    r, tb = builder(tmp_path)
    plan = plan_for(files)
    plan.clips[0].source = str(tmp_path / "gone.mp4")
    with pytest.raises(MediaMissing):
        tb.build(plan, backup=False)


def test_subtitles_and_undo(tmp_path, files):
    r, tb = builder(tmp_path)
    plan = plan_for(files)
    plan.subtitles = [SubtitleCue(0.1, 1.0, "Jo, mir gönd")]
    info = tb.build(plan)
    srt = tmp_path / "s.srt"
    srt.write_text("1\n00:00:00,100 --> 00:00:01,000\nJo, mir gönd\n", "utf-8")
    assert tb.add_subtitles(str(srt), info["timeline"])
    assert r.pm.project.timelines[0].tracks["subtitle"] == 1
    res = tb.undo_last()
    assert res["ok"] and not r.pm.project.timelines
    top = r.pm.project.pool.root.subs[0]
    assert top.GetName() == "AutoEdit AI" and not top.subs
    assert not tb.undo_last()["ok"]


def test_render_queue(tmp_path, files):
    r, tb = builder(tmp_path)
    tb.build(plan_for(files), backup=False)
    out = queue_render(r, "Test Edit", "reels", str(tmp_path / "out"))
    proj = r.pm.project
    assert proj.render_fmt == ("mp4", "H264_NVIDIA")  # NVENC preferred when offered
    assert proj.render_settings["FormatWidth"] == 1080 and proj.render_settings["FormatHeight"] == 1920
    assert render_status(r, out["job"])["status"] == "Complete"


def test_still_never_exceeds_resolve_still_duration(tmp_path):
    p = tmp_path / "IMG_0844.jpeg"
    p.write_bytes(b"x")
    r, tb = builder(tmp_path)
    plan = EditPlan(name="Fotos", profile="x", fps=25, duration=6.0,
                    clips=[PlanClip(source=str(p), src_in=0.0, src_out=6.0, record=0.0, role="main")])
    tb.build(plan)
    v = [i for i in r.pm.project.pool.appended if i["mediaType"] == 1][0]
    assert v["startFrame"] == 0 and v["endFrame"] == 124  # 5 s still @25 fps, inclusive
