"""Conservative colour-correction *suggestions* (never applied destructively).

Values are moderate offsets for the Resolve Color page (Primaries) and are
written to clip notes / the plan; when the user confirms, they can be applied
as a CDL via the documented ``TimelineItem.SetCDL`` call (non-destructive,
original files unchanged).
"""
from __future__ import annotations

from ..models import Shot


def suggest_color(s: Shot) -> dict:
    q = s.quality
    sug: dict = {}
    if q.brightness < 0.32:
        sug["exposure"] = round(min(0.6, (0.42 - q.brightness) * 2.5), 2)  # stops (approx)
    elif q.brightness > 0.65:
        sug["exposure"] = round(-min(0.6, (q.brightness - 0.55) * 2.5), 2)
    if q.contrast < 0.35:
        sug["contrast"] = round(min(1.2, 1.0 + (0.45 - q.contrast) * 0.8), 2)
    if q.saturation < 0.25:
        sug["saturation"] = round(min(1.25, 1.0 + (0.3 - q.saturation)), 2)
    elif q.saturation > 0.65:
        sug["saturation"] = round(max(0.85, 1.0 - (q.saturation - 0.6)), 2)
    if abs(q.color_temp_bias) > 0.06:
        sug["white_balance"] = "kühler" if q.color_temp_bias > 0 else "wärmer"
        sug["temp_shift"] = round(-q.color_temp_bias * 0.5, 3)
    if q.clipped_highlights > 0.03:
        sug["highlights"] = round(-min(0.5, q.clipped_highlights * 4), 2)
    if q.crushed_shadows > 0.05:
        sug["shadows"] = round(min(0.4, q.crushed_shadows * 3), 2)
    if s.shot_type == "drone" and q.contrast < 0.4:
        sug["dehaze_hint"] = "Leichter Dunst: Kontrast/Midtone-Detail moderat erhöhen"
    return sug


def to_cdl(sug: dict) -> dict:
    """Map a suggestion to an ASC-CDL dict accepted by TimelineItem.SetCDL()."""
    exp = 2 ** sug.get("exposure", 0.0)
    shift = sug.get("temp_shift", 0.0)
    slope = (exp * (1 + shift), exp, exp * (1 - shift))
    off = sug.get("shadows", 0.0) * 0.05
    power = 1.0 / sug.get("contrast", 1.0)
    return {"NodeIndex": "1", "Slope": " ".join(f"{v:.4f}" for v in slope),
            "Offset": f"{off:.4f} {off:.4f} {off:.4f}", "Power": f"{power:.4f} {power:.4f} {power:.4f}",
            "Saturation": f"{sug.get('saturation', 1.0):.4f}"}
