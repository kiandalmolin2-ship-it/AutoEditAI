"""Music analysis, VAD, speech handling, diarisation and audio post-production."""
import numpy as np
import pytest
import soundfile as sf

from autoedit.audio import post
from autoedit.audio.diarize import diarize_local
from autoedit.audio.music import analyze_music
from autoedit.audio.speech import Transcriber, make_word, vad
from autoedit.errors import AudioCorrupt
from autoedit.media.probe import load_audio
from tests import media_gen as g


@pytest.mark.parametrize("bpm", [90, 120, 128])
def test_bpm_and_beat_phase(tmp_path, bpm):
    p = g.click_music(tmp_path / f"m{bpm}.wav", bpm=bpm, seconds=30, drop_at=None)
    ma = analyze_music(str(p), use_cache=False)
    assert abs(ma.bpm - bpm) / bpm < 0.02
    period = 60 / bpm
    # every detected beat within 50 ms of the true grid
    err = [min(abs(b - k * period) for k in range(int(30 / period) + 1)) for b in ma.beats[2:-2]]
    assert np.median(err) < 0.05
    # downbeats are every 4th beat and lie on bar starts (true bars start at 0)
    bar = 4 * period
    db_err = [min(abs(d - k * bar) for k in range(20)) for d in ma.downbeats[:5]]
    assert max(db_err) < 0.07


def test_drop_detection(media):
    ma = analyze_music(str(media["music120"]), use_cache=False)
    assert ma.drops, "drop not found"
    assert abs(ma.drops[0] - 16.0) < 2.0  # within one bar (2 s at 120 BPM)
    assert any(s.label in ("drop", "chorus") and s.start >= 12 for s in ma.sections)
    assert ma.sections[0].label == "intro"


def test_music_end_with_silence_tail(tmp_path):
    p = g.click_music(tmp_path / "x.wav", bpm=100, seconds=20, drop_at=None)
    y, sr = sf.read(str(p))
    sf.write(str(tmp_path / "tail.wav"), np.concatenate([y, np.zeros(sr * 6)]), sr)
    ma = analyze_music(str(tmp_path / "tail.wav"), use_cache=False)
    assert 19 <= ma.end_time <= 21.5 and ma.duration > 25


def test_corrupt_audio(tmp_path):
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"RIFF0000WAVEfmt garbage")
    with pytest.raises(AudioCorrupt):
        analyze_music(str(bad), use_cache=False)


def test_vad_against_ground_truth(tmp_path):
    truth = [(0.5, 2.5), (3.4, 6.0), (7.5, 8.4)]
    p = g.speech_like(tmp_path / "s.wav", truth, seconds=10)
    got = vad(load_audio(str(p)))
    assert len(got) == 3
    for (a, b), (c, d) in zip(truth, got):
        assert abs(a - c) < 0.15 and abs(b - d) < 0.2


def test_vad_with_background_noise(tmp_path):
    truth = [(1.0, 3.0), (4.5, 7.0)]
    p = g.speech_like(tmp_path / "n.wav", truth, seconds=9, noise=0.02)
    got = vad(load_audio(str(p)))
    assert len(got) == 2
    assert abs(got[1][0] - 4.5) < 0.25


def test_swiss_words_never_altered():
    for raw, p in [(" Jo,", 0.9), (" gönd", 0.8), (" lueged", 0.4), (" chönd", 0.95), (" äh", 0.7)]:
        w = make_word(raw, 1.0, 1.3, p)
        assert w.text == raw.strip()  # only whitespace trimmed
    assert make_word(" lueged", 0, 1, 0.4).uncertain
    assert "filler" in make_word(" äh", 0, 1, 0.9).flags


class _Seg:
    def __init__(self, s, e, words):
        self.start, self.end = s, e
        self.text = " " + " ".join(w.word.strip() for w in words)
        self.words, self.avg_logprob, self.no_speech_prob = words, -0.2, 0.01


class _W:
    def __init__(self, word, s, e, p):
        self.word, self.start, self.end, self.probability = word, s, e, p


class _Info:
    language, duration = "de", 5.0


class _FakeWhisper:
    """Records the decoding options; returns dialect words as a real model would."""
    def __init__(self):
        self.kwargs = None

    def transcribe(self, path, **kw):
        self.kwargs = kw
        words = [_W(" Jo,", 0.0, 0.3, 0.9), _W(" mir", 0.35, 0.5, 0.95), _W(" gönd", 0.5, 0.8, 0.8),
                 _W(" hüt", 0.8, 1.0, 0.9), _W(" zäme", 1.0, 1.3, 0.5), _W(" uf", 1.3, 1.4, 0.9),
                 _W(" Basel", 1.4, 1.9, 0.97)]
        return iter([_Seg(0.0, 1.9, words)]), _Info()


def test_transcriber_keeps_dialect_and_never_translates(tmp_path):
    pytest.importorskip("faster_whisper")
    t = Transcriber.__new__(Transcriber)
    t.model_name, t.device, t.compute_type, t.models_dir = "fake", "cpu", "int8", None
    t._model = _FakeWhisper()
    tr = t.transcribe("x.wav", language="de", dialect="basel", vocabulary=["Rhy"])
    kw = t._model.kwargs
    assert kw["task"] == "transcribe" and kw["word_timestamps"] is True
    assert "mir gönd hüt zäme uf Basel" in kw["initial_prompt"]  # dialect conditioning
    assert tr.segments[0].text == "Jo, mir gönd hüt zäme uf Basel"
    assert [w.text for w in tr.words] == ["Jo,", "mir", "gönd", "hüt", "zäme", "uf", "Basel"]
    assert [w.uncertain for w in tr.words].count(True) == 1  # "zäme" p=0.5


def test_local_diarisation_two_speakers(tmp_path):
    sr = 16000
    turns = [(0, 2.5, 0), (2.8, 5.0, 1), (5.3, 7.8, 0), (8.1, 10.5, 1), (10.8, 13.0, 0)]
    y = np.zeros(int(13.5 * sr), np.float32)
    for a, b, spk in turns:
        p = g.speech_like(tmp_path / "t.wav", [(0, b - a)], seconds=b - a + 0.01,
                          pitch=105 if spk == 0 else 230)
        seg, _ = sf.read(str(p))
        y[int(a * sr): int(a * sr) + len(seg)] = seg[: len(y) - int(a * sr)]
    sf.write(str(tmp_path / "two.wav"), y, sr)
    labels = diarize_local(str(tmp_path / "two.wav"), [(a, b) for a, b, _ in turns], n_speakers=2)
    truth = ["S1", "S2", "S1", "S2", "S1"]
    assert labels == truth


def test_music_bed_ducking_and_fades(tmp_path, media):
    out = tmp_path / "bed.wav"
    speech = [(4.0, 8.0)]
    post.render_music_bed(str(media["music90"]), str(out), 0, 12.0, gain_db=0.0, fade_in=1.0, fade_out=2.0,
                          speech=speech, duck_db=-14.0)
    y, sr = sf.read(str(out))
    assert abs(len(y) / sr - 12.0) < 0.01
    rms = lambda a, b: np.sqrt(np.mean(y[int(a * sr):int(b * sr)] ** 2))  # noqa: E731
    ratio_db = 20 * np.log10(rms(5, 7.5) / rms(1.5, 3.5))
    assert -17 < ratio_db < -10  # ~ -14 dB under speech
    assert rms(0, 0.05) < rms(1.5, 3.5) * 0.2  # fade in
    assert rms(11.9, 12.0) < rms(1.5, 3.5) * 0.2  # fade out


def test_speech_enhancement_loudness(tmp_path):
    p = g.speech_like(tmp_path / "quiet.wav", [(0.5, 4.5), (5.0, 9.0)], seconds=10, noise=0.004)
    out = post.enhance_speech(str(p), str(tmp_path / "enh.wav"), target_lufs=-16.0)
    lu = post.loudness(out)
    assert lu["input_i"] is not None and abs(lu["input_i"] + 16.0) < 1.5
    assert abs(sf.info(out).duration - 10.0) < 0.05  # timing preserved for clip references


def test_clipping_detection(tmp_path):
    t = np.arange(48000) / 48000
    y = np.clip(1.6 * np.sin(2 * np.pi * 220 * t), -1, 1).astype(np.float32)
    sf.write(str(tmp_path / "clip.wav"), y, 48000)
    assert post.clipping(str(tmp_path / "clip.wav"))["clipping"]
    sf.write(str(tmp_path / "ok.wav"), (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), 48000)
    assert not post.clipping(str(tmp_path / "ok.wav"))["clipping"]
