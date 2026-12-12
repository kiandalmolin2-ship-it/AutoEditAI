"""Face / person detection and speaking-face estimation.

Uses OpenCV YuNet (DNN, much more accurate) when its ONNX model is installed in
the models directory, otherwise the Haar cascade shipped with OpenCV. Faces
are only *detected and tracked*, never identified: no biometric templates are
created or stored (privacy).
"""
from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

from ..config import data_dir

YUNET_NAME = "face_detection_yunet_2023mar.onnx"


class FaceDetector:
    def __init__(self, models_dir: Path | None = None):
        self.models_dir = models_dir or data_dir() / "models"
        self.yunet = None
        p = self.models_dir / YUNET_NAME
        if p.exists() and hasattr(cv2, "FaceDetectorYN"):
            try:
                self.yunet = cv2.FaceDetectorYN.create(str(p), "", (320, 320), 0.7, 0.3, 50)
            except cv2.error:
                self.yunet = None
        self.haar = None
        if self.yunet is None:
            path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
            self.haar = cv2.CascadeClassifier(path)
        self.hog = cv2.HOGDescriptor()
        self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

    @property
    def backend(self) -> str:
        return "yunet" if self.yunet is not None else "haar"

    def faces(self, bgr: np.ndarray) -> list[tuple[float, float, float, float]]:
        """Return normalised (cx, cy, w, h) boxes."""
        h, w = bgr.shape[:2]
        out = []
        if self.yunet is not None:
            self.yunet.setInputSize((w, h))
            _, dets = self.yunet.detect(bgr)
            if dets is not None:
                for d in dets:
                    x, y, bw, bh = d[:4]
                    out.append(((x + bw / 2) / w, (y + bh / 2) / h, bw / w, bh / h))
        else:
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            min_size = max(18, w // 25)
            for x, y, bw, bh in self.haar.detectMultiScale(gray, 1.15, 6, minSize=(min_size, min_size)):
                out.append(((x + bw / 2) / w, (y + bh / 2) / h, bw / w, bh / h))
        return out

    def persons(self, bgr: np.ndarray) -> list[tuple[float, float, float, float]]:
        h, w = bgr.shape[:2]
        rects, weights = self.hog.detectMultiScale(bgr, winStride=(8, 8), padding=(8, 8), scale=1.08)
        out = []
        for (x, y, bw, bh), wt in zip(rects, np.ravel(weights) if len(rects) else []):
            if wt > 0.6:
                out.append(((x + bw / 2) / w, (y + bh / 2) / h, bw / w, bh / h))
        return out


def mouth_activity(prev_gray: np.ndarray, gray: np.ndarray, box: tuple[float, float, float, float]) -> float:
    """Frame difference inside the lower third of a face box (lip movement proxy)."""
    h, w = gray.shape
    cx, cy, bw, bh = box
    x0, x1 = int((cx - bw * 0.3) * w), int((cx + bw * 0.3) * w)
    y0, y1 = int((cy + bh * 0.1) * h), int((cy + bh * 0.45) * h)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w, x1), min(h, y1)
    if x1 - x0 < 3 or y1 - y0 < 3:
        return 0.0
    a = prev_gray[y0:y1, x0:x1].astype(np.float32)
    b = gray[y0:y1, x0:x1].astype(np.float32)
    return float(np.clip(np.abs(a - b).mean() / 25.0, 0, 1))


def framing_from_faces(face_sizes: list[float]) -> str | None:
    if not face_sizes:
        return None
    s = float(np.median(face_sizes))  # face height relative to frame height
    if s > 0.45:
        return "detail"
    if s > 0.25:
        return "close"
    if s > 0.10:
        return "medium"
    return "wide"
