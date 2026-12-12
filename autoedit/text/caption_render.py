"""Dynamic / social captions rendered as a transparent overlay clip.

Why: the Resolve scripting API can create subtitle tracks (SRT import) but
cannot animate or style individual words. Styled captions with word
highlighting are therefore rendered here into a ProRes 4444 (alpha) clip,
placed on track V4 of the timeline. The editable SRT subtitle track is
created additionally, so the text stays correctable in Resolve.

Rendering is efficient: one PNG per visual *state* (cue x highlighted word),
assembled with FFmpeg's concat demuxer using exact durations.
"""
from __future__ import annotations

import os
import platform
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..media.probe import ffmpeg_bin, run
from ..models import SubtitleCue

FONT_CANDIDATES = {
    "Windows": [r"C:\Windows\Fonts\{name}.ttf", r"C:\Windows\Fonts\{name}bd.ttf", r"C:\Windows\Fonts\arialbd.ttf",
                r"C:\Windows\Fonts\arial.ttf"],
    "Darwin": ["/Library/Fonts/{name}.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"],
    "Linux": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"],
}


def find_font(name: str = "Arial") -> str | None:
    if name and os.path.isfile(name):
        return name
    for pat in FONT_CANDIDATES.get(platform.system(), []) + FONT_CANDIDATES["Linux"]:
        p = pat.format(name=name.lower())
        if os.path.isfile(p):
            return p
    return None


def _rgba(hex_str: str, default=(255, 255, 255, 255)) -> tuple:
    h = (hex_str or "").lstrip("#")
    try:
        if len(h) == 6:
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (255,)
        if len(h) == 8:
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4, 6))
    except ValueError:
        pass
    return default


def _wrap(words: list[str], font, max_w: int, draw) -> list[list[int]]:
    lines, cur = [], []
    for i, w in enumerate(words):
        test = " ".join(words[j] for j in cur + [i])
        if cur and draw.textlength(test, font=font) > max_w:
            lines.append(cur)
            cur = []
        cur.append(i)
    if cur:
        lines.append(cur)
    return lines


def draw_state(size: tuple[int, int], words: list[str], active: int | None, style: dict) -> Image.Image:
    W, H = size
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font_px = max(12, int(H * float(style.get("size", 0.06)) * (0.75 if W > H else 1.0)))
    font_path = find_font(style.get("font", "Arial"))
    font = ImageFont.truetype(font_path, font_px) if font_path else ImageFont.load_default()
    max_w = int(W * 0.84)
    lines = _wrap(words, font, max_w, d)
    line_h = int(font_px * 1.25)
    block_h = line_h * len(lines)
    pos = style.get("position", "bottom")
    y0 = {"top": int(H * 0.12), "center": (H - block_h) // 2}.get(pos, int(H * (0.72 if H > W else 0.82)) - block_h)
    fg, hl = _rgba(style.get("color", "#FFFFFF")), _rgba(style.get("highlight", "#FFD400"))
    bg = _rgba(style.get("background", "#000000A0"), (0, 0, 0, 160))
    stroke = max(2, font_px // 14)
    pop = style.get("animation") == "pop"
    big = ImageFont.truetype(font_path, int(font_px * 1.18)) if (pop and font_path) else font
    for li, idxs in enumerate(lines):
        text = " ".join(words[i] for i in idxs)
        tw = d.textlength(text, font=font)
        x = (W - tw) / 2
        y = y0 + li * line_h
        if bg[3] > 0:
            pad = font_px * 0.25
            d.rounded_rectangle([x - pad, y - pad * 0.4, x + tw + pad, y + line_h - pad * 0.2], radius=int(pad),
                                fill=bg)
        for i in idxs:
            w = words[i]
            is_active = active is not None and i == active
            col = hl if is_active else fg
            if is_active and pop:
                # "pop": the spoken word is drawn ~18 % larger, centred on its normal slot
                ww, wb = d.textlength(w, font=font), d.textlength(w, font=big)
                dy = (big.size - font.size) * 0.55 if hasattr(big, "size") else 0
                d.text((x - (wb - ww) / 2, y - dy), w, font=big, fill=col, stroke_width=stroke,
                       stroke_fill=(0, 0, 0, 255))
            else:
                d.text((x, y), w, font=font, fill=col, stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
            x += d.textlength(w + " ", font=font)
    return img


def render_overlay(cues: list[SubtitleCue], duration: float, width: int, height: int, fps: float, style: dict,
                   out: str) -> str:
    """Render captions to a ProRes 4444 .mov with alpha covering [0, duration]."""
    highlight = style.get("mode", "classic") in ("social", "dynamic") or style.get("animation") in ("highlight", "pop")
    tmp = Path(tempfile.mkdtemp(prefix="autoedit_caps_"))
    blank = tmp / "blank.png"
    Image.new("RGBA", (width, height), (0, 0, 0, 0)).save(blank)
    states: list[tuple[Path, float]] = []
    t = 0.0
    n = 0
    for c in sorted(cues, key=lambda c: c.start):
        if c.start > t:
            states.append((blank, c.start - t))
            t = c.start
        words = [w.text for w in c.words] if c.words else c.text.replace("\n", " ").split()
        if highlight and c.words:
            bounds = [max(c.start, w.start) for w in c.words] + [c.end]
            for i in range(len(c.words)):
                a, b = (c.start if i == 0 else bounds[i]), bounds[i + 1]
                if b <= a:
                    continue
                p = tmp / f"s{n:05d}.png"
                draw_state((width, height), words, i, style).save(p)
                n += 1
                states.append((p, b - a))
        else:
            p = tmp / f"s{n:05d}.png"
            draw_state((width, height), words, None, style).save(p)
            n += 1
            states.append((p, c.end - c.start))
        t = c.end
    if duration > t:
        states.append((blank, duration - t))
    lst = tmp / "list.txt"
    with open(lst, "w", encoding="utf-8") as f:
        for p, d in states:
            f.write(f"file '{p.as_posix()}'\nduration {max(d, 1 / fps):.4f}\n")
        f.write(f"file '{states[-1][0].as_posix()}'\n")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    run([ffmpeg_bin(), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf",
         f"fps={fps},format=yuva444p10le", "-t", f"{duration:.3f}", "-c:v", "prores_ks", "-profile:v", "4444",
         "-pix_fmt", "yuva444p10le", "-vendor", "apl0", out])
    for p in tmp.iterdir():
        p.unlink()
    tmp.rmdir()
    return out
