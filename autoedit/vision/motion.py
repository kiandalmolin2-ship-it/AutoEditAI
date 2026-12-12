"""Camera / drone motion estimation.

Between two consecutive analysis frames we track corner features with
pyramidal Lucas-Kanade and fit a similarity transform (RANSAC). This yields
translation (tx, ty), scale (zoom / dolly) and rotation of the *camera*.
Residuals of inliers give subject motion; tracking the centre vs. border
separately distinguishes an orbit (subject stays centred, background slides)
from a lateral move.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from ..models import MotionInfo


@dataclass
class FrameMotion:
    tx: float = 0.0  # px per sample, +x = content moves right
    ty: float = 0.0
    scale: float = 0.0  # log scale per sample, + = content grows (push in / forward)
    rot: float = 0.0  # radians per sample
    residual: float = 0.0  # median inlier residual (subject motion)
    center_tx: float = 0.0
    border_tx: float = 0.0
    valid: bool = False


_LK = dict(winSize=(21, 21), maxLevel=3, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03))


def frame_motion(prev: np.ndarray, cur: np.ndarray) -> FrameMotion:
    pts = cv2.goodFeaturesToTrack(prev, maxCorners=300, qualityLevel=0.01, minDistance=7, blockSize=7)
    if pts is None or len(pts) < 12:
        return FrameMotion()
    nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, cur, pts, None, **_LK)
    if nxt is None:
        return FrameMotion()
    good = st.ravel() == 1
    p0, p1 = pts[good].reshape(-1, 2), nxt[good].reshape(-1, 2)
    if len(p0) < 10:
        return FrameMotion()
    m, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if m is None:
        return FrameMotion()
    a, b = m[0, 0], m[1, 0]
    scale = float(np.log(max(np.hypot(a, b), 1e-6)))
    rot = float(np.arctan2(b, a))
    h, w = prev.shape
    # transform translation is about origin; convert to translation of the frame centre
    cx, cy = w / 2, h / 2
    ccx = m[0, 0] * cx + m[0, 1] * cy + m[0, 2]
    ccy = m[1, 0] * cx + m[1, 1] * cy + m[1, 2]
    tx, ty = float(ccx - cx), float(ccy - cy)
    inl = inl.ravel().astype(bool) if inl is not None else np.ones(len(p0), bool)
    pred = (m[:, :2] @ p0.T).T + m[:, 2]
    resid = np.linalg.norm(p1 - pred, axis=1)
    flow = p1 - p0
    central = (np.abs(p0[:, 0] - cx) < w * 0.2) & (np.abs(p0[:, 1] - cy) < h * 0.25)
    border = (np.abs(p0[:, 0] - cx) > w * 0.35)
    ctx = float(np.median(flow[central, 0])) if central.sum() >= 3 else tx
    btx = float(np.median(flow[border, 0])) if border.sum() >= 3 else tx
    return FrameMotion(tx, ty, scale, rot, float(np.median(resid[~inl])) if (~inl).sum() > 3 else float(np.median(resid)),
                       ctx, btx, True)


def _smooth(x: np.ndarray, k: int = 5) -> np.ndarray:
    if len(x) < k:
        return x.copy()
    pad = np.pad(x, (k // 2, k // 2), mode="edge")
    return np.convolve(pad, np.ones(k) / k, mode="valid")


def summarize(motions: list[FrameMotion], times: list[float], width: int, sample_fps: float,
              aerial_hint: float = 0.0, top_down_hint: bool = False) -> MotionInfo:
    """Turn a per-sample motion series into a classified MotionInfo."""
    valid = [m for m in motions if m.valid]
    if len(valid) < 2:
        return MotionInfo(kind="static", smoothness=1.0, curve=[0.0] * len(motions),
                          move_start=times[0] if times else 0.0, move_end=times[-1] if times else 0.0)
    # Featureless frames (sky, water, black) give no tracking result: fill them by
    # interpolation from valid neighbours instead of treating them as "no motion".
    ok = np.array([m.valid for m in motions])
    idx = np.arange(len(motions))

    def series(attr):
        v = np.array([getattr(m, attr) for m in motions], float)
        return np.interp(idx, idx[ok], v[ok]) if ok.any() else v
    if not ok.all():
        filled = []
        cols = {a: series(a) for a in ("tx", "ty", "scale", "rot", "residual", "center_tx", "border_tx")}
        for i in range(len(motions)):
            filled.append(FrameMotion(**{a: float(cols[a][i]) for a in cols}, valid=bool(ok[i])))
        motions = filled
    tx = np.array([m.tx for m in motions]) / width * 100  # % of width per sample
    ty = np.array([m.ty for m in motions]) / width * 100
    sc = np.array([m.scale for m in motions]) * 100
    rot = np.degrees(np.array([m.rot for m in motions]))
    res = np.array([m.residual for m in motions]) / width * 100
    ctx = np.array([m.center_tx for m in motions]) / width * 100
    btx = np.array([m.border_tx for m in motions]) / width * 100

    stx, sty, ssc = _smooth(tx), _smooth(ty), _smooth(sc)
    jitter = np.sqrt((tx - stx) ** 2 + (ty - sty) ** 2)
    mag = np.sqrt(stx ** 2 + sty ** 2 + (ssc * 2) ** 2)
    per_sec = sample_fps  # conversion factor sample -> second
    shake = float(np.clip(np.median(jitter) * per_sec / 6.0, 0, 1))
    smoothness = float(np.clip(1.0 - shake * 1.3, 0, 1))
    mean_mag = float(np.mean(mag))

    mtx, mty, msc, mrot = float(np.mean(stx)), float(np.mean(sty)), float(np.mean(ssc)), float(np.mean(rot))
    consistency_x = abs(mtx) / (np.mean(np.abs(stx)) + 1e-6)
    kind = "static"
    if mean_mag * per_sec > 0.8:
        comps = {"x": abs(mtx), "y": abs(mty), "s": abs(msc) * 2.0}
        dom = max(comps, key=comps.get)  # type: ignore[arg-type]
        if dom == "s":
            kind = "push_in" if msc > 0 else "pull_out"
        elif dom == "x":
            # content moves left => camera pans/moves right
            orbit = (abs(np.mean(ctx)) < 0.4 * abs(np.mean(btx))) and consistency_x > 0.6
            if orbit:
                kind = "orbit_right" if mtx < 0 else "orbit_left"
            else:
                kind = "pan_right" if mtx < 0 else "pan_left"
        else:
            kind = "tilt_up" if mty > 0 else "tilt_down"
        if shake > 0.45 and consistency_x < 0.5:
            kind = "handheld"
    elif shake > 0.35:
        kind = "handheld"

    drone = ""
    if aerial_hint >= 0.5 and kind != "handheld":
        drone = {"push_in": "forward", "pull_out": "backward", "tilt_up": "ascend", "tilt_down": "descend",
                 "orbit_left": "orbit", "orbit_right": "orbit", "pan_left": "lateral", "pan_right": "lateral",
                 "static": "hover"}.get(kind, "flyover")
        if top_down_hint:
            drone = "top_down"
        elif kind in ("push_in",) and mean_mag * per_sec > 3.0:
            drone = "flyover"
        if abs(mrot) * per_sec > 3.0 and top_down_hint:
            drone = "top_down"

    # movement window: where smoothed magnitude exceeds 35 % of its peak
    if mag.max() > 0:
        active = np.where(mag >= 0.35 * mag.max())[0]
        s_i, e_i = int(active[0]), int(active[-1])
    else:
        s_i, e_i = 0, len(times) - 1
    subj = float(np.clip(np.median(res) * per_sec / 4.0, 0, 1))
    return MotionInfo(kind=kind, drone_move=drone, magnitude=round(mean_mag * per_sec, 3),
                      smoothness=round(smoothness, 3), shake=round(shake, 3), subject_motion=round(subj, 3),
                      move_start=float(times[s_i]), move_end=float(times[min(e_i, len(times) - 1)]),
                      curve=[round(float(v * per_sec), 3) for v in mag])
