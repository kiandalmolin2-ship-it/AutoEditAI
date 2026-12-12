"""EditPlan -> real, editable DaVinci Resolve timeline.

Only documented scripting-API calls are used (Resolve 18.5+ / 19 / 20):
MediaPool.ImportMedia, CreateEmptyTimeline, AppendToTimeline (clipInfo with
startFrame/endFrame/mediaType/trackIndex/recordFrame), Timeline.AddTrack,
SetTrackName, AddMarker, SetSetting, TimelineItem.SetProperty("Pan"/"ZoomX"...),
SetClipColor, SetCDL, ProjectManager.ExportProject (backup),
MediaPool.ImportTimelineFromFile (FCPXML path for retimes / transitions).

Safety:
* a .drp backup of the project is exported before anything is changed
* a *new* timeline is always created - existing timelines are never modified
* everything created is recorded in a journal so it can be undone
* source media is only referenced, never written
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from ..config import data_dir
from ..errors import MediaMissing, TimelineError
from ..models import EditPlan, Marker, PlanClip
from .connection import current_project, media_pool_index, _norm, walk_folders

log = logging.getLogger(__name__)

TRACK_NAMES = {
    ("video", 1): "V1 Hauptvideo", ("video", 2): "V2 B-Roll", ("video", 3): "V3 Grafik", ("video", 4): "V4 Captions",
    ("audio", 1): "A1 Originalton", ("audio", 2): "A2 Sprache", ("audio", 3): "A3 Musik", ("audio", 4): "A4 Effekte",
}
ROLE_COLORS = {"main": "Blue", "broll": "Teal", "music": "Purple", "speech": "Green", "sfx": "Yellow",
               "title": "Orange"}


class Journal:
    """Records created timelines / bins per job so a job can be undone."""

    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "journal.json"
        self.data = json.loads(self.path.read_text("utf-8")) if self.path.exists() else []

    def add(self, entry: dict):
        self.data.append({**entry, "time": time.strftime("%Y-%m-%d %H:%M:%S")})
        self.path.write_text(json.dumps(self.data[-200:], indent=1, ensure_ascii=False), "utf-8")

    def last(self, project: str) -> dict | None:
        for e in reversed(self.data):
            if e.get("project") == project and not e.get("undone"):
                return e
        return None

    def mark_undone(self, entry: dict):
        entry["undone"] = True
        self.path.write_text(json.dumps(self.data[-200:], indent=1, ensure_ascii=False), "utf-8")


def backup_project(resolve, label: str = "") -> str | None:
    """Save and export the current project as .drp into the backup folder."""
    pm = resolve.GetProjectManager()
    proj = current_project(resolve)
    pm.SaveProject()
    folder = data_dir() / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    name = proj.GetName()
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name)
    path = folder / f"{safe}_{time.strftime('%Y%m%d_%H%M%S')}{'_' + label if label else ''}.drp"
    ok = pm.ExportProject(name, str(path), False)
    if not ok:
        log.warning("Projektexport für Backup fehlgeschlagen")
        return None
    # keep the newest 30 backups
    files = sorted(folder.glob("*.drp"), key=os.path.getmtime)
    for old in files[:-30]:
        old.unlink(missing_ok=True)
    return str(path)


def seconds_to_frames(t: float, fps: float) -> int:
    return int(round(t * fps))


class TimelineBuilder:
    def __init__(self, resolve, settings=None, journal: Journal | None = None):
        self.resolve = resolve
        self.settings = settings
        self.journal = journal or Journal()
        self.project = current_project(resolve)
        self.media_pool = self.project.GetMediaPool()
        self.warnings: list[str] = []
        self.end_inclusive = bool(settings.get("append_end_inclusive", True)) if settings else True

    # ------------------------------------------------------------------ helpers
    def _bin(self, name: str):
        root = self.media_pool.GetRootFolder()
        top = next((f for f in root.GetSubFolderList() or [] if f.GetName() == "AutoEdit AI"), None) \
            or self.media_pool.AddSubFolder(root, "AutoEdit AI")
        safe = name[:60]
        existing = {f.GetName() for f in top.GetSubFolderList() or []}
        n, cand = 2, safe
        while cand in existing:
            cand = f"{safe} ({n})"
            n += 1
        return self.media_pool.AddSubFolder(top, cand)

    def _unique_timeline_name(self, name: str) -> str:
        names = {self.project.GetTimelineByIndex(i).GetName() for i in range(1, self.project.GetTimelineCount() + 1)}
        if name not in names:
            return name
        n = 2
        while f"{name} v{n}" in names:
            n += 1
        return f"{name} v{n}"

    def ensure_media(self, paths: list[str], folder) -> dict[str, object]:
        idx = media_pool_index(self.project)
        missing = [p for p in dict.fromkeys(paths) if _norm(p) not in idx]
        for p in missing:
            if not os.path.exists(p):
                raise MediaMissing(f"Mediendatei fehlt: {p}")
        if missing:
            self.media_pool.SetCurrentFolder(folder)
            items = self.media_pool.ImportMedia(missing) or []
            for it in items:
                fp = it.GetClipProperty("File Path")
                if fp:
                    idx[_norm(fp)] = it
            still = [p for p in missing if _norm(p) not in idx]
            if still:
                raise TimelineError("Resolve konnte Medien nicht importieren: " + ", ".join(map(os.path.basename,
                                                                                              still)),
                                    hint="Format in Resolve prüfen (Media Page) oder Datei umwandeln.")
        return {p: idx[_norm(p)] for p in paths}

    def _setup_timeline(self, plan: EditPlan, name: str):
        tl = self.media_pool.CreateEmptyTimeline(name)
        if not tl:
            raise TimelineError(f"Timeline '{name}' konnte nicht erstellt werden.")
        proj_w = int(self.project.GetSetting("timelineResolutionWidth") or 0)
        proj_h = int(self.project.GetSetting("timelineResolutionHeight") or 0)
        proj_fps = float(self.project.GetSetting("timelineFrameRate") or 0)
        if (proj_w, proj_h) != (plan.width, plan.height) or abs(proj_fps - plan.fps) > 0.01:
            ok = tl.SetSetting("useCustomSettings", "1")
            ok &= bool(tl.SetSetting("timelineResolutionWidth", str(plan.width)))
            ok &= bool(tl.SetSetting("timelineResolutionHeight", str(plan.height)))
            fps_ok = tl.SetSetting("timelineFrameRate", _fps_str(plan.fps))
            if not ok:
                self.warnings.append(f"Timeline-Auflösung {plan.width}x{plan.height} konnte nicht gesetzt werden – "
                                     "bitte in den Timeline-Einstellungen prüfen.")
            if not fps_ok:
                self.warnings.append(f"Bildrate {plan.fps} nicht übernommen, Projekt-Bildrate wird verwendet.")
            tl.SetSetting("timelineInputResMismatchBehavior", "scaleToFill" if plan.height > plan.width
                          else "scaleToFit")
        return tl

    def _tracks(self, tl, plan: EditPlan):
        need = {"video": max([c.track for c in plan.clips if c.track_type == "video"] + [1]),
                "audio": max([c.track for c in plan.clips if c.track_type == "audio"] + [1])}
        need["video"] = max(need["video"], 4 if plan.subtitles else need["video"])
        need["audio"] = max(need["audio"], 3)
        for typ in ("video", "audio"):
            while tl.GetTrackCount(typ) < need[typ]:
                ok = tl.AddTrack(typ, "stereo") if typ == "audio" else tl.AddTrack(typ)
                if not ok:
                    break
            for i in range(1, tl.GetTrackCount(typ) + 1):
                nm = plan.track_names.get(f"{typ}{i}") or TRACK_NAMES.get((typ, i))
                if nm:
                    tl.SetTrackName(typ, i, nm)

    def _clip_info(self, c: PlanClip, item, tl_start: int, fps: float, media_type: int, track: int) -> dict:
        src_fps = float(item.GetClipProperty("FPS") or fps) or fps
        if c.speed != 1.0:
            # API cannot retime: keep timeline length, mark for manual retime
            src_len = c.timeline_duration
            self.warnings.append(f"Geschwindigkeit {c.speed:.0%} bei {os.path.basename(c.source)} @ "
                                 f"{c.record:.1f}s nicht per API setzbar – Clip mit 100% platziert "
                                 "(FCPXML-Modus überträgt Geschwindigkeiten).")
        else:
            src_len = c.src_out - c.src_in
        sf = seconds_to_frames(c.src_in, src_fps)
        ef = sf + max(1, seconds_to_frames(src_len, src_fps))
        if self.end_inclusive:
            ef -= 1
        try:  # never request more frames than the item has (stills: Resolve's "standard still duration")
            avail = int(str(item.GetClipProperty("Frames") or "0").split()[0])
        except (ValueError, IndexError, TypeError):
            avail = 0
        if avail > 0:
            last = avail - 1 if self.end_inclusive else avail
            if ef > last:
                ef = last
                sf = min(sf, max(0, ef - 1))
        info = {"mediaPoolItem": item, "startFrame": sf, "endFrame": ef, "mediaType": media_type,
                "trackIndex": track, "recordFrame": tl_start + seconds_to_frames(c.record, fps)}
        return info

    # ------------------------------------------------------------------ build
    def build(self, plan: EditPlan, extra_media: dict[str, str] | None = None, backup: bool = True,
              fcpxml_path: str | None = None) -> dict:
        """Create the timeline. ``extra_media`` maps role -> rendered file (music bed, speech, captions)."""
        t0 = time.time()
        backup_file = backup_project(self.resolve, "vor_AutoEdit") if backup else None
        folder = self._bin(plan.name)
        name = self._unique_timeline_name(plan.name)
        result = None
        if fcpxml_path:
            result = self._build_fcpxml(plan, fcpxml_path, name, folder)
        if result is None:
            result = self._build_api(plan, name, folder)
        tl = result["timeline"]
        # markers (timeline-relative frame ids)
        for m in plan.markers:
            fr = seconds_to_frames(m.time, plan.fps)
            dur = max(1, seconds_to_frames(m.duration, plan.fps))
            while not tl.AddMarker(fr, m.color, m.name, m.note, dur, "") and fr < seconds_to_frames(plan.duration,
                                                                                                    plan.fps):
                fr += 1  # a marker already exists on this frame
                if fr > seconds_to_frames(m.time, plan.fps) + 3:
                    break
        self.project.SetCurrentTimeline(tl)
        try:
            self.resolve.OpenPage("edit")
        except Exception:
            pass
        self.resolve.GetProjectManager().SaveProject()
        entry = {"project": self.project.GetName(), "timeline": name, "bin": folder.GetName(),
                 "backup": backup_file, "plan": plan.name}
        self.journal.add(entry)
        return {"timeline": name, "items": result["items"], "mode": result["mode"], "backup": backup_file,
                "warnings": self.warnings, "seconds": round(time.time() - t0, 2)}

    def _build_api(self, plan: EditPlan, name: str, folder) -> dict:
        sources = [c.source for c in plan.clips]
        items = self.ensure_media(sources, folder)
        tl = self._setup_timeline(plan, name)
        self.project.SetCurrentTimeline(tl)
        self._tracks(tl, plan)
        fps = float(tl.GetSetting("timelineFrameRate") or plan.fps) or plan.fps
        tl_start = int(tl.GetStartFrame())
        infos, meta = [], []
        for c in sorted(plan.clips, key=lambda c: (c.track_type != "video", c.track, c.record)):
            item = items[c.source]
            if c.track_type == "video":
                infos.append(self._clip_info(c, item, tl_start, fps, 1, c.track))
                meta.append(c)
                if c.with_audio:
                    infos.append(self._clip_info(c, item, tl_start, fps, 2, c.audio_track))
                    meta.append(c)
            else:
                infos.append(self._clip_info(c, item, tl_start, fps, 2, c.track))
                meta.append(c)
        appended = self.media_pool.AppendToTimeline(infos) or []
        if len(appended) < len(infos):
            self.warnings.append(f"{len(infos) - len(appended)} von {len(infos)} Clips konnten nicht platziert "
                                 "werden (Resolve hat sie abgelehnt).")
        for ti, c in zip(appended, meta):
            if ti is None:
                continue
            try:
                if c.track_type == "video":
                    self._apply_transform(ti, c, plan)
                col = ROLE_COLORS.get(c.role)
                if col:
                    ti.SetClipColor(col)
            except Exception as e:  # property not supported in this Resolve version
                self.warnings.append(f"Clip-Eigenschaft nicht gesetzt: {e}")
        trans = [c for c in plan.clips if c.transition_in]
        if trans:
            self.warnings.append(f"{len(trans)} Übergänge sind als Marker gesetzt (API kann keine Übergänge "
                                 "einfügen). Im Edit-Page markieren und Strg+T drücken, oder FCPXML-Modus nutzen.")
            for c in trans:
                plan.markers.append(Marker(time=c.record, color="Cyan", name="Übergang",
                                           note=f"{c.transition_in} {c.transition_in_dur:.2f}s"))
        return {"timeline": tl, "items": len(appended), "mode": "api"}

    def _apply_transform(self, ti, c: PlanClip, plan: EditPlan):
        res = str(ti.GetMediaPoolItem().GetClipProperty("Resolution") or "1920x1080").lower().split("x")
        try:
            src_w, src_h = float(res[0]), float(res[1])
        except (ValueError, IndexError):
            src_w, src_h = 1920.0, 1080.0
        vertical = plan.height > plan.width
        zoom = c.zoom
        if vertical and src_w / src_h > plan.width / plan.height * 1.05:
            # timeline mismatch = scaleToFill: source already fills the height
            scaled_w = src_w * (plan.height / src_h) * zoom
            max_pan = (scaled_w - plan.width) / 2
            pan_px = max(-max_pan, min(max_pan, -(c.pan / 2) * scaled_w))
            ti.SetProperty("Pan", float(pan_px))
        elif c.pan:
            ti.SetProperty("Pan", float(-(c.pan / 2) * plan.width * zoom))
        if zoom != 1.0:
            ti.SetProperty("ZoomX", float(zoom))
            ti.SetProperty("ZoomY", float(zoom))

    def _build_fcpxml(self, plan: EditPlan, path: str, name: str, folder) -> dict | None:
        self.media_pool.SetCurrentFolder(folder)
        tl = self.media_pool.ImportTimelineFromFile(path, {"timelineName": name, "importSourceClips": True})
        if not tl:
            self.warnings.append("FCPXML-Import fehlgeschlagen – Timeline wird über die API erstellt "
                                 "(Speed-Ramps/Übergänge als Marker).")
            return None
        expected = len([c for c in plan.clips if c.track_type == "video" and c.track == 1])
        got = len(tl.GetItemListInTrack("video", 1) or [])
        if got < expected * 0.9:
            self.warnings.append(f"FCPXML-Import unvollständig ({got}/{expected} Clips) – API-Fallback.")
            self.media_pool.DeleteTimelines([tl])
            return None
        for (typ, i), nm in TRACK_NAMES.items():
            if i <= tl.GetTrackCount(typ):
                tl.SetTrackName(typ, i, plan.track_names.get(f"{typ}{i}", nm))
        for ti in tl.GetItemListInTrack("video", 1) or []:
            ti.SetClipColor("Blue")
        return {"timeline": tl, "items": got, "mode": "fcpxml"}

    # ------------------------------------------------------------------ extras
    def add_subtitles(self, srt_path: str, timeline_name: str) -> bool:
        """Import an SRT into the media pool and append it (creates a subtitle track)."""
        tl = self._find_timeline(timeline_name)
        if not tl:
            return False
        self.project.SetCurrentTimeline(tl)
        items = self.media_pool.ImportMedia([srt_path]) or []
        if not items:
            self.warnings.append(f"Untertitel konnten nicht importiert werden. Manuell: Datei > Importieren > "
                                 f"Untertitel… ({srt_path})")
            return False
        ok = self.media_pool.AppendToTimeline([items[0]])
        if not ok:
            self.warnings.append(f"Untertitel-Datei liegt im Media Pool, bitte auf die Timeline ziehen ({srt_path}).")
            return False
        return True

    def apply_color(self, timeline_name: str, cdl_by_source: dict[str, dict]) -> int:
        tl = self._find_timeline(timeline_name)
        n = 0
        for i in range(1, (tl.GetTrackCount("video") if tl else 0) + 1):
            for ti in tl.GetItemListInTrack("video", i) or []:
                mpi = ti.GetMediaPoolItem()
                p = mpi.GetClipProperty("File Path") if mpi else ""
                if p in cdl_by_source and ti.SetCDL(cdl_by_source[p]):
                    n += 1
        return n

    def _find_timeline(self, name: str):
        for i in range(1, self.project.GetTimelineCount() + 1):
            tl = self.project.GetTimelineByIndex(i)
            if tl.GetName() == name:
                return tl
        return None

    def undo_last(self) -> dict:
        entry = self.journal.last(self.project.GetName())
        if not entry:
            return {"ok": False, "message": "Nichts rückgängig zu machen."}
        tl = self._find_timeline(entry["timeline"])
        if tl:
            self.media_pool.DeleteTimelines([tl])
        root = self.media_pool.GetRootFolder()
        top = next((f for f in root.GetSubFolderList() or [] if f.GetName() == "AutoEdit AI"), None)
        if top:
            b = next((f for f in top.GetSubFolderList() or [] if f.GetName() == entry["bin"]), None)
            if b:
                self.media_pool.DeleteFolders([b])
        self.journal.mark_undone(entry)
        self.resolve.GetProjectManager().SaveProject()
        return {"ok": True, "message": f"Timeline '{entry['timeline']}' entfernt. Backup: {entry.get('backup')}"}


def _fps_str(fps: float) -> str:
    for nominal, s in ((23.976, "23.976"), (29.97, "29.97"), (59.94, "59.94")):
        if abs(fps - nominal) < 0.01:
            return s
    return str(int(round(fps))) if abs(fps - round(fps)) < 0.001 else f"{fps:.3f}"
