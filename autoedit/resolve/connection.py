"""Connection to DaVinci Resolve Studio via the official scripting API
(``DaVinciResolveScript`` / fusionscript), as documented in
``<ProgramData>/Blackmagic Design/DaVinci Resolve/Support/Developer/Scripting/README.txt``.

Requires Resolve Studio running and Preferences > System > General >
"External scripting using" = Local.
"""
from __future__ import annotations

import importlib
import logging
import os
import platform
import sys
from typing import Any

from ..errors import NoProject, ResolveNotRunning

log = logging.getLogger(__name__)


def _default_paths() -> tuple[str, str]:
    sysname = platform.system()
    if sysname == "Windows":
        api = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
                           "Blackmagic Design", "DaVinci Resolve", "Support", "Developer", "Scripting")
        lib = os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"),
                           "Blackmagic Design", "DaVinci Resolve", "fusionscript.dll")
    elif sysname == "Darwin":
        api = "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting"
        lib = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"
    else:
        api = "/opt/resolve/Developer/Scripting"
        lib = "/opt/resolve/libs/Fusion/fusionscript.so"
    return api, lib


def load_module():
    api, lib = _default_paths()
    os.environ.setdefault("RESOLVE_SCRIPT_API", api)
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", lib)
    mod_path = os.path.join(os.environ["RESOLVE_SCRIPT_API"], "Modules")
    if mod_path not in sys.path:
        sys.path.append(mod_path)
    try:
        return importlib.import_module("DaVinciResolveScript")
    except ImportError as e:
        raise ResolveNotRunning("Resolve-Skriptmodul nicht gefunden. Ist DaVinci Resolve Studio installiert?",
                                detail=str(e)) from e


_resolve: Any = None


def get_resolve(force: bool = False):
    """Return the Resolve object (cached). Test code may inject a fake via ``set_resolve``."""
    global _resolve
    if _resolve is not None and not force:
        try:
            _resolve.GetVersionString()
            return _resolve
        except Exception:
            _resolve = None
    dvr = load_module()
    r = dvr.scriptapp("Resolve")
    if r is None:
        raise ResolveNotRunning("Keine Verbindung zu DaVinci Resolve.")
    _resolve = r
    return r


def set_resolve(obj) -> None:
    global _resolve
    _resolve = obj


def current_project(resolve=None):
    resolve = resolve or get_resolve()
    pm = resolve.GetProjectManager()
    proj = pm.GetCurrentProject() if pm else None
    if not proj:
        raise NoProject("Kein Resolve-Projekt geöffnet.")
    return proj


def version(resolve=None) -> dict:
    resolve = resolve or get_resolve()
    v = resolve.GetVersion() if hasattr(resolve, "GetVersion") else []
    return {"product": resolve.GetProductName(), "version": resolve.GetVersionString(),
            "major": int(v[0]) if v else 0, "minor": int(v[1]) if len(v) > 1 else 0,
            "studio": "Studio" in (resolve.GetProductName() or "")}


def walk_folders(folder):
    yield folder
    for sub in folder.GetSubFolderList() or []:
        yield from walk_folders(sub)


def media_pool_index(project) -> dict[str, Any]:
    """Map absolute file path (lower-case on Windows) -> MediaPoolItem."""
    idx = {}
    mp = project.GetMediaPool()
    for f in walk_folders(mp.GetRootFolder()):
        for clip in f.GetClipList() or []:
            p = clip.GetClipProperty("File Path")
            if p:
                idx[_norm(p)] = clip
    return idx


def _norm(p: str) -> str:
    p = os.path.abspath(p)
    return p.lower() if os.name == "nt" else p


def project_summary(resolve=None) -> dict:
    """Dashboard information from the open project."""
    resolve = resolve or get_resolve()
    proj = current_project(resolve)
    mp = proj.GetMediaPool()
    videos, audios, total = [], [], 0.0
    for f in walk_folders(mp.GetRootFolder()):
        for clip in f.GetClipList() or []:
            props = clip.GetClipProperty() or {}
            path = props.get("File Path", "")
            typ = (props.get("Type") or "").lower()
            dur = _tc_to_seconds(props.get("Duration", ""), float(props.get("FPS") or 25) or 25)
            entry = {"name": clip.GetName(), "path": path, "duration": dur, "type": typ, "fps": props.get("FPS"),
                     "resolution": props.get("Resolution", "")}
            if "audio" in typ and "video" not in typ:
                audios.append(entry)
            elif path:
                videos.append(entry)
                total += dur
    tl = proj.GetCurrentTimeline()
    return {"project": proj.GetName(), "resolve": version(resolve), "videos": videos, "audios": audios,
            "video_count": len(videos), "audio_count": len(audios), "total_duration": round(total, 2),
            "timeline": tl.GetName() if tl else None, "timeline_count": proj.GetTimelineCount()}


def _tc_to_seconds(tc: str, fps: float) -> float:
    try:
        parts = [int(x) for x in tc.replace(";", ":").split(":")]
        if len(parts) == 4:
            h, m, s, f = parts
            return h * 3600 + m * 60 + s + f / fps
    except (ValueError, AttributeError):
        pass
    return 0.0
