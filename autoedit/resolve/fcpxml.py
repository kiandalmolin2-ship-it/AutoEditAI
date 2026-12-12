"""FCPXML 1.9 writer.

Used (a) to transfer what the scripting API cannot create - constant-speed
retimes (speed-ramp pieces) and cross dissolves - via
``MediaPool.ImportTimelineFromFile``, and (b) as a portable export of the edit.

Layout: V1 = primary storyline (spine) with gaps; other video tracks are
connected clips (lane 1..n); audio tracks are connected audio clips
(lane -1..-n).
"""
from __future__ import annotations

import os
import urllib.parse
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

from ..models import EditPlan, MediaInfo, PlanClip


def _rate(fps: float) -> tuple[int, int]:
    """(frame duration numerator, timescale) e.g. 25 -> (1, 25); 29.97 -> (1001, 30000)."""
    for nom, fd in ((23.976, (1001, 24000)), (29.97, (1001, 30000)), (59.94, (1001, 60000)), (47.952, (1001, 48000))):
        if abs(fps - nom) < 0.01:
            return fd
    return 1, int(round(fps))


class _T:
    def __init__(self, fps: float):
        self.num, self.scale = _rate(fps)

    def frames(self, seconds: float) -> int:
        return int(round(seconds * self.scale / self.num))

    def __call__(self, seconds: float) -> str:
        n = self.frames(seconds) * self.num
        if n == 0:
            return "0s"
        f = Fraction(n, self.scale)
        return f"{f.numerator}/{f.denominator}s" if f.denominator != 1 else f"{f.numerator}s"


def file_url(path: str) -> str:
    p = os.path.abspath(path).replace("\\", "/")
    if not p.startswith("/"):
        p = "/" + p  # Windows drive letter
    return "file://" + urllib.parse.quote(p, safe="/:")


def write_fcpxml(plan: EditPlan, media: dict[str, MediaInfo], out: str) -> str:
    T = _T(plan.fps)
    root = ET.Element("fcpxml", version="1.9")
    res = ET.SubElement(root, "resources")
    ET.SubElement(res, "format", id="r0", name=f"FFVideoFormat{plan.height}p{int(round(plan.fps))}",
                  frameDuration=T(1 / plan.fps) if T.num == 1 else f"{T.num}/{T.scale}s",
                  width=str(plan.width), height=str(plan.height))
    assets: dict[str, str] = {}
    for i, (path, mi) in enumerate(media.items(), 1):
        aid = f"a{i}"
        assets[path] = aid
        fmt_id = f"f{i}"
        if mi.has_video:
            n, sc = _rate(mi.fps or plan.fps)
            ET.SubElement(res, "format", id=fmt_id, frameDuration=f"{n}/{sc}s", width=str(mi.width),
                          height=str(mi.height))
        a = ET.SubElement(res, "asset", id=aid, name=Path(path).stem, start="0s", duration=T(mi.duration),
                          hasVideo="1" if mi.has_video else "0", hasAudio="1" if mi.has_audio else "0",
                          audioSources="1" if mi.has_audio else "0",
                          audioChannels=str(mi.audio_channels or 2), audioRate=str(mi.sample_rate or 48000))
        if mi.has_video:
            a.set("format", fmt_id)
        ET.SubElement(a, "media-rep", kind="original-media", src=file_url(path))
    lib = ET.SubElement(root, "library")
    ev = ET.SubElement(lib, "event", name="AutoEdit AI")
    proj = ET.SubElement(ev, "project", name=plan.name)
    seq = ET.SubElement(proj, "sequence", format="r0", duration=T(plan.duration), tcStart="0s",
                        tcFormat="NDF", audioLayout="stereo", audioRate="48k")
    spine = ET.SubElement(seq, "spine")
    v1 = sorted([c for c in plan.clips if c.track_type == "video" and c.track == 1], key=lambda c: c.record)
    others = [c for c in plan.clips if not (c.track_type == "video" and c.track == 1)]
    cursor = 0.0
    spine_items: list[tuple[ET.Element, PlanClip]] = []
    for c in v1:
        if c.record - cursor > 0.5 / plan.fps:
            gap = ET.SubElement(spine, "gap", name="Gap", offset=T(cursor), start="0s", duration=T(c.record - cursor))
            spine_items.append((gap, None))  # type: ignore[arg-type]
            cursor = c.record
        if c.transition_in and spine_items and spine_items[-1][1] is not None:
            d = c.transition_in_dur
            tr = ET.SubElement(spine, "transition", name="Cross Dissolve", offset=T(c.record - d / 2), duration=T(d))
            ET.SubElement(tr, "filter-video", ref="", name="Cross Dissolve")
        el = _clip(spine, c, assets, T, offset=c.record)
        spine_items.append((el, c))
        cursor = c.record + c.timeline_duration
    # connected clips: attach to the spine clip (or gap) covering their start
    if not spine_items:
        gap = ET.SubElement(spine, "gap", name="Gap", offset="0s", start="0s", duration=T(plan.duration))
        spine_items.append((gap, None))  # type: ignore[arg-type]
    for c in sorted(others, key=lambda c: c.record):
        parent, _pc = _parent_at(spine_items, c.record, T)
        lane = c.track - 1 if c.track_type == "video" else -c.track  # V1 is the spine
        # connected clip offset is expressed in the parent's *source* time
        local = _src_start(parent) + (c.record - _offset(parent))
        _clip(parent, c, assets, T, offset=local, lane=lane)
    if os.path.dirname(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    with open(out, "wb") as f:
        f.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n')
        tree.write(f, encoding="utf-8", xml_declaration=False)
    return out


def _clip(parent: ET.Element, c: PlanClip, assets: dict, T: _T, offset: float, lane: int | None = None) -> ET.Element:
    dur = c.timeline_duration
    # with a retime, "start" is expressed in retimed (output) time of the asset
    start = c.src_in / c.speed if c.speed != 1.0 else c.src_in
    el = ET.SubElement(parent, "asset-clip", ref=assets[c.source], name=Path(c.source).stem, offset=T(offset),
                       start=T(start), duration=T(dur), tcFormat="NDF")
    el.set("_src_start", str(start))
    el.set("_offset", str(offset))
    if lane is not None:
        el.set("lane", str(lane))
    if c.track_type == "audio" or c.role in ("music", "speech"):
        el.set("audioRole", {"music": "music", "speech": "dialogue"}.get(c.role, "effects"))
    elif not c.with_audio and lane is None:
        el.set("srcEnable", "video")
    elif lane is not None and c.track_type == "video" and not c.with_audio:
        el.set("srcEnable", "video")
    if c.speed != 1.0:
        tm = ET.SubElement(el, "timeMap")
        ET.SubElement(tm, "timept", time="0s", value="0s", interp="linear")
        ET.SubElement(tm, "timept", time=T(c.src_out / c.speed + 1), value=T(c.src_out + c.speed), interp="linear")
    if c.volume_db:
        ET.SubElement(el, "adjust-volume", amount=f"{c.volume_db:+.1f}dB")
    if c.zoom != 1.0 or c.pan:
        ET.SubElement(el, "adjust-transform", position=f"{-c.pan * 50:.2f} 0", scale=f"{c.zoom:.3f} {c.zoom:.3f}")
    return el


def _src_start(el: ET.Element) -> float:
    return float(el.get("_src_start", "0"))


def _offset(el: ET.Element) -> float:
    return float(el.get("_offset", "0"))


def _parent_at(items, t: float, T: _T):
    best = items[0]
    for el, c in items:
        off = _offset(el) if el.get("_offset") else _gap_offset(el)
        if off <= t + 1e-6:
            best = (el, c)
    el, c = best
    if el.tag == "gap" and not el.get("_offset"):
        el.set("_offset", str(_gap_offset(el)))
        el.set("_src_start", "0")
    return best


def _gap_offset(el: ET.Element) -> float:
    v = el.get("offset", "0s").rstrip("s")
    return float(Fraction(v)) if v else 0.0


def strip_private(path: str) -> None:
    """Remove helper attributes (written for connected-clip maths) from the file."""
    tree = ET.parse(path)
    for el in tree.iter():
        for k in [k for k in el.attrib if k.startswith("_")]:
            del el.attrib[k]
    with open(path, "wb") as f:
        f.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n')
        tree.write(f, encoding="utf-8", xml_declaration=False)
