import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session", autouse=True)
def isolated_home(tmp_path_factory):
    home = tmp_path_factory.mktemp("autoedit_home")
    os.environ["AUTOEDIT_HOME"] = str(home)
    return home


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    """Synthetic media with known ground truth, generated once per test session."""
    from tests import media_gen as g
    d = tmp_path_factory.mktemp("media")
    m = {}
    m["pan_r"] = g.pan_clip(d / "pan_r.mp4", seconds=4, size="320x180", speed=80, direction=1)
    m["pan_l"] = g.pan_clip(d / "pan_l.mp4", seconds=4, size="320x180", speed=80, direction=-1)
    m["zoom"] = g.zoom_clip(d / "zoom.mp4", seconds=4, size="320x180")
    m["blur"] = g.pan_clip(d / "blur.mp4", seconds=3, size="320x180", speed=60, blur=True)
    m["dark"] = g.static_clip(d / "dark.mp4", seconds=3, size="320x180", src="mandelbrot", dark=True)
    m["cuts"] = d / "cuts.mp4"
    m["cut_times"] = g.concat(m["cuts"], [m["pan_r"], m["zoom"], m["pan_l"]], size="320x180")
    m["music120"] = g.click_music(d / "m120.wav", bpm=120, seconds=40, drop_at=16)
    m["music90"] = g.click_music(d / "m90.wav", bpm=90, seconds=30, drop_at=None)
    return m
