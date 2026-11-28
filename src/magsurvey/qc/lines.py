"""Survey-line geometry: grouping, along-line distance, azimuth, spacing, and
automatic segmentation of continuous tracks into lines."""

from __future__ import annotations

import numpy as np
import pandas as pd


def line_groups(line_ids) -> dict:
    """Map line id -> integer index array (records in file order)."""
    s = pd.Series(np.asarray(line_ids))
    return {k: v.to_numpy() for k, v in s.groupby(s, sort=False).groups.items()}


def along_line_distance(x, y, line_ids=None) -> np.ndarray:
    """Cumulative distance along each line, in record order (0 at line start)."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    out = np.zeros(x.size)
    groups = line_groups(line_ids) if line_ids is not None else {0: np.arange(x.size)}
    for idx in groups.values():
        dx = np.diff(x[idx])
        dy = np.diff(y[idx])
        step = np.hypot(dx, dy)
        step = np.where(np.isfinite(step), step, 0.0)
        out[idx] = np.concatenate([[0.0], np.cumsum(step)])
    return out


def step_distance(x, y, line_ids=None) -> np.ndarray:
    """Distance from the previous record on the same line (NaN for first records)."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    out = np.full(x.size, np.nan)
    groups = line_groups(line_ids) if line_ids is not None else {0: np.arange(x.size)}
    for idx in groups.values():
        if idx.size > 1:
            out[idx[1:]] = np.hypot(np.diff(x[idx]), np.diff(y[idx]))
    return out


def azimuth_of_points(x: np.ndarray, y: np.ndarray) -> float:
    """Principal-axis azimuth (degrees from north, 0–180) of a point cloud."""
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if x.size < 2:
        return float("nan")
    c = np.cov(np.vstack([x - x.mean(), y - y.mean()]))
    w, v = np.linalg.eigh(c)
    ve, vn = v[:, np.argmax(w)]
    return float(np.rad2deg(np.arctan2(ve, vn)) % 180.0)


def line_azimuths(x, y, line_ids) -> dict:
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    return {k: azimuth_of_points(x[i], y[i]) for k, i in line_groups(line_ids).items()}


def _angle_diff(a, b):
    """Smallest difference between two axial directions (0–90 degrees)."""
    d = abs((a - b) % 180.0)
    return min(d, 180.0 - d)


def dominant_azimuth(azimuths: dict, weights: dict | None = None) -> float:
    """Dominant axial direction by doubling-angle averaging (weights = line lengths)."""
    a = np.array([v for v in azimuths.values() if np.isfinite(v)])
    if a.size == 0:
        return float("nan")
    w = np.ones(a.size) if weights is None else np.array(
        [weights[k] for k, v in azimuths.items() if np.isfinite(v)], float)
    ang = np.deg2rad(2 * a)
    return float(np.rad2deg(np.arctan2((w * np.sin(ang)).sum(), (w * np.cos(ang)).sum())) / 2 % 180.0)


def classify_lines(x, y, line_ids, tolerance_deg: float = 30.0) -> dict:
    """Classify lines as 'line' (dominant direction) or 'tie' (roughly perpendicular).

    The dominant direction is weighted by the number of records per line, on the
    assumption that traverse lines outnumber tie lines. Lines whose direction is
    within ``tolerance_deg`` of neither class are labelled 'other'.
    """
    groups = line_groups(line_ids)
    az = line_azimuths(x, y, line_ids)
    dom = dominant_azimuth(az, {k: len(v) for k, v in groups.items()})
    out = {}
    for k, a in az.items():
        if not np.isfinite(a):
            out[k] = "other"
        elif _angle_diff(a, dom) <= tolerance_deg:
            out[k] = "line"
        elif _angle_diff(a, dom + 90) <= tolerance_deg:
            out[k] = "tie"
        else:
            out[k] = "other"
    return out


def estimate_line_spacing(x, y, line_ids, line_types: dict | None = None) -> float:
    """Median perpendicular spacing between adjacent traverse-line centroids."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    groups = line_groups(line_ids)
    types = line_types or classify_lines(x, y, line_ids)
    trav = [k for k in groups if types.get(k) == "line"]
    if len(trav) < 2:
        return float("nan")
    az = dominant_azimuth({k: azimuth_of_points(x[groups[k]], y[groups[k]]) for k in trav})
    a = np.deg2rad(az)
    perp = np.array([np.cos(a), -np.sin(a)])  # perpendicular to lines
    pos = np.sort([np.nanmean(x[groups[k]]) * perp[0] + np.nanmean(y[groups[k]]) * perp[1] for k in trav])
    gaps = np.diff(pos)
    gaps = gaps[gaps > 0]
    return float(np.median(gaps)) if gaps.size else float("nan")


def identify_lines(
    x, y, *, gap_factor: float = 5.0, turn_angle: float = 45.0, heading_window: int = 5,
    min_points: int = 10,
) -> np.ndarray:
    """Split a continuous track into straight survey lines.

    A new line starts where (a) the step distance exceeds ``gap_factor`` times the
    median step, or (b) the smoothed heading changes by more than ``turn_angle``.
    Segments shorter than ``min_points`` (typically turns) are labelled -1.
    This is a heuristic: always inspect the result on the survey map.
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    n = x.size
    if n < 3:
        return np.zeros(n, dtype=int)
    dx, dy = np.diff(x), np.diff(y)
    step = np.hypot(dx, dy)
    med = np.nanmedian(step[step > 0]) if np.any(step > 0) else 1.0
    heading = np.arctan2(dx, dy)
    # smooth heading via vector averaging
    k = max(1, heading_window)
    kern = np.ones(k) / k
    hs = np.arctan2(np.convolve(np.sin(heading), kern, "same"), np.convolve(np.cos(heading), kern, "same"))
    dh = np.abs(np.angle(np.exp(1j * (hs[1:] - hs[:-1]))))
    breaks = np.zeros(n, dtype=bool)
    breaks[1:] |= step > gap_factor * med
    breaks[2:] |= np.rad2deg(dh) > turn_angle
    labels = np.cumsum(breaks)
    out = labels.copy()
    for lab in np.unique(labels):
        if np.sum(labels == lab) < min_points:
            out[labels == lab] = -1
    # renumber kept lines consecutively from 1
    kept = [v for v in np.unique(out) if v >= 0]
    remap = {v: i + 1 for i, v in enumerate(kept)}
    return np.array([remap.get(v, -1) for v in out], dtype=int)
