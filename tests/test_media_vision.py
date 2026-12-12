"""Video probing and KI-Bildanalyse with ground-truth media."""
import subprocess

import numpy as np

import pytest

from autoedit.errors import MediaMissing, UnsupportedMedia
from autoedit.media.probe import probe, iter_frames
from autoedit.vision.analyzer import VideoAnalyzer, mark_duplicates
from autoedit.vision import quality as Q


def _mk(path, fps, size, seconds=1.5, src="testsrc2"):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"{src}=s={size}:rate={fps}", "-t",
                    str(seconds), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(path)],
                   check=True)
    return path


@pytest.mark.parametrize("fps", [23.976, 25, 29.97, 50, 59.94])
def test_probe_framerates(tmp_path, fps):
    rate = {23.976: "24000/1001", 29.97: "30000/1001", 59.94: "60000/1001"}.get(fps, str(fps))
    p = _mk(tmp_path / "f.mp4", rate, "320x180")
    mi = probe(str(p))
    assert abs(mi.fps - fps) < 0.01
    assert mi.is_high_frame_rate == (fps >= 47)


@pytest.mark.parametrize("size,aspect", [("1920x1080", 16 / 9), ("3840x2160", 16 / 9), ("1080x1920", 9 / 16),
                                         ("640x480", 4 / 3)])
def test_probe_resolutions(tmp_path, size, aspect):
    p = _mk(tmp_path / "r.mp4", 25, size, seconds=0.5)
    mi = probe(str(p))
    assert f"{mi.width}x{mi.height}" == size
    assert abs(mi.aspect - aspect) < 0.01


def test_probe_errors(tmp_path):
    with pytest.raises(MediaMissing):
        probe(str(tmp_path / "nope.mp4"))
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video at all" * 100)
    with pytest.raises(UnsupportedMedia):
        probe(str(bad))


def test_frame_sampling_rate(media):
    frames = list(iter_frames(str(media["pan_r"]), fps=5, width=160))
    assert 19 <= len(frames) <= 21  # 4 s at 5 fps
    assert frames[0][1].shape == (90, 160, 3)


def test_scene_cut_detection(media):
    a = VideoAnalyzer().analyze(str(media["cuts"]), use_cache=False)
    starts = [s.start for s in a.shots[1:]]
    assert len(a.shots) == 3
    for truth, got in zip(media["cut_times"], starts):
        assert abs(truth - got) <= 0.05  # within ~1 frame at 25 fps


def test_camera_motion_directions(media):
    va = VideoAnalyzer()
    r = va.analyze(str(media["pan_r"]), use_cache=False).shots[0].motion
    l = va.analyze(str(media["pan_l"]), use_cache=False).shots[0].motion
    z = va.analyze(str(media["zoom"]), use_cache=False).shots[0].motion
    assert r.kind in ("pan_right", "orbit_right")
    assert l.kind in ("pan_left", "orbit_left")
    assert z.kind == "push_in"
    assert r.shake < 0.2 and r.smoothness > 0.8


def test_blur_and_exposure_flags(media):
    va = VideoAnalyzer()
    blur = va.analyze(str(media["blur"]), use_cache=False).shots[0]
    sharp = va.analyze(str(media["pan_r"]), use_cache=False).shots[0]
    dark = va.analyze(str(media["dark"]), use_cache=False).shots[0]
    assert blur.quality.sharpness < sharp.quality.sharpness - 0.3
    assert "unscharf" in blur.quality.issues and not blur.usable
    assert dark.quality.brightness < 0.25
    assert any(i in dark.quality.issues for i in ("unterbelichtet", "flaches Bild"))
    assert sharp.score > blur.score


def test_duplicate_detection(media):
    va = VideoAnalyzer()
    a = va.analyze(str(media["pan_r"]), use_cache=False).shots[0]
    b = va.analyze(str(media["pan_r"]), use_cache=False).shots[0]
    b.id = "copy"
    b.score = a.score - 0.01
    mark_duplicates([a, b])
    assert b.duplicate_of == a.id and not a.duplicate_of


def test_analysis_cache_roundtrip(media):
    va = VideoAnalyzer()
    first = va.analyze(str(media["zoom"]))
    second = va.analyze(str(media["zoom"]))
    assert first.to_dict() == second.to_dict()


def test_4k_and_slowmo_analysis(tmp_path):
    p = _mk(tmp_path / "uhd50.mp4", 50, "3840x2160", seconds=1.0, src="mandelbrot")
    a = VideoAnalyzer().analyze(str(p), use_cache=False)
    assert a.media.is_high_frame_rate and a.media.width == 3840
    assert a.shots and a.shots[0].duration > 0.9


def test_dhash_similarity():
    import numpy as np
    img = (np.random.default_rng(0).random((90, 160)) * 255).astype("uint8")
    assert Q.hamming(Q.dhash(img), Q.dhash(img)) == 0
    assert Q.hamming(Q.dhash(img), Q.dhash(255 - img)) > 30


def _photo(path, size=(400, 300), orientation=None, seed=0):
    from PIL import Image
    arr = (np.random.default_rng(seed).random((size[1], size[0], 3)) * 255).astype("uint8")
    im = Image.fromarray(arr)
    ex = im.getexif()
    if orientation:
        ex[0x0112] = orientation
    im.save(path, exif=ex)
    return str(path)


def test_photo_probe_exif_and_analysis(tmp_path):
    from autoedit.media.probe import STILL_SECONDS, iter_frames
    from autoedit.vision.analyzer import VideoAnalyzer
    p = _photo(tmp_path / "IMG_0844.jpeg", orientation=6)  # phone portrait photo
    info = probe(p)
    assert info.is_image and (info.width, info.height) == (300, 400) and info.duration == STILL_SECONDS
    frames = list(iter_frames(p, 5, 96))
    assert len(frames) == int(STILL_SECONDS * 5) and frames[0][1].shape == (128, 96, 3)
    a = VideoAnalyzer().analyze(p, use_cache=False)
    assert len(a.shots) == 1 and a.shots[0].motion.kind == "static" and "foto" in a.shots[0].tags


def test_photo_heic_and_corrupt(tmp_path):
    from autoedit.errors import UnsupportedMedia
    bad = tmp_path / "kaputt.jpg"
    bad.write_bytes(b"not an image")
    with pytest.raises(UnsupportedMedia):
        probe(str(bad))
    pillow_heif = pytest.importorskip("pillow_heif")
    from PIL import Image
    pillow_heif.register_heif_opener()
    h = tmp_path / "IMG_1.heic"
    Image.fromarray(np.full((120, 160, 3), 128, np.uint8)).save(h)
    assert (probe(str(h)).width, probe(str(h)).height) == (160, 120)


def test_photo_still_duration_setting(tmp_path):
    from autoedit.media import probe as probe_mod
    from autoedit.vision.analyzer import VideoAnalyzer
    p = _photo(tmp_path / "IMG_1.jpeg")
    try:
        a = VideoAnalyzer({"still_duration": 3.0, "analysis_fps": 5.0}).analyze(p)
        assert probe(p).duration == 3.0 and a.shots[0].end == 3.0
        b = VideoAnalyzer({"still_duration": 8.0, "analysis_fps": 5.0}).analyze(p)  # not served from 3 s cache
        assert b.shots[0].end == 8.0
    finally:
        probe_mod.set_still_duration(5.0)
