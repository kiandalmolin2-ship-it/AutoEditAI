"""End-to-end workflows (Test A-E of the spec) with progress reporting.

analyse -> decide -> (transcribe) -> music -> plan -> render assets -> Resolve timeline
All generated files go to <data>/jobs/<job-id>/; sources are never written.
"""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .audio import library as lib
from .audio import post
from .audio.music import analyze_music
from .audio.speech import speech_intervals, transcribe_cached, load_manual
from .audio.diarize import assign_speakers
from .config import ProfileStore, Settings, data_dir
from .edit.interview import plan_interview
from .edit.montage import plan_montage
from .edit.reels import plan_reels_from_speech, plan_reels_montage
from .edit.youtube import plan_youtube
from .errors import AutoEditError, MusicNotFound
from .media.cache import Cache
from .media.probe import VIDEO_EXT, AUDIO_EXT, probe, set_still_duration
from .models import EditPlan, MusicAnalysis, PlanClip, Transcript, VideoAnalysis
from .resolve.fcpxml import write_fcpxml, strip_private
from .text import instructions, subtitles as subs
from .text.caption_render import render_overlay
from .vision.analyzer import VideoAnalyzer

log = logging.getLogger(__name__)

Progress = Callable[[str, float, str], None]


@dataclass
class JobRequest:
    files: list[str]
    profile: str = "auto_cut"
    description: str = ""
    target_duration: float | None = None
    music: str | None = None           # path, "auto" or "none"
    clip_count: int | None = None
    dialect: str | None = None
    n_speakers: int | None = None
    build_timeline: bool = True
    overrides: dict = field(default_factory=dict)
    name: str = ""
    vocabulary: list[str] = field(default_factory=list)


@dataclass
class JobResult:
    id: str
    folder: str
    plans: list[dict] = field(default_factory=list)
    timelines: list[dict] = field(default_factory=list)
    music_candidates: list[dict] = field(default_factory=list)
    music_brief: dict = field(default_factory=dict)
    needs_music_confirmation: bool = False
    analyses: list[dict] = field(default_factory=list)
    transcripts: dict = field(default_factory=dict)
    music_analysis: dict | None = None
    warnings: list[str] = field(default_factory=list)
    files: dict = field(default_factory=dict)
    rules: dict = field(default_factory=dict)
    seconds: float = 0.0


class Pipeline:
    def __init__(self, settings: Settings | None = None, cache: Cache | None = None, resolve=None):
        self.settings = settings or Settings()
        set_still_duration(self.settings.get("still_duration", 5.0))
        self.cache = cache or Cache()
        self.profiles = ProfileStore()
        self.resolve = resolve
        self._analyzer: VideoAnalyzer | None = None

    @property
    def analyzer(self) -> VideoAnalyzer:
        if self._analyzer is None:
            self._analyzer = VideoAnalyzer(self.settings, self.cache)
        return self._analyzer

    # ------------------------------------------------------------------ steps
    def rules_for(self, req: JobRequest) -> dict:
        rules = self.profiles.get(req.profile)
        rules["subtitle_style"] = {**self.settings["subtitle_style"], **rules.get("subtitle_style", {})}
        if req.description:
            parsed = instructions.parse_with_llm(req.description, self.settings)
            rules = instructions.apply(rules, parsed)
        for k, v in (("target_duration", req.target_duration), ("clip_count", req.clip_count),
                     ("dialect", req.dialect)):
            if v is not None:
                rules[k] = v
        rules.update(req.overrides or {})
        if req.music == "none":
            rules["music"] = False
        return rules

    def analyze_videos(self, files: list[str], progress: Progress) -> list[VideoAnalysis]:
        vids = [f for f in files if Path(f).suffix.lower() in VIDEO_EXT or probe(f).has_video]
        out = []
        for i, f in enumerate(vids):
            def p(fr, msg, i=i):
                progress("analyse", (i + fr) / len(vids), f"{Path(f).name}: {msg}")
            a = self.analyzer.analyze(f, progress=p)
            if a.media.has_audio:
                iv = speech_intervals(f, self.cache)
                a.speech_ratio = round(sum(b - s for s, b in iv) / max(a.media.duration, 1e-6), 3)
            out.append(a)
            progress("analyse", (i + 1) / len(vids), f"{Path(f).name}: {len(a.shots)} Szenen")
        return out

    def transcribe(self, paths: list[str], rules: dict, progress: Progress, n_speakers=None,
                   vocabulary=None) -> dict[str, Transcript]:
        out = {}
        dialect = rules.get("dialect", "ch") or "de"
        for i, p in enumerate(paths):
            manual = load_manual(p, self.cache)
            if manual:
                out[p] = manual
                continue

            def cb(fr, msg, i=i):
                progress("transkription", (i + fr) / len(paths), f"{Path(p).name}: {msg}")
            tr = transcribe_cached(p, self.settings, self.cache, dialect=dialect, progress=cb, vocabulary=vocabulary)
            mode = self.settings.get("diarization", "auto")
            if mode != "off":
                progress("sprecher", (i + 0.5) / len(paths), "Sprechererkennung")
                tr = assign_speakers(tr, p, mode, self.settings.get("hf_token", ""), n_speakers)
            out[p] = tr
        return out

    def music_library(self, progress: Progress | None = None) -> list:
        paths = lib.scan_folders(self.settings.get("music_folders", []), self.settings.get("epidemic_folder", ""))
        extra = {}
        if self.resolve is not None:  # audio already in the Resolve media pool (e.g. Epidemic plugin imports)
            try:
                from .resolve.connection import project_summary
                for a in project_summary(self.resolve)["audios"]:
                    if a["path"] and os.path.exists(a["path"]):
                        paths.append(a["path"])
                        extra[a["path"]] = "resolve_pool"
            except AutoEditError:
                pass
        cb = (lambda fr, msg: progress("musik", fr, msg)) if progress else None
        return lib.build_library(sorted(set(paths)), self.cache, self.settings.get("epidemic_folder", ""), cb, extra)

    def choose_music(self, req: JobRequest, rules: dict, analyses: list[VideoAnalysis], result: JobResult,
                     progress: Progress) -> MusicAnalysis | None:
        if not rules.get("music", True):
            return None
        target = float(rules.get("target_duration") or sum(a.media.duration for a in analyses))
        result.music_brief = lib.search_brief(rules, analyses, target, req.description)
        if req.music and req.music not in ("auto", "none"):
            if not os.path.exists(req.music):
                raise MusicNotFound(f"Musikdatei nicht gefunden: {req.music}")
            progress("musik", 0.5, "Analysiere Musik")
            return analyze_music(req.music, self.cache)
        library = self.music_library(progress)
        if not library:
            result.needs_music_confirmation = True
            result.warnings.append("Keine lokale Musik gefunden. Suchbeschreibung für Epidemic Sound wurde erstellt – "
                                   "Track herunterladen/importieren und 'Musik neu einlesen' wählen.")
            return None
        ranked = lib.rank_tracks(library, rules, target, lib.video_energy(analyses), rules.get("music_mood"))
        result.music_candidates = [t.to_dict() for t in ranked[:8]]
        best = ranked[0]
        if best.score < 0.55:
            result.needs_music_confirmation = True
            result.warnings.append(f"Beste lokale Musik passt nur mässig ({best.score:.2f}). Vorschlag wird "
                                   "verwendet – bitte bestätigen oder Epidemic-Suche nutzen.")
        progress("musik", 1.0, f"Musik gewählt: {best.title} ({best.bpm:.0f} BPM)")
        return next(ma for tr, ma in library if tr.path == best.path)

    # ------------------------------------------------------------------ run
    def run(self, req: JobRequest, progress: Progress | None = None) -> JobResult:
        t0 = time.time()
        progress = progress or (lambda s, f, m: None)
        job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        folder = data_dir() / "jobs" / job_id
        folder.mkdir(parents=True, exist_ok=True)
        result = JobResult(id=job_id, folder=str(folder))
        rules = self.rules_for(req)
        result.rules = {k: v for k, v in rules.items() if not k.startswith("_")}
        files = [os.path.abspath(f) for f in req.files]
        for f in files:
            probe(f)  # raises MediaMissing / UnsupportedMedia early with a clear message
        video_files = [f for f in files if Path(f).suffix.lower() not in AUDIO_EXT]
        audio_files = [f for f in files if Path(f).suffix.lower() in AUDIO_EXT]
        if req.music in (None, "auto") and audio_files and rules["mode"] in ("montage", "drone", "reels"):
            req.music = audio_files[0]  # a selected audio file is the music for montages
            audio_files = audio_files[1:]
        analyses = self.analyze_videos(video_files, progress)
        result.analyses = [_summary(a) for a in analyses]
        fps_map = {a.media.path: a.media.fps for a in analyses}
        rules["_fps_map"] = fps_map
        mode = rules["mode"]
        name = req.name or rules.get("label", "AutoEdit")

        speech_srcs = [a.media.path for a in analyses if a.speech_ratio > 0.25] + audio_files
        need_tr = mode in ("interview", "youtube") or (mode == "reels" and speech_srcs and
                                                       rules.get("subtitles")) or \
            (rules.get("subtitles") and speech_srcs)
        transcripts: dict[str, Transcript] = {}
        if need_tr and speech_srcs:
            transcripts = self.transcribe(speech_srcs, rules, progress, req.n_speakers, req.vocabulary)
            result.transcripts = {k: v.to_dict() for k, v in transcripts.items()}
        music = self.choose_music(req, rules, analyses, result, progress)
        if music:
            result.music_analysis = music.to_dict()
        progress("planung", 0.2, "Erstelle Schnittplan")
        shots = [s for a in analyses for s in a.shots]
        plans: list[EditPlan] = []
        if mode in ("montage", "drone"):
            if mode == "drone" and not any(s.shot_type == "drone" for s in shots):
                result.warnings.append("Keine typischen Drohnenaufnahmen erkannt – Drohnenregeln trotzdem angewendet.")
            plans = [plan_montage(shots, music, rules, name=name)]
        elif mode == "interview":
            if not analyses or not transcripts:
                raise AutoEditError("Für den Interview-Modus wird ein Video mit Sprache benötigt.",
                                    "Datei mit Tonspur wählen.")
            main = max(analyses, key=lambda a: a.speech_ratio)
            extra = [a for a in analyses if a is not main]
            plan, _ = plan_interview(main, transcripts[main.media.path], rules, name=name, extra_cams=extra)
            if music and rules.get("music"):
                plan.clips.append(PlanClip(source=music.path, src_in=0, src_out=min(plan.duration, music.duration),
                                           record=0, track_type="audio", track=3, role="music", fade_in=1.0,
                                           fade_out=3.0))
                plan.music = music.path
            plans = [plan]
        elif mode == "youtube":
            plans = [plan_youtube(analyses, transcripts, music, rules, name=name)]
        elif mode == "reels":
            talk = [a for a in analyses if a.media.path in transcripts and len(transcripts[a.media.path].words) > 30]
            if talk:
                for a in talk:
                    plans += plan_reels_from_speech(a, transcripts[a.media.path], rules, music, base_name=name)
            else:
                plans = plan_reels_montage(shots, music, rules, base_name=name,
                                           src_aspect={a.media.path: a.media.aspect for a in analyses})
            # subtitles for montage reels with speech in the footage are not applicable (no transcript)
        if not plans or not any(p.clips for p in plans):
            raise AutoEditError("Es konnte kein Schnitt erstellt werden.",
                                "Mehr oder längeres Material wählen bzw. Qualitätsschwelle im Profil senken.")
        progress("assets", 0.0, "Erzeuge Audio und Untertitel")
        for i, plan in enumerate(plans):
            result.files[plan.name] = self.render_assets(plan, rules, folder / f"plan{i + 1}", transcripts)
            progress("assets", (i + 1) / len(plans), f"{plan.name} vorbereitet")
        result.plans = [p.to_dict() for p in plans]
        for p in plans:
            result.warnings += p.warnings
        if req.build_timeline and self.resolve is not None:
            from .resolve.builder import TimelineBuilder
            for i, plan in enumerate(plans):
                progress("timeline", i / len(plans), f"Erstelle Timeline {plan.name}")
                tb = TimelineBuilder(self.resolve, self.settings)
                files_i = result.files.get(plan.name, {})
                use_fcpxml = self._use_fcpxml(plan)
                info = tb.build(plan, backup=(i == 0) and self.settings.get("backup_before_edit", True),
                                fcpxml_path=files_i.get("fcpxml") if use_fcpxml else None)
                if files_i.get("srt") and plan.subtitles:
                    tb.add_subtitles(files_i["srt"], info["timeline"])
                info["warnings"] = tb.warnings
                result.timelines.append(info)
                result.warnings += tb.warnings
            progress("timeline", 1.0, "Timeline erstellt")
        elif req.build_timeline:
            result.warnings.append("Resolve nicht verbunden – Schnitt als FCPXML gespeichert (Datei > Importieren > "
                                   "Timeline) und kann später übertragen werden.")
        result.seconds = round(time.time() - t0, 1)
        (folder / "result.json").write_text(json.dumps(_jsonable(result.__dict__), ensure_ascii=False, indent=1),
                                            "utf-8")
        self.settings.add_recent({"name": name, "job": job_id, "profile": req.profile, "time": time.strftime(
            "%Y-%m-%d %H:%M"), "files": len(files)})
        return result

    def _use_fcpxml(self, plan: EditPlan) -> bool:
        mode = self.settings.get("timeline_builder", "auto")
        if mode == "fcpxml":
            return True
        if mode == "api":
            return False
        return any(c.speed != 1.0 or c.transition_in for c in plan.clips)

    # ------------------------------------------------------------------ assets
    def render_assets(self, plan: EditPlan, rules: dict, folder: Path, transcripts: dict[str, Transcript]) -> dict:
        folder.mkdir(parents=True, exist_ok=True)
        files: dict[str, str] = {}
        speech_clips = [c for c in plan.clips if c.role == "speech"]
        # 1. speech enhancement (full-length, same timing -> clips keep their src times)
        if speech_clips and rules.get("mode") in ("interview", "youtube", "reels"):
            for src in {c.source for c in speech_clips}:
                out = folder / f"{Path(src).stem}_sprache.wav"
                try:
                    post.enhance_speech(src, str(out), self.settings.get("speech_target_lufs", -16.0))
                    for c in speech_clips:
                        if c.source == src:
                            c.source = str(out)
                    files.setdefault("speech", str(out))
                except AutoEditError as e:
                    plan.warnings.append(f"Sprachoptimierung übersprungen: {e.message}")
        # 2. music bed with ducking under speech (timeline time)
        music_clips = [c for c in plan.clips if c.role == "music"]
        if music_clips:
            speech_tl = []
            for c in speech_clips or [c for c in plan.clips if c.with_audio]:
                src_iv = speech_intervals(c.source, self.cache) if os.path.exists(c.source) else []
                for a, b in src_iv:
                    a2, b2 = max(a, c.src_in), min(b, c.src_out)
                    if b2 > a2:
                        speech_tl.append((c.record + a2 - c.src_in, c.record + b2 - c.src_in))
            levels = self.settings.get("levels_db", {})
            segs = [(c.src_in, c.record, c.src_out - c.src_in) for c in music_clips]
            bed = folder / "musik_bett.wav"
            dur = plan.duration
            gain = levels.get("music", -8.0) if speech_tl else -1.0
            fade_out = max(c.fade_out for c in music_clips)
            post.render_music_bed(music_clips[0].source, str(bed), 0.0, dur, gain_db=gain + min(0, music_clips[0].
                                                                                             volume_db),
                                  fade_in=music_clips[0].fade_in, fade_out=max(fade_out, 1.0), speech=speech_tl,
                                  duck_db=self.settings.get("duck_db", -14.0), segments=segs)
            plan.clips = [c for c in plan.clips if c.role != "music"]
            plan.clips.append(PlanClip(source=str(bed), src_in=0.0, src_out=dur, record=0.0, track_type="audio",
                                       track=3, role="music", note=f"Musikbett (geduckt: {len(speech_tl)} Stellen)"))
            files["music_bed"] = str(bed)
        # 3. subtitles
        if plan.subtitles:
            srt = folder / "untertitel.srt"
            srt.write_text(subs.to_srt(plan.subtitles), "utf-8")
            files["srt"] = str(srt)
            style = {**rules.get("subtitle_style", {}), **plan.subtitle_style}
            if style.get("mode", rules.get("subtitle_mode")) in ("social", "dynamic") or \
                    rules.get("subtitle_mode") in ("social", "dynamic"):
                style["mode"] = rules.get("subtitle_mode", "social")
                ov = folder / "captions_overlay.mov"
                render_overlay(plan.subtitles, plan.duration, plan.width, plan.height, plan.fps, style, str(ov))
                plan.clips.append(PlanClip(source=str(ov), src_in=0.0, src_out=plan.duration, record=0.0, track=4,
                                           role="title", note="Dynamische Untertitel (Overlay)"))
                files["captions_overlay"] = str(ov)
        # 4. FCPXML (always - portable export & retime/transition transfer)
        media = {}
        for c in plan.clips:
            if c.source not in media:
                media[c.source] = probe(c.source)
        fx = folder / f"{_safe(plan.name)}.fcpxml"
        write_fcpxml(plan, media, str(fx))
        strip_private(str(fx))
        files["fcpxml"] = str(fx)
        (folder / "plan.json").write_text(json.dumps(plan.to_dict(), ensure_ascii=False, indent=1), "utf-8")
        files["plan"] = str(folder / "plan.json")
        return files


def _safe(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-_ " else "_" for c in s).strip() or "plan"


def _summary(a: VideoAnalysis) -> dict:
    return {"path": a.media.path, "duration": a.media.duration, "fps": a.media.fps, "width": a.media.width,
            "height": a.media.height, "speech_ratio": a.speech_ratio, "shots": [
                {"id": s.id, "start": s.start, "end": s.end, "type": s.shot_type, "framing": s.framing,
                 "motion": s.motion.kind, "drone": s.motion.drone_move, "score": s.score, "usable": s.usable,
                 "reject": s.reject_reason, "duplicate_of": s.duplicate_of, "description": s.description,
                 "faces": s.faces, "persons": s.persons, "issues": s.quality.issues} for s in a.shots]}


def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if hasattr(o, "to_dict"):
        return o.to_dict()
    return o
