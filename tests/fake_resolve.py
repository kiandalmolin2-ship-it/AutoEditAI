"""In-memory stand-in for the DaVinci Resolve scripting API.

Implements exactly the subset of documented calls AutoEdit AI uses, with the
same names and argument conventions, and records every call. It lets the
timeline builder be tested in CI; it is NOT a substitute for the manual
acceptance test inside Resolve Studio (see docs/TESTBERICHT.md).
"""
from __future__ import annotations

import os


class FakeMediaPoolItem:
    def __init__(self, path, fps=25.0, resolution="1920x1080", duration_frames=2500):
        self.path, self.fps, self.resolution = path, fps, resolution
        self.duration_frames = duration_frames

    def GetName(self):
        return os.path.basename(self.path)

    def GetClipProperty(self, key=None):
        props = {"File Path": self.path, "FPS": str(self.fps), "Resolution": self.resolution,
                 "Type": "Audio" if self.path.endswith((".wav", ".mp3")) else "Video + Audio",
                 "Duration": "00:01:40:00",
                 # stills get Resolve's standard still duration (5 s)
                 "Frames": str(int(5 * float(self.fps))) if self.path.lower().endswith((".jpg", ".jpeg", ".png"))
                 else "2500"}
        return props if key is None else props.get(key)

    def GetMediaId(self):
        return str(id(self))


class FakeFolder:
    def __init__(self, name):
        self.name, self.clips, self.subs = name, [], []

    def GetName(self):
        return self.name

    def GetClipList(self):
        return list(self.clips)

    def GetSubFolderList(self):
        return list(self.subs)


class FakeTimelineItem:
    def __init__(self, info, track_type):
        self.info, self.track_type = info, track_type
        self.props, self.color, self.cdl = {}, None, None

    def GetMediaPoolItem(self):
        return self.info["mediaPoolItem"]

    def SetProperty(self, k, v):
        self.props[k] = v
        return True

    def SetClipColor(self, c):
        self.color = c
        return True

    def SetCDL(self, cdl):
        self.cdl = cdl
        return True

    def GetStart(self):
        return self.info["recordFrame"]

    def GetDuration(self):
        return self.info["endFrame"] - self.info["startFrame"] + 1


class FakeTimeline:
    def __init__(self, name, fps="25"):
        self.name = name
        self.settings = {"timelineFrameRate": fps}
        self.tracks = {"video": 1, "audio": 1, "subtitle": 0}
        self.track_names = {}
        self.items = {"video": {}, "audio": {}, "subtitle": {}}
        self.markers = {}

    def GetName(self):
        return self.name

    def GetStartFrame(self):
        return 90000  # 01:00:00:00 at 25 fps

    def GetTrackCount(self, t):
        return self.tracks[t]

    def AddTrack(self, t, sub=None):
        self.tracks[t] += 1
        return True

    def SetTrackName(self, t, i, n):
        if i > self.tracks[t]:
            return False
        self.track_names[(t, i)] = n
        return True

    def GetItemListInTrack(self, t, i):
        return self.items[t].get(i, [])

    def AddMarker(self, frame, color, name, note, dur, custom=""):
        if frame in self.markers:
            return False
        self.markers[frame] = (color, name, note, dur)
        return True

    def SetSetting(self, k, v):
        self.settings[k] = v
        return True

    def GetSetting(self, k=None):
        return self.settings.get(k) if k else self.settings


class FakeMediaPool:
    def __init__(self, project):
        self.project = project
        self.root = FakeFolder("Master")
        self.current = self.root
        self.imported = []
        self.appended = []
        self.fail_import = set()

    def GetRootFolder(self):
        return self.root

    def AddSubFolder(self, parent, name):
        f = FakeFolder(name)
        parent.subs.append(f)
        return f

    def SetCurrentFolder(self, f):
        self.current = f
        return True

    def ImportMedia(self, paths):
        out = []
        for p in paths:
            if p in self.fail_import:
                continue
            it = FakeMediaPoolItem(p, resolution="3840x2160" if "4k" in p else "1920x1080")
            self.current.clips.append(it)
            out.append(it)
            self.imported.append(p)
        return out

    def CreateEmptyTimeline(self, name):
        tl = FakeTimeline(name)
        self.project.timelines.append(tl)
        self.project.current = tl
        return tl

    def AppendToTimeline(self, infos):
        tl = self.project.current
        out = []
        for info in infos:
            if isinstance(info, FakeMediaPoolItem):  # subtitle append
                tl.tracks["subtitle"] += 1
                out.append(FakeTimelineItem({"mediaPoolItem": info, "recordFrame": 0, "startFrame": 0,
                                             "endFrame": 0}, "subtitle"))
                continue
            t = "video" if info.get("mediaType", 1) == 1 else "audio"
            tr = info.get("trackIndex", 1)
            if tr > tl.tracks[t]:
                out.append(None)
                continue
            item = FakeTimelineItem(info, t)
            tl.items[t].setdefault(tr, []).append(item)
            self.appended.append(info)
            out.append(item)
        return out

    def ImportTimelineFromFile(self, path, opts):
        self.project.fcpxml_imports.append((path, opts))
        return None  # simulate an importer that rejects the file -> builder must fall back

    def DeleteTimelines(self, tls):
        for t in tls:
            self.project.timelines.remove(t)
        return True

    def DeleteFolders(self, fs):
        def rm(folder):
            for f in fs:
                if f in folder.subs:
                    folder.subs.remove(f)
            for s in folder.subs:
                rm(s)
        rm(self.root)
        return True


class FakeProject:
    def __init__(self, name="Testprojekt"):
        self.name = name
        self.timelines = []
        self.current = None
        self.settings = {"timelineResolutionWidth": "1920", "timelineResolutionHeight": "1080",
                         "timelineFrameRate": "25"}
        self.pool = FakeMediaPool(self)
        self.fcpxml_imports = []
        self.render_jobs = []

    def GetName(self):
        return self.name

    def GetMediaPool(self):
        return self.pool

    def GetTimelineCount(self):
        return len(self.timelines)

    def GetTimelineByIndex(self, i):
        return self.timelines[i - 1]

    def GetCurrentTimeline(self):
        return self.current

    def SetCurrentTimeline(self, tl):
        self.current = tl
        return True

    def GetSetting(self, k=None):
        return self.settings.get(k)

    def SetSetting(self, k, v):
        self.settings[k] = v
        return True

    # render
    def GetRenderCodecs(self, fmt):
        return {"H.264": "H264", "H.264 NVIDIA": "H264_NVIDIA", "H.265": "H265"}

    def SetCurrentRenderFormatAndCodec(self, f, c):
        self.render_fmt = (f, c)
        return True

    def SetRenderSettings(self, s):
        self.render_settings = s
        return True

    def AddRenderJob(self):
        self.render_jobs.append("job%d" % len(self.render_jobs))
        return self.render_jobs[-1]

    def StartRendering(self, jobs, interactive=False):
        return True

    def GetRenderJobStatus(self, job):
        return {"JobStatus": "Complete", "CompletionPercentage": 100}

    def IsRenderingInProgress(self):
        return False


class FakeProjectManager:
    def __init__(self):
        self.project = FakeProject()
        self.saved = 0
        self.exports = []

    def GetCurrentProject(self):
        return self.project

    def SaveProject(self):
        self.saved += 1
        return True

    def ExportProject(self, name, path, stills=True):
        open(path, "w").write("fake drp")
        self.exports.append(path)
        return True


class FakeResolve:
    def __init__(self):
        self.pm = FakeProjectManager()
        self.page = None

    def GetProjectManager(self):
        return self.pm

    def GetProductName(self):
        return "DaVinci Resolve Studio"

    def GetVersionString(self):
        return "20.0.0"

    def GetVersion(self):
        return [20, 0, 0, 0, ""]

    def OpenPage(self, p):
        self.page = p
        return True
