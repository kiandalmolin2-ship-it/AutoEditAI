"""Shared data model of AutoEdit AI.

Every module communicates through these plain dataclasses. They are JSON
serialisable (``to_dict`` / ``from_dict``) so analyses can be cached on disk,
sent to the Electron UI and re-loaded without re-computing anything.
All times are in **seconds** (float) relative to the start of the source file
unless the field name says otherwise.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict, fields, is_dataclass
from typing import Any, Optional, get_type_hints, get_origin, get_args
import typing


def _from(cls, data):
    """Recursive dataclass construction from dicts (tolerates unknown keys)."""
    if data is None:
        return None
    if not is_dataclass(cls):
        return data
    hints = get_type_hints(cls)
    kwargs = {}
    names = {f.name for f in fields(cls)}
    for key, value in data.items():
        if key not in names:
            continue
        kwargs[key] = _convert(hints.get(key), value)
    return cls(**kwargs)


def _convert(tp, value):
    if value is None or tp is None:
        return value
    origin = get_origin(tp)
    if origin is typing.Union:
        args = [a for a in get_args(tp) if a is not type(None)]
        return _convert(args[0], value) if args else value
    if origin in (list, tuple):
        (inner,) = get_args(tp)[:1] or (None,)
        return [_convert(inner, v) for v in value]
    if origin is dict:
        args = get_args(tp)
        inner = args[1] if len(args) == 2 else None
        return {k: _convert(inner, v) for k, v in value.items()}
    if is_dataclass(tp):
        return _from(tp, value)
    return value


class Serializable:
    def to_dict(self) -> dict:
        return asdict(self)  # type: ignore[arg-type]

    @classmethod
    def from_dict(cls, data: dict):
        return _from(cls, data)


# --------------------------------------------------------------------------- media
@dataclass
class MediaInfo(Serializable):
    path: str
    duration: float
    has_video: bool
    has_audio: bool
    width: int = 0
    height: int = 0
    fps: float = 0.0
    codec: str = ""
    audio_channels: int = 0
    sample_rate: int = 0
    rotation: int = 0
    is_variable_fps: bool = False
    is_high_frame_rate: bool = False  # >= 48 fps -> slow motion capable
    size_bytes: int = 0
    is_image: bool = False  # still photo: duration = usable still length

    @property
    def aspect(self) -> float:
        return self.width / self.height if self.height else 0.0


# --------------------------------------------------------------------------- vision
@dataclass
class MotionInfo(Serializable):
    """Global (camera) motion of a shot estimated from optical flow."""
    kind: str = "static"  # static, pan_left, pan_right, tilt_up, tilt_down, push_in, pull_out, orbit_left, orbit_right, handheld
    drone_move: str = ""  # forward, backward, ascend, descend, orbit, reveal, top_down, lateral, flyover, follow
    magnitude: float = 0.0  # mean px/frame at analysis resolution
    smoothness: float = 1.0  # 0 = jittery, 1 = buttery smooth
    shake: float = 0.0  # 0..1
    subject_motion: float = 0.0  # residual (non-camera) motion 0..1
    move_start: float = 0.0  # where the dominant movement starts (abs. seconds)
    move_end: float = 0.0
    curve: list[float] = field(default_factory=list)  # motion magnitude per sample


@dataclass
class QualityInfo(Serializable):
    sharpness: float = 0.0  # 0..1
    exposure: float = 0.0  # 0..1 (1 = well exposed)
    clipped_highlights: float = 0.0  # fraction of pixels
    crushed_shadows: float = 0.0
    contrast: float = 0.0
    saturation: float = 0.0
    colorfulness: float = 0.0
    composition: float = 0.0  # 0..1 rule of thirds / balance
    brightness: float = 0.0  # mean luma 0..1
    color_temp_bias: float = 0.0  # >0 warm, <0 cool
    issues: list[str] = field(default_factory=list)


@dataclass
class FaceTrack(Serializable):
    time: float
    x: float  # normalised centre 0..1
    y: float
    w: float  # normalised width
    h: float
    speaking: float = 0.0  # mouth activity 0..1


@dataclass
class Shot(Serializable):
    """A continuous take inside a source file (between two scene cuts)."""
    id: str
    source: str
    start: float
    end: float
    motion: MotionInfo = field(default_factory=MotionInfo)
    quality: QualityInfo = field(default_factory=QualityInfo)
    framing: str = "medium"  # extreme_wide, wide, medium, close, detail
    faces: int = 0
    persons: int = 0
    face_track: list[FaceTrack] = field(default_factory=list)
    shot_type: str = "general"  # drone, landscape, action, talking_head, detail, people, city, vehicle, general
    description: str = ""
    tags: list[str] = field(default_factory=list)
    best_moment: float = 0.0  # abs. time of most interesting frame
    interest_curve: list[float] = field(default_factory=list)
    curve_times: list[float] = field(default_factory=list)
    phash: str = ""
    duplicate_of: str = ""
    score: float = 0.0  # overall 0..1
    score_detail: dict[str, float] = field(default_factory=dict)
    usable: bool = True
    reject_reason: str = ""

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class VideoAnalysis(Serializable):
    media: MediaInfo
    shots: list[Shot] = field(default_factory=list)
    analysis_version: int = 1
    speech_ratio: float = 0.0  # fraction of time with speech
    loudness_lufs: float = 0.0


# --------------------------------------------------------------------------- audio
@dataclass
class MusicSection(Serializable):
    start: float
    end: float
    label: str  # intro, build, drop, break, chorus, verse, outro
    energy: float  # 0..1 normalised
    tempo_feel: str = "normal"  # calm, normal, fast


@dataclass
class MusicAnalysis(Serializable):
    path: str
    duration: float
    bpm: float
    beats: list[float] = field(default_factory=list)
    downbeats: list[float] = field(default_factory=list)
    beat_strength: list[float] = field(default_factory=list)
    onsets: list[float] = field(default_factory=list)
    sections: list[MusicSection] = field(default_factory=list)
    drops: list[float] = field(default_factory=list)
    breaks: list[float] = field(default_factory=list)
    climax: float = 0.0
    energy_curve: list[float] = field(default_factory=list)
    energy_times: list[float] = field(default_factory=list)
    end_time: float = 0.0  # where the music really ends (before silence tail)
    mood: dict[str, float] = field(default_factory=dict)
    key: str = ""


@dataclass
class Word(Serializable):
    text: str
    start: float
    end: float
    probability: float = 1.0
    speaker: str = ""
    uncertain: bool = False
    flags: list[str] = field(default_factory=list)  # filler, repetition, false_start


@dataclass
class Segment(Serializable):
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    speaker: str = ""
    avg_logprob: float = 0.0
    no_speech_prob: float = 0.0


@dataclass
class Transcript(Serializable):
    source: str
    language: str
    segments: list[Segment] = field(default_factory=list)
    model: str = ""
    dialect: str = ""
    speakers: list[str] = field(default_factory=list)

    @property
    def words(self) -> list[Word]:
        return [w for s in self.segments for w in s.words]

    def text(self) -> str:
        return " ".join(s.text.strip() for s in self.segments)


# --------------------------------------------------------------------------- plan
@dataclass
class PlanClip(Serializable):
    """One clip in the target timeline."""
    source: str
    src_in: float  # seconds in the source
    src_out: float
    record: float  # seconds on the timeline (0 = timeline start)
    track_type: str = "video"  # video, audio
    track: int = 1
    speed: float = 1.0  # constant speed of this piece (1.0 = 100 %)
    with_audio: bool = False  # link source audio to audio track
    audio_track: int = 1
    volume_db: float = 0.0
    transition_in: str = ""  # cross_dissolve, dip_to_black, ''
    transition_in_dur: float = 0.0
    zoom: float = 1.0
    pan: float = 0.0  # normalised -1..1 (horizontal)
    tilt: float = 0.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    shot_id: str = ""
    role: str = ""  # main, broll, music, speech, sfx, title
    note: str = ""
    color: str = ""  # Resolve clip colour

    @property
    def timeline_duration(self) -> float:
        return (self.src_out - self.src_in) / max(self.speed, 1e-6)


@dataclass
class Marker(Serializable):
    time: float
    color: str = "Blue"
    name: str = ""
    note: str = ""
    duration: float = 0.0


@dataclass
class SubtitleCue(Serializable):
    start: float  # timeline seconds
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    speaker: str = ""


@dataclass
class EditPlan(Serializable):
    name: str
    profile: str
    width: int = 1920
    height: int = 1080
    fps: float = 25.0
    duration: float = 0.0
    clips: list[PlanClip] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    subtitles: list[SubtitleCue] = field(default_factory=list)
    track_names: dict[str, str] = field(default_factory=dict)  # "video1" -> "V1 Hauptvideo"
    color_suggestions: dict[str, dict] = field(default_factory=dict)  # shot id -> params
    music: Optional[str] = None
    music_query: str = ""
    warnings: list[str] = field(default_factory=list)
    log: list[str] = field(default_factory=list)  # human readable reasoning
    subtitle_style: dict[str, Any] = field(default_factory=dict)

    def clips_on(self, track_type: str, track: int) -> list[PlanClip]:
        return sorted((c for c in self.clips if c.track_type == track_type and c.track == track),
                      key=lambda c: c.record)
