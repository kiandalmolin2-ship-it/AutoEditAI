"""Command line: self-check, model setup and headless workflows.

    python -m autoedit.cli selfcheck
    python -m autoedit.cli setup-models [--whisper large-v3] [--no-clip]
    python -m autoedit.cli run --profile cinematic_drone --duration 60 --music song.wav clip1.mp4 clip2.mp4
    python -m autoedit.cli transcribe interview.mp4 --dialect basel --srt out.srt
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path

from .config import VERSION, Settings, data_dir

YUNET_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/"
             "face_detection_yunet_2023mar.onnx")


def selfcheck() -> dict:
    from . import gpu
    res: dict = {"version": VERSION, "python": sys.version.split()[0], "data_dir": str(data_dir())}
    hw = gpu.detect()
    res["hardware"] = hw.to_dict()
    for mod in ("numpy", "cv2", "librosa", "soundfile", "sklearn", "PIL", "faster_whisper", "ctranslate2",
                "torch", "transformers"):
        try:
            m = __import__(mod)
            res[mod] = getattr(m, "__version__", "ok")
        except Exception as e:  # report, do not crash
            res[mod] = f"FEHLT ({type(e).__name__})"
    try:
        from .resolve.connection import get_resolve, version
        res["resolve"] = version(get_resolve())
    except Exception as e:
        res["resolve"] = f"nicht verbunden: {getattr(e, 'message', e)}"
    models = data_dir() / "models"
    res["models"] = {"yunet": (models / "face_detection_yunet_2023mar.onnx").exists(),
                     "whisper": sorted(p.name for p in (models / "whisper").glob("*")) if (models / "whisper").exists()
                     else []}
    return res


def setup_models(whisper: str = "large-v3", clip: bool = True) -> dict:
    out = {}
    models = data_dir() / "models"
    models.mkdir(parents=True, exist_ok=True)
    yn = models / "face_detection_yunet_2023mar.onnx"
    if not yn.exists():
        tmp = yn.with_suffix(".part")
        urllib.request.urlretrieve(YUNET_URL, tmp)
        tmp.replace(yn)
    out["yunet"] = str(yn)
    from faster_whisper import download_model
    out["whisper"] = download_model(whisper, cache_dir=str(models / "whisper"))
    if clip:
        try:
            from transformers import CLIPModel, CLIPProcessor
            CLIPModel.from_pretrained("openai/clip-vit-base-patch32")
            CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
            out["clip"] = "openai/clip-vit-base-patch32"
        except ImportError:
            out["clip"] = "übersprungen (transformers nicht installiert)"
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="autoedit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selfcheck")
    sm = sub.add_parser("setup-models")
    sm.add_argument("--whisper", default="large-v3")
    sm.add_argument("--no-clip", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("files", nargs="+")
    r.add_argument("--profile", default="auto_cut")
    r.add_argument("--duration", type=float)
    r.add_argument("--music", default="auto")
    r.add_argument("--describe", default="")
    r.add_argument("--clips", type=int)
    r.add_argument("--no-resolve", action="store_true")
    t = sub.add_parser("transcribe")
    t.add_argument("file")
    t.add_argument("--dialect", default="ch")
    t.add_argument("--srt")
    a = ap.parse_args(argv)
    from .gpu import register_cuda_dlls
    register_cuda_dlls()
    if a.cmd == "selfcheck":
        print(json.dumps(selfcheck(), indent=1, ensure_ascii=False))
    elif a.cmd == "setup-models":
        print(json.dumps(setup_models(a.whisper, not a.no_clip), indent=1, ensure_ascii=False))
    elif a.cmd == "run":
        from .pipeline import JobRequest, Pipeline
        resolve = None
        if not a.no_resolve:
            try:
                from .resolve.connection import get_resolve
                resolve = get_resolve()
            except Exception as e:
                print(f"Resolve nicht verbunden ({getattr(e, 'message', e)}) – nur Dateien werden erzeugt.")
        res = Pipeline(Settings(), resolve=resolve).run(
            JobRequest(files=a.files, profile=a.profile, target_duration=a.duration, music=a.music,
                       description=a.describe, clip_count=a.clips, build_timeline=resolve is not None),
            lambda s, f, m: print(f"[{s:<12}] {f * 100:5.1f}% {m}", flush=True))
        print(json.dumps({"job": res.id, "folder": res.folder, "timelines": res.timelines,
                          "warnings": res.warnings, "files": res.files}, indent=1, ensure_ascii=False))
    elif a.cmd == "transcribe":
        from .audio.speech import transcribe_cached
        from .text import subtitles as subs
        tr = transcribe_cached(a.file, Settings(), dialect=a.dialect,
                               progress=lambda f, m: print(f"{f * 100:5.1f}% {m}", flush=True))
        for s in tr.segments:
            print(f"[{s.start:7.2f}] {s.text}")
        if a.srt:
            Path(a.srt).write_text(subs.to_srt(subs.build_cues(tr.words)), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
