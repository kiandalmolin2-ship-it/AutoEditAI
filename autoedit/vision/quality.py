"""Per-frame image quality metrics (OpenCV, CPU, analysis resolution)."""
from __future__ import annotations

import cv2
import numpy as np


def sharpness(gray: np.ndarray) -> float:
    """Variance of Laplacian, mapped to 0..1 (resolution normalised)."""
    lap = cv2.Laplacian(gray, cv2.CV_32F)
    v = float(lap.var())
    # empirical mapping at ~384 px width: <25 blurry, >400 crisp
    return float(np.clip(np.log1p(v) / np.log1p(600.0), 0.0, 1.0))


def center_periphery_sharpness(gray: np.ndarray) -> tuple[float, float]:
    h, w = gray.shape
    lap = np.abs(cv2.Laplacian(gray, cv2.CV_32F))
    c = lap[h // 4: 3 * h // 4, w // 4: 3 * w // 4].mean()
    mask = np.ones_like(lap, bool)
    mask[h // 4: 3 * h // 4, w // 4: 3 * w // 4] = False
    return float(c), float(lap[mask].mean())


def exposure(gray: np.ndarray) -> dict:
    g = gray.astype(np.float32) / 255.0
    mean = float(g.mean())
    hi = float((gray >= 250).mean())
    lo = float((gray <= 5).mean())
    p5, p95 = np.percentile(g, [5, 95])
    contrast = float(p95 - p5)
    # 1 for mid-grey-ish exposure with little clipping
    score = 1.0 - min(1.0, abs(mean - 0.45) * 1.6) - min(0.6, hi * 4) - min(0.6, lo * 3)
    if contrast < 0.15:
        score -= 0.3
    return {"brightness": mean, "clipped_highlights": hi, "crushed_shadows": lo, "contrast": contrast,
            "exposure": float(np.clip(score, 0, 1))}


def color_stats(bgr: np.ndarray) -> dict:
    b, g, r = [c.astype(np.float32) for c in cv2.split(bgr)]
    rg = r - g
    yb = 0.5 * (r + g) - b
    colorfulness = float(np.sqrt(rg.std() ** 2 + yb.std() ** 2) + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2))
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    sat = float(hsv[..., 1].mean() / 255.0)
    temp = float((r.mean() - b.mean()) / 255.0)
    return {"colorfulness": float(np.clip(colorfulness / 110.0, 0, 1)), "saturation": sat, "color_temp_bias": temp}


def composition(gray: np.ndarray) -> float:
    """Rule-of-thirds / balance score from a cheap saliency map (spectral residual)."""
    small = cv2.resize(gray, (64, 64)).astype(np.float32)
    f = np.fft.fft2(small)
    log_amp = np.log(np.abs(f) + 1e-6)
    phase = np.angle(f)
    resid = log_amp - cv2.blur(log_amp, (3, 3))
    sal = np.abs(np.fft.ifft2(np.exp(resid + 1j * phase))) ** 2
    sal = cv2.GaussianBlur(sal.astype(np.float32), (9, 9), 2.5)
    sal /= sal.sum() + 1e-9
    ys, xs = np.mgrid[0:64, 0:64] / 63.0
    cx, cy = float((sal * xs).sum()), float((sal * ys).sum())
    thirds = [(1 / 3, 1 / 3), (2 / 3, 1 / 3), (1 / 3, 2 / 3), (2 / 3, 2 / 3), (0.5, 0.5)]
    d = min(np.hypot(cx - x, cy - y) for x, y in thirds)
    spread = float(np.sqrt((sal * ((xs - cx) ** 2 + (ys - cy) ** 2)).sum()))
    score = 1.0 - min(1.0, d * 3.0) * 0.6 - abs(spread - 0.25) * 0.8
    return float(np.clip(score, 0, 1))


def sky_fraction(bgr: np.ndarray) -> float:
    """Fraction of the top third that looks like sky (bright, low texture, blue/white)."""
    h = bgr.shape[0] // 3
    top = bgr[:h]
    hsv = cv2.cvtColor(top, cv2.COLOR_BGR2HSV)
    blue = (hsv[..., 0] > 85) & (hsv[..., 0] < 135) & (hsv[..., 2] > 110)
    white = (hsv[..., 1] < 40) & (hsv[..., 2] > 170)
    gray = cv2.cvtColor(top, cv2.COLOR_BGR2GRAY)
    smooth = np.abs(cv2.Laplacian(gray, cv2.CV_32F)) < 8
    return float(((blue | white) & smooth).mean())


def line_structure(gray: np.ndarray) -> float:
    """Amount of straight vertical/horizontal lines (architecture / city indicator) 0..1."""
    edges = cv2.Canny(gray, 80, 200)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=40, minLineLength=gray.shape[1] // 10, maxLineGap=4)
    if lines is None:
        return 0.0
    n = 0
    for x1, y1, x2, y2 in lines[:, 0]:
        ang = abs(np.degrees(np.arctan2(y2 - y1, x2 - x1))) % 180
        if ang < 8 or ang > 172 or 82 < ang < 98:
            n += 1
    return float(np.clip(n / 60.0, 0, 1))


def dhash(gray: np.ndarray, size: int = 8) -> str:
    small = cv2.resize(gray, (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return "".join("1" if b else "0" for b in bits)


def hamming(a: str, b: str) -> int:
    return sum(x != y for x, y in zip(a, b)) + abs(len(a) - len(b))


def hsv_hist(bgr: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [16, 8, 8], [0, 180, 0, 256, 0, 256])
    return cv2.normalize(hist, hist).flatten()
