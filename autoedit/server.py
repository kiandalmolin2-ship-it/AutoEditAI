"""Local JSON API used by the Electron UI (Workflow Integration plugin).

Binds to 127.0.0.1 only and requires the per-session token the plugin passes
(``X-AutoEdit-Token``). Long work runs in background jobs with progress.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from . import gpu
from .config import VERSION, ProfileStore, Settings, data_dir
from .errors import AutoEditError, ResolveNotRunning
from .media.cache import Cache
from .models import Transcript

log = logging.getLogger("autoedit.server")


class Job:
    def __init__(self, kind: str):
        self.id = uuid.uuid4().hex[:10]
        self.kind = kind
        self.stage = "wartet"
        self.progress = 0.0
        self.message = ""
        self.status = "running"
        self.result = None
        self.error = None
        self.started = time.time()
        self.cancel = False

    def to_dict(self, full: bool = True):
        d = {"id": self.id, "kind": self.kind, "stage": self.stage, "progress": round(self.progress, 3),
             "message": self.message, "status": self.status, "error": self.error,
             "elapsed": round(time.time() - self.started, 1)}
        if full:
            d["result"] = self.result
        return d


STAGE_WEIGHT = {"analyse": (0.0, 0.45), "transkription": (0.45, 0.7), "sprecher": (0.7, 0.75),
                "musik": (0.75, 0.82), "planung": (0.82, 0.85), "assets": (0.85, 0.93), "timeline": (0.93, 1.0)}


class App:
    def __init__(self):
        self.settings = Settings()
        self.cache = Cache()
        self.profiles = ProfileStore()
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()

    # ------------------------------------------------------------- resolve
    def resolve(self, required: bool = False):
        try:
            from .resolve.connection import get_resolve
            return get_resolve()
        except AutoEditError:
            if required:
                raise
            return None

    def start_job(self, kind: str, fn):
        job = Job(kind)
        self.jobs[job.id] = job

        def progress(stage, frac, msg):
            lo, hi = STAGE_WEIGHT.get(stage, (0, 1))
            job.stage, job.message = stage, msg
            job.progress = max(job.progress, lo + (hi - lo) * max(0.0, min(1.0, frac)))

        def runner():
            try:
                job.result = fn(progress)
                job.status, job.progress, job.message = "done", 1.0, "Fertig"
            except AutoEditError as e:
                job.status, job.error = "error", e.to_dict()
                log.error("Job %s: %s (%s)", job.id, e.message, e.detail)
            except MemoryError:
                job.status, job.error = "error", {"code": "out_of_memory", "message": "Arbeitsspeicher reicht nicht.",
                                                  "hint": "Weniger Dateien gleichzeitig verarbeiten."}
            except Exception as e:  # unexpected -> still visible to the user, never silent
                job.status = "error"
                job.error = {"code": "internal", "message": f"Unerwarteter Fehler: {e}",
                             "hint": "Log-Datei prüfen (Einstellungen > Diagnose).",
                             "detail": traceback.format_exc()[-3000:]}
                log.exception("Job %s failed", job.id)

        threading.Thread(target=runner, daemon=True).start()
        return job

    # ------------------------------------------------------------- handlers
    def status(self, _q):
        hw = gpu.detect().to_dict()
        res = {"version": VERSION, "hardware": hw, "resolve": None, "data_dir": str(data_dir())}
        try:
            from .resolve.connection import version
            res["resolve"] = version(self.resolve(True))
        except AutoEditError as e:
            res["resolve_error"] = e.to_dict()
        return res

    def project(self, _q):
        from .resolve.connection import project_summary
        s = project_summary(self.resolve(True))
        s["recent"] = self.settings.get("recent_projects", [])
        return s

    def job_create(self, body):
        from .pipeline import JobRequest, Pipeline
        req = JobRequest(**{k: v for k, v in body.items() if k in JobRequest.__dataclass_fields__})
        if not req.files:
            raise AutoEditError("Keine Dateien ausgewählt.", "Im Bereich 'Medien' Clips auswählen.")

        def run(progress):
            pipe = Pipeline(self.settings, self.cache, self.resolve() if req.build_timeline else None)
            r = pipe.run(req, progress)
            return _jsonable(r.__dict__)
        return self.start_job("edit", run).to_dict()

    def music_analyze(self, body):
        from .audio.music import analyze_music
        return analyze_music(body["path"], self.cache).to_dict()

    def music_library(self, body):
        from .audio import library as lib
        from .pipeline import Pipeline

        def run(progress):
            pipe = Pipeline(self.settings, self.cache, self.resolve())
            rules = self.profiles.get(body.get("profile", "auto_cut"))
            library = pipe.music_library(progress)
            ranked = lib.rank_tracks(library, rules, float(body.get("duration") or 60), body.get("energy", 0.5))
            brief = lib.search_brief(rules, [], float(body.get("duration") or 60), body.get("description", ""))
            return {"tracks": [t.to_dict() for t in ranked], "brief": brief}
        return self.start_job("music", run).to_dict()

    def transcribe(self, body):
        from .audio.diarize import assign_speakers
        from .audio.speech import load_manual, transcribe_cached
        from .text.transcript_edit import find_issues

        def run(progress):
            path = body["path"]
            tr = load_manual(path, self.cache) if not body.get("fresh") else None
            if tr is None:
                tr = transcribe_cached(path, self.settings, self.cache, dialect=body.get("dialect", "ch"),
                                       progress=lambda f, m: progress("transkription", f, m),
                                       vocabulary=body.get("vocabulary"))
                if self.settings.get("diarization", "auto") != "off":
                    progress("sprecher", 0.5, "Sprechererkennung")
                    tr = assign_speakers(tr, path, self.settings.get("diarization", "auto"),
                                         self.settings.get("hf_token", ""), body.get("n_speakers"))
            rules = self.profiles.get(body.get("profile", "interview_ch"))
            issues = find_issues(tr.words, rules, [(s.start, s.end, s.text) for s in tr.segments])
            return {"transcript": tr.to_dict(), "issues": [i.to_dict() for i in issues]}
        return self.start_job("transcribe", run).to_dict()

    def transcript_save(self, body):
        from .audio.speech import save_transcript_edit
        tr = Transcript.from_dict(body["transcript"])
        save_transcript_edit(tr, self.cache)
        return {"ok": True}

    def subtitles_export(self, body):
        from .text import subtitles as subs
        from .text.transcript_edit import find_issues, keep_ranges, remap_words
        tr = Transcript.from_dict(body["transcript"])
        style = {**self.settings["subtitle_style"], **body.get("style", {})}
        words = tr.words
        if body.get("removed") or body.get("apply_cuts"):
            rules = self.profiles.get(body.get("profile", "interview_ch"))
            iss = find_issues(words, rules)
            keeps = keep_ranges(words, iss, words[-1].end + 1 if words else 0,
                                [tuple(x) for x in body.get("removed", [])], body.get("restored"))
            words = remap_words(words, keeps)
        cues = subs.build_cues(words, style.get("max_chars", 42), style.get("max_lines", 2), mode=style.get("mode",
                                                                                                          "classic"))
        out = Path(body.get("out") or (data_dir() / "exports" / f"{Path(tr.source).stem}.srt"))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(subs.to_vtt(cues) if out.suffix == ".vtt" else subs.to_srt(cues), "utf-8")
        return {"path": str(out), "cues": len(cues)}

    def interview_edit(self, body):
        """Build the interview with the user's transcript selections (text-based editing)."""
        from .pipeline import JobRequest, Pipeline
        from .edit.interview import plan_interview

        def run(progress):
            pipe = Pipeline(self.settings, self.cache, self.resolve())
            req = JobRequest(files=[body["path"]], profile=body.get("profile", "interview_ch"),
                             build_timeline=body.get("build", True))
            rules = pipe.rules_for(req)
            rules.update(body.get("overrides", {}))
            analyses = pipe.analyze_videos([body["path"]], progress)
            tr = Transcript.from_dict(body["transcript"])
            plan, _ = plan_interview(analyses[0], tr, rules, name=body.get("name", "Interview"),
                                     user_removed=[tuple(x) for x in body.get("removed", [])],
                                     user_restored=body.get("restored", []))
            folder = data_dir() / "jobs" / time.strftime("%Y%m%d-%H%M%S-interview")
            files = pipe.render_assets(plan, rules, folder, {body["path"]: tr})
            out = {"plan": plan.to_dict(), "files": files, "timeline": None}
            if body.get("build", True) and pipe.resolve is not None:
                from .resolve.builder import TimelineBuilder
                tb = TimelineBuilder(pipe.resolve, self.settings)
                out["timeline"] = tb.build(plan, fcpxml_path=None)
                if files.get("srt"):
                    tb.add_subtitles(files["srt"], out["timeline"]["timeline"])
                out["warnings"] = tb.warnings
            return out
        return self.start_job("interview", run).to_dict()

    def build_plan(self, body):
        """(Re)build a stored plan in Resolve - e.g. after preview approval."""
        from .models import EditPlan
        from .resolve.builder import TimelineBuilder
        plan = EditPlan.from_dict(json.loads(Path(body["plan_path"]).read_text("utf-8")))
        tb = TimelineBuilder(self.resolve(True), self.settings)
        info = tb.build(plan, fcpxml_path=body.get("fcpxml"))
        if body.get("srt"):
            tb.add_subtitles(body["srt"], info["timeline"])
        return info

    def export(self, body):
        from .resolve.render import queue_render
        preset = body.get("preset", "youtube_1080")
        if preset == "custom":
            preset = {"format": body.get("format", "mp4"), "codec": [body.get("codec", "H264")],
                      "width": int(body["width"]), "height": int(body["height"]),
                      "bitrate_kbps": int(body.get("bitrate_kbps", 0)), "audio": body.get("audio", "aac")}
        return queue_render(self.resolve(True), body["timeline"], preset,
                            body.get("target_dir") or str(Path.home() / "Videos" / "AutoEdit AI"),
                            body.get("file_name"), body.get("fps"))

    def export_status(self, q):
        from .resolve.render import render_status
        return render_status(self.resolve(True), q["job"][0])

    def presets(self, _q):
        from .resolve.render import EXPORT_PRESETS
        return EXPORT_PRESETS

    def undo(self, _body):
        from .resolve.builder import TimelineBuilder
        return TimelineBuilder(self.resolve(True), self.settings).undo_last()

    def apply_color(self, body):
        from .edit.color import to_cdl
        from .models import EditPlan
        from .resolve.builder import TimelineBuilder
        plan = EditPlan.from_dict(json.loads(Path(body["plan_path"]).read_text("utf-8")))
        by_src = {}
        for c in plan.clips:
            sug = plan.color_suggestions.get(c.shot_id)
            if sug:
                by_src[c.source] = to_cdl(sug)
        n = TimelineBuilder(self.resolve(True), self.settings).apply_color(body["timeline"], by_src)
        return {"applied": n}

    def analyze_media(self, body):
        from .pipeline import Pipeline, _summary

        def run(progress):
            pipe = Pipeline(self.settings, self.cache)
            return [_summary(a) for a in pipe.analyze_videos(body["files"], progress)]
        return self.start_job("analyse", run).to_dict()

    def parse_instruction(self, body):
        from .text.instructions import parse_with_llm
        return parse_with_llm(body.get("text", ""), self.settings)


def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if hasattr(o, "to_dict"):
        return o.to_dict()
    return o


def make_handler(app: App, token: str):
    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _send(self, code, obj):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "null")
            self.end_headers()
            self.wfile.write(data)

        def _auth(self) -> bool:
            if token and self.headers.get("X-AutoEdit-Token") != token:
                self._send(403, {"error": {"code": "forbidden", "message": "Ungültiges Token"}})
                return False
            return True

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "null")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-AutoEdit-Token")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE")
            self.end_headers()

        def _dispatch(self, method):
            if not self._auth():
                return
            u = urlparse(self.path)
            q = parse_qs(u.query)
            p = u.path.rstrip("/")
            try:
                body = self._body() if method in ("POST", "DELETE") else {}
                if method == "GET" and p == "/api/ping":
                    return self._send(200, {"ok": True, "version": VERSION})
                if method == "GET" and p == "/api/status":
                    return self._send(200, app.status(q))
                if method == "GET" and p == "/api/project":
                    return self._send(200, app.project(q))
                if method == "GET" and p == "/api/profiles":
                    return self._send(200, app.profiles.names())
                if method == "GET" and p.startswith("/api/profiles/"):
                    return self._send(200, app.profiles.get(p.split("/")[-1]))
                if method == "POST" and p == "/api/profiles":
                    return self._send(200, {"path": str(app.profiles.save(body["id"], body["rules"]))})
                if method == "DELETE" and p.startswith("/api/profiles/"):
                    return self._send(200, {"deleted": app.profiles.delete(p.split("/")[-1])})
                if method == "GET" and p == "/api/settings":
                    return self._send(200, app.settings.data)
                if method == "POST" and p == "/api/settings":
                    app.settings.update(body)
                    return self._send(200, app.settings.data)
                if method == "GET" and p == "/api/jobs":
                    return self._send(200, [j.to_dict(False) for j in app.jobs.values()])
                if method == "GET" and p.startswith("/api/jobs/"):
                    j = app.jobs.get(p.split("/")[-1])
                    return self._send(200 if j else 404, j.to_dict() if j else {"error": {"message": "Job unbekannt"}})
                if method == "GET" and p == "/api/presets":
                    return self._send(200, app.presets(q))
                if method == "GET" and p == "/api/export/status":
                    return self._send(200, app.export_status(q))
                if method == "POST" and p == "/api/cache/clear":
                    return self._send(200, {"removed": app.cache.clear()})
                routes = {"/api/jobs": app.job_create, "/api/music/analyze": app.music_analyze,
                          "/api/music/library": app.music_library, "/api/transcribe": app.transcribe,
                          "/api/transcript/save": app.transcript_save, "/api/subtitles/export": app.subtitles_export,
                          "/api/interview/edit": app.interview_edit, "/api/build": app.build_plan,
                          "/api/export": app.export, "/api/undo": app.undo, "/api/color/apply": app.apply_color,
                          "/api/analyze": app.analyze_media, "/api/instruction": app.parse_instruction}
                if method == "POST" and p in routes:
                    return self._send(200, routes[p](body))
                self._send(404, {"error": {"code": "not_found", "message": f"Unbekannter Endpunkt {p}"}})
            except AutoEditError as e:
                self._send(400, {"error": e.to_dict()})
            except (KeyError, ValueError, TypeError) as e:
                self._send(400, {"error": {"code": "bad_request", "message": f"Ungültige Anfrage: {e}"}})
            except Exception as e:
                log.exception("request failed")
                self._send(500, {"error": {"code": "internal", "message": str(e),
                                           "detail": traceback.format_exc()[-2000:]}})

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_DELETE(self):
            self._dispatch("DELETE")
    return H


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="AutoEdit AI backend")
    ap.add_argument("--port", type=int, default=int(os.environ.get("AUTOEDIT_PORT", 47615)))
    ap.add_argument("--token", default=os.environ.get("AUTOEDIT_TOKEN", ""))
    ap.add_argument("--parent-pid", type=int, default=0,
                    help="beenden, sobald dieser Prozess (das Plugin) nicht mehr läuft")
    args = ap.parse_args(argv)
    logdir = data_dir() / "logs"
    logdir.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.FileHandler(logdir / "backend.log", encoding="utf-8"),
                                  logging.StreamHandler()])
    gpu.register_cuda_dlls()
    app = App()
    class _Server(ThreadingHTTPServer):
        # Windows' SO_REUSEADDR lets a second process bind a port that is still in use, so a
        # left-over backend could silently answer instead of this one. Fail loudly instead.
        allow_reuse_address = os.name != "nt"
    try:
        srv = _Server(("127.0.0.1", args.port), make_handler(app, args.token))
    except OSError as e:
        log.error("Port %d belegt: %s", args.port, e)
        print(f"AUTOEDIT_PORT_IN_USE {args.port}", flush=True)
        raise SystemExit(3)
    if args.parent_pid:
        def _watch_parent():
            # polling instead of a blocking stdin read: on Windows a pending synchronous read on an
            # inherited pipe can stall other handle operations (subprocess start) in this process
            while _pid_alive(args.parent_pid):
                time.sleep(2.0)
            log.info("Plugin beendet – Backend wird geschlossen.")
            os._exit(0)
        threading.Thread(target=_watch_parent, name="parent-watch", daemon=True).start()
    log.info("AutoEdit AI backend %s on 127.0.0.1:%d", VERSION, args.port)
    print(f"AUTOEDIT_READY {args.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
