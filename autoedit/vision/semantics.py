"""Content understanding ("what happens in the shot").

Primary: zero-shot CLIP (``transformers``) on the GPU, if installed and the
model is available locally (installer downloads it). Fallback: a transparent
rule-based description built from motion, faces, sky and line features.
Both produce German descriptions and English tags used by the planner.
"""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np

log = logging.getLogger(__name__)

# (tag, english CLIP prompt, german description fragment)
CONCEPTS = [
    ("drone", "an aerial drone shot of a landscape", "Luftaufnahme"),
    ("landscape", "a wide landscape with mountains, sea or nature", "Landschaft"),
    ("coast", "a coastline with ocean waves and cliffs", "Küste mit Meer"),
    ("mountains", "mountains and valleys", "Berge"),
    ("city", "a city with buildings and streets", "Stadt"),
    ("building", "a building or architecture", "Gebäude"),
    ("car", "a car driving on a road", "fahrendes Auto"),
    ("sports_car", "a sports car", "Sportwagen"),
    ("person_walking", "a person walking", "gehende Person"),
    ("talking", "a person talking to the camera", "Person spricht in die Kamera"),
    ("interview", "an interview with a person sitting", "Interview"),
    ("product", "a person presenting a product in their hands", "Produktvorstellung"),
    ("food", "food on a table", "Essen"),
    ("crowd", "a crowd of people at an event", "Menschenmenge / Event"),
    ("water", "water, a lake or river", "Wasser"),
    ("forest", "a forest with trees", "Wald"),
    ("sunset", "a sunset or golden hour sky", "Sonnenuntergang"),
    ("night", "a scene at night with lights", "Nachtaufnahme"),
    ("detail", "a close-up detail shot of an object", "Detailaufnahme"),
    ("action", "fast action sport", "Action / Sport"),
]


class SemanticModel:
    """Lazy CLIP wrapper. ``available`` is False when not installed."""

    def __init__(self, device: str = "auto", model_name: str = "openai/clip-vit-base-patch32"):
        self.model_name = model_name
        self.device = device
        self._model = None
        self._proc = None
        self._text = None
        self.available = False
        self.error = ""
        try:
            import torch  # noqa: F401
            import transformers  # noqa: F401
            self.available = True
        except ImportError as e:
            self.error = f"CLIP nicht installiert ({e.name}); regelbasierte Beschreibung aktiv."

    def _load(self):
        if self._model is not None:
            return
        import torch
        from transformers import CLIPModel, CLIPProcessor
        dev = "cuda" if (self.device in ("auto", "cuda") and torch.cuda.is_available()) else "cpu"
        try:
            self._model = CLIPModel.from_pretrained(self.model_name, local_files_only=True).to(dev).eval()
            self._proc = CLIPProcessor.from_pretrained(self.model_name, local_files_only=True)
        except Exception as e:  # model not downloaded
            self.available = False
            self.error = f"CLIP-Modell nicht lokal vorhanden: {e}"
            raise
        if dev == "cuda":
            self._model = self._model.half()
        self.device = dev
        with torch.no_grad():
            t = self._proc(text=[c[1] for c in CONCEPTS], return_tensors="pt", padding=True).to(dev)
            emb = self._model.get_text_features(**t)
            self._text = emb / emb.norm(dim=-1, keepdim=True)

    def classify(self, frames_rgb: list[np.ndarray]) -> dict[str, float]:
        """Mean concept probabilities over a few keyframes of a shot."""
        import torch
        self._load()
        with torch.no_grad():
            inp = self._proc(images=frames_rgb, return_tensors="pt").to(self.device)
            if self.device == "cuda":
                inp["pixel_values"] = inp["pixel_values"].half()
            img = self._model.get_image_features(**inp)
            img = img / img.norm(dim=-1, keepdim=True)
            probs = (100.0 * img @ self._text.T).softmax(dim=-1).float().mean(0).cpu().numpy()
        return {c[0]: float(p) for c, p in zip(CONCEPTS, probs)}


_MOVE_DE = {
    "forward": "fliegt vorwärts", "backward": "fliegt rückwärts", "ascend": "steigt auf", "descend": "sinkt ab",
    "orbit": "kreist um ein Motiv", "reveal": "enthüllt die Szene (Reveal)", "top_down": "Draufsicht (Top-Down)",
    "lateral": "seitliche Fahrt", "flyover": "Überflug", "follow": "verfolgt ein Motiv", "hover": "schwebt ruhig",
}
_KIND_DE = {
    "static": "statische Kamera", "pan_left": "Schwenk nach links", "pan_right": "Schwenk nach rechts",
    "tilt_up": "Neigung nach oben", "tilt_down": "Neigung nach unten", "push_in": "Kamera fährt heran",
    "pull_out": "Kamera fährt zurück", "orbit_left": "Kreisfahrt", "orbit_right": "Kreisfahrt",
    "handheld": "Handkamera",
}


def describe(shot_type: str, tags: dict[str, float] | None, motion_kind: str, drone_move: str,
             faces: int, persons: int, speaking: bool) -> tuple[str, list[str]]:
    """Return a German one-line description and a tag list."""
    tag_list: list[str] = []
    parts: list[str] = []
    if tags:
        top = sorted(tags.items(), key=lambda kv: -kv[1])[:3]
        tag_list = [t for t, p in top if p > 0.12]
        de = {c[0]: c[2] for c in CONCEPTS}
        if tag_list:
            parts.append(", ".join(de[t] for t in tag_list))
    if drone_move:
        parts.insert(0, f"Drohne {_MOVE_DE.get(drone_move, drone_move)}")
        tag_list.append("drone")
    elif motion_kind:
        parts.append(_KIND_DE.get(motion_kind, motion_kind))
    if faces:
        parts.append(("Person spricht in die Kamera" if speaking else f"{faces} Gesicht(er) sichtbar"))
        if speaking:
            tag_list.append("talking")
    elif persons:
        parts.append(f"{persons} Person(en) im Bild")
    if not parts:
        parts.append({"landscape": "Landschaftsaufnahme", "city": "Stadtaufnahme", "detail": "Detailaufnahme",
                      "action": "Actionszene"}.get(shot_type, "Allgemeine Aufnahme"))
    tag_list.append(shot_type)
    return "; ".join(dict.fromkeys(parts)), sorted(set(tag_list))


_shared: Optional[SemanticModel] = None


def get_model(setting: str = "auto") -> Optional[SemanticModel]:
    global _shared
    if setting == "off":
        return None
    if _shared is None:
        _shared = SemanticModel()
    return _shared if _shared.available else None
