r"""Quality-control checks. Every check **flags**; nothing is deleted.

Spike detection — median-of-3 residual (default)
------------------------------------------------
The residual from a running median of three (Tukey, 1977)

.. math::  r_i = v_i - \mathrm{median}(v_{i-1}, v_i, v_{i+1})

is exactly zero wherever the profile is monotonic — including steep flanks and
step-like edges of real anomalies — and non-zero only at local extrema. A
single-sample spike of amplitude A gives :math:`|r_i| \approx A`, whereas a peak
sampled by several readings gives a small residual. A record is flagged if
:math:`|r_i| > k\,\hat\sigma`, where :math:`\hat\sigma` is the line's white-noise
level estimated robustly from the fourth difference (below). Limitation: genuine
anomalies narrower than ~2 samples (undersampled sources, i.e. station spacing
larger than about half the source depth) are indistinguishable from spikes and
will be flagged — which is the honest outcome.

Spike detection — Hampel filter (option)
----------------------------------------
For each record, the median :math:`\tilde v` and the median absolute deviation
:math:`\mathrm{MAD}` of a moving window along the line are computed; the record
is flagged if :math:`|v_i - \tilde v_i| > k \cdot 1.4826 \cdot \mathrm{MAD}_i`
(1.4826·MAD estimates the standard deviation of Gaussian noise; Hampel, 1974;
Leys et al., 2013). It is robust to the spikes themselves but tends to flag the
first readings of sharp anomaly flanks within quiet windows.

Fourth difference
-----------------
:math:`d^{(4)}_i = v_{i-2} - 4v_{i-1} + 6v_i - 4v_{i+1} + v_{i+2}` removes
smooth (polynomial up to cubic) geological signal and leaves noise and spikes; it
is a standard airborne QC measure. For white noise of standard deviation σ,
:math:`\mathrm{std}(d^{(4)}) = \sqrt{70}\,\sigma`, which gives the noise estimate
reported here. (Some packages normalise d⁽⁴⁾ differently, e.g. dividing by 16;
the raw difference and the σ estimate are reported to avoid ambiguity.)

Global outliers (modified z-score)
----------------------------------
:math:`M_i = 0.6745 (v_i - \mathrm{median}) / \mathrm{MAD}`, flagged if
:math:`|M_i| > 3.5` (Iglewicz & Hoaglin, 1993). Large real anomalies may be
flagged too — flags mean "inspect", not "wrong".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from scipy import ndimage

from magsurvey.qc.lines import line_groups, step_distance

MAD_TO_SIGMA = 1.4826


def _fill_nan_1d(v: np.ndarray) -> np.ndarray:
    ok = np.isfinite(v)
    if ok.all() or not ok.any():
        return v.copy()
    idx = np.arange(v.size)
    return np.interp(idx, idx[ok], v[ok])


def hampel_flags(values, line_ids=None, window: int = 11, n_sigma: float = 4.0,
                 min_deviation: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Return (flags, robust_z) of a moving-window Hampel test, per line.

    ``min_deviation`` (data units) avoids flagging tiny deviations on very quiet
    data where the MAD approaches zero.
    """
    v = np.asarray(values, float)
    flags = np.zeros(v.size, dtype=bool)
    z = np.full(v.size, np.nan)
    groups = line_groups(line_ids) if line_ids is not None else {0: np.arange(v.size)}
    w = max(3, int(window) | 1)  # odd
    for idx in groups.values():
        seg = v[idx]
        ok = np.isfinite(seg)
        if ok.sum() < 3:
            continue
        f = _fill_nan_1d(seg)
        med = ndimage.median_filter(f, size=w, mode="nearest")
        mad = ndimage.median_filter(np.abs(f - med), size=w, mode="nearest")
        scale = MAD_TO_SIGMA * mad
        dev = np.abs(f - med)
        with np.errstate(divide="ignore", invalid="ignore"):
            zz = np.where(scale > 0, dev / scale, np.where(dev > 0, np.inf, 0.0))
        fl = (zz > n_sigma) & (dev > min_deviation) & ok
        flags[idx] = fl
        z[idx] = np.where(ok, zz, np.nan)
    return flags, z


def median3_spike_flags(values, line_ids=None, n_sigma: float = 6.0, min_deviation: float = 0.0):
    """Return (flags, residual, sigma_by_line) of the median-of-3 residual test."""
    v = np.asarray(values, float)
    flags = np.zeros(v.size, dtype=bool)
    resid = np.full(v.size, np.nan)
    sig: dict[str, float] = {}
    groups = line_groups(line_ids) if line_ids is not None else {0: np.arange(v.size)}
    for k, idx in groups.items():
        seg = v[idx]
        if seg.size < 5:
            continue
        f = _fill_nan_1d(seg)
        med = np.median(np.vstack([np.r_[f[0], f[:-1]], f, np.r_[f[1:], f[-1]]]), axis=0)
        r = f - med
        r[~np.isfinite(seg)] = np.nan
        d4 = f[:-4] - 4 * f[1:-3] + 6 * f[2:-2] - 4 * f[3:-1] + f[4:]
        mad = np.median(np.abs(d4 - np.median(d4)))
        sigma = MAD_TO_SIGMA * mad / np.sqrt(70.0)
        sig[str(k)] = float(sigma)
        thr = max(n_sigma * sigma, min_deviation)
        if thr <= 0:
            thr = np.finfo(float).tiny
        flags[idx] = np.isfinite(r) & (np.abs(r) > thr)
        resid[idx] = r
    return flags, resid, sig


def fourth_difference(values, line_ids=None) -> np.ndarray:
    """Raw fourth difference along each line (NaN within 2 records of line ends)."""
    v = np.asarray(values, float)
    out = np.full(v.size, np.nan)
    groups = line_groups(line_ids) if line_ids is not None else {0: np.arange(v.size)}
    for idx in groups.values():
        s = v[idx]
        if s.size >= 5:
            d4 = s[:-4] - 4 * s[1:-3] + 6 * s[2:-2] - 4 * s[3:-1] + s[4:]
            out[idx[2:-2]] = d4
    return out


def fourth_difference_noise(values, line_ids=None) -> dict[str, float]:
    """White-noise σ estimate per line from the fourth difference (robust: MAD)."""
    d4 = fourth_difference(values, line_ids)
    groups = line_groups(line_ids) if line_ids is not None else {"all": np.arange(len(d4))}
    out = {}
    for k, idx in groups.items():
        d = d4[idx]
        d = d[np.isfinite(d)]
        if d.size >= 5:
            mad = np.median(np.abs(d - np.median(d)))
            out[str(k)] = float(MAD_TO_SIGMA * mad / np.sqrt(70.0))
    return out


def rounding_step(values, max_decimals: int = 6, sample: int = 20000) -> float | None:
    """The step the values were rounded to: 10**-k for the fewest decimals k that hold them all (None if none)."""
    v = np.asarray(values, float)
    v = v[np.isfinite(v)][:sample]
    if v.size == 0:
        return None
    for k in range(max_decimals + 1):
        s = v * 10.0**k
        if np.max(np.abs(s - np.round(s))) < 1e-3:
            return 10.0**-k
    return None


def rounding_noise_floor(step: float) -> float:
    """The fourth-difference noise estimate that rounding to ``step`` produces by itself.

    Rounding smooth values to a step q adds errors spread evenly over ±q/2
    (σ = q/√12). The fourth difference of rounded values is a whole multiple of
    q, and with rounding alone its MAD comes out at 2q or less, so the estimate
    1.4826·MAD/√70 is at most 1.4826·2q/√70 ≈ 0.35q. Measurable instrument noise
    raises it above that.
    """
    return MAD_TO_SIGMA * 2.0 * step / np.sqrt(70.0)


def modified_zscore_flags(values, threshold: float = 3.5) -> tuple[np.ndarray, np.ndarray]:
    v = np.asarray(values, float)
    ok = np.isfinite(v)
    med = np.median(v[ok]) if ok.any() else np.nan
    mad = np.median(np.abs(v[ok] - med)) if ok.any() else np.nan
    with np.errstate(divide="ignore", invalid="ignore"):
        m = 0.6745 * (v - med) / mad if mad > 0 else np.zeros_like(v)
    return (np.abs(m) > threshold) & ok, m


def duplicate_position_flags(x, y, tolerance: float = 0.0) -> np.ndarray:
    """Flag records whose position repeats an earlier record (within ``tolerance``)."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    flags = np.zeros(x.size, dtype=bool)
    if tolerance <= 0:
        df = pd.DataFrame({"x": x, "y": y})
        flags = df.duplicated().to_numpy() & ok
        return flags
    from scipy.spatial import cKDTree

    pts = np.column_stack([x[ok], y[ok]])
    tree = cKDTree(pts)
    pairs = tree.query_pairs(tolerance, output_type="ndarray")
    idx_ok = np.nonzero(ok)[0]
    if pairs.size:
        later = np.maximum(pairs[:, 0], pairs[:, 1])
        flags[idx_ok[later]] = True
    return flags


def spacing_flags(x, y, line_ids=None, gap_factor: float = 3.0) -> tuple[np.ndarray, np.ndarray, dict]:
    """Flag records preceded by a gap > ``gap_factor`` × median line spacing, and
    zero-distance steps (stationary readings). Returns (gap_flags, zero_flags, stats)."""
    step = step_distance(x, y, line_ids)
    groups = line_groups(line_ids) if line_ids is not None else {0: np.arange(step.size)}
    gap = np.zeros(step.size, dtype=bool)
    zero = np.zeros(step.size, dtype=bool)
    stats = {}
    for k, idx in groups.items():
        s = step[idx]
        pos = s[np.isfinite(s) & (s > 0)]
        if pos.size == 0:
            continue
        med = float(np.median(pos))
        gap[idx] = np.isfinite(s) & (s > gap_factor * med)
        zero[idx] = np.isfinite(s) & (s == 0)
        stats[str(k)] = {"median_spacing": med, "max_spacing": float(np.nanmax(s))}
    return gap, zero, stats


def sampling_flags(times, line_ids=None, tolerance_fraction: float = 0.5):
    """Flag time reversals, duplicates and irregular sampling intervals per line.

    Returns (reversal_flags, irregular_flags, median_interval_seconds_by_line).
    """
    t = pd.to_datetime(pd.Series(times))
    if isinstance(t.dtype, pd.DatetimeTZDtype):
        t = t.dt.tz_convert("UTC").dt.tz_localize(None)
    secs = (t - pd.Timestamp("1970-01-01")).dt.total_seconds().to_numpy()
    rev = np.zeros(secs.size, dtype=bool)
    irr = np.zeros(secs.size, dtype=bool)
    stats = {}
    groups = line_groups(line_ids) if line_ids is not None else {0: np.arange(secs.size)}
    for k, idx in groups.items():
        s = secs[idx]
        d = np.diff(s)
        if d.size == 0:
            continue
        good = d[np.isfinite(d) & (d > 0)]
        if good.size == 0:
            continue
        med = float(np.median(good))
        rev[idx[1:]] = np.isfinite(d) & (d <= 0)
        irr[idx[1:]] = np.isfinite(d) & (d > 0) & (np.abs(d - med) > tolerance_fraction * med)
        stats[str(k)] = med
    return rev, irr, stats


def speed_flags(x, y, times, line_ids=None, max_speed: float = 5.0):
    """Flag implausible implied platform speed (distance/time, per line)."""
    t = pd.to_datetime(pd.Series(times))
    if isinstance(t.dtype, pd.DatetimeTZDtype):
        t = t.dt.tz_convert("UTC").dt.tz_localize(None)
    secs = (t - pd.Timestamp("1970-01-01")).dt.total_seconds().to_numpy()
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    flags = np.zeros(x.size, dtype=bool)
    speed = np.full(x.size, np.nan)
    groups = line_groups(line_ids) if line_ids is not None else {0: np.arange(x.size)}
    for idx in groups.values():
        if idx.size < 2:
            continue
        d = np.hypot(np.diff(x[idx]), np.diff(y[idx]))
        dt = np.diff(secs[idx])
        with np.errstate(divide="ignore", invalid="ignore"):
            v = np.where(dt > 0, d / dt, np.nan)
        speed[idx[1:]] = v
        flags[idx[1:]] = np.isfinite(v) & (v > max_speed)
    return flags, speed


@dataclass
class QCParameters:
    spike_method: str = "median3"
    spike_window: int = 11
    spike_sigma: float = 6.0
    spike_min_deviation: float = 0.0
    outlier_threshold: float | None = None
    gap_factor: float = 3.0
    duplicate_tolerance: float = 0.0
    sampling_tolerance: float = 0.5
    max_speed: float | None = None


@dataclass
class QCResult:
    flags: pd.DataFrame
    summary: dict[str, Any] = field(default_factory=dict)


def run_qc(ds, p: QCParameters) -> QCResult:
    """Run all applicable checks on a survey dataset."""
    n = ds.n_records
    flags: dict[str, np.ndarray] = {}
    summary: dict[str, Any] = {"records": n, "checks_run": [], "checks_skipped": {}}
    lines = ds.line_ids() if ds.has("line") else None

    if ds.has("field"):
        f = ds.field_values()
        flags["qc_missing_field"] = ~np.isfinite(f)
        if p.spike_method == "hampel":
            fl, _ = hampel_flags(f, lines, p.spike_window, p.spike_sigma, p.spike_min_deviation)
        elif p.spike_method == "median3":
            fl, _, _ = median3_spike_flags(f, lines, p.spike_sigma, p.spike_min_deviation)
        else:
            raise ValueError(f"Unknown spike method {p.spike_method!r}")
        flags["qc_spike"] = fl
        summary["checks_run"] += ["missing_field", f"spike ({p.spike_method})", "fourth difference"]
        if p.outlier_threshold:
            fz, _ = modified_zscore_flags(f, p.outlier_threshold)
            flags["qc_outlier"] = fz
            summary["checks_run"].append("outlier (modified z)")
        else:
            summary["checks_skipped"]["outlier"] = ("global outlier test off (magnetic anomalies are heavy-"
                                                    "tailed; it flags real geology)")
        noise = fourth_difference_noise(f, lines)
        summary["fourth_difference_noise_sigma"] = noise
        q = rounding_step(f)
        if q is not None and noise:
            summary["value_rounding_step"] = q
            floor = rounding_noise_floor(q)
            at = [k for k, s in noise.items() if s <= floor * (1 + 1e-9)]
            if at:
                u = f" {ds.meta.field_unit}" if getattr(ds.meta, "field_unit", "") else ""
                summary["noise_note"] = (
                    f"On {len(at)} of {len(noise)} line(s) the noise estimate is at most {floor:.2g}{u}: no more "
                    f"than rounding the values to {q:g}{u} produces by itself (rounding alone has σ = {q:g}/√12 = "
                    f"{q / np.sqrt(12):.2g}{u}). The magnetometer noise on those lines is below the file's "
                    "resolution and cannot be measured from these values.")
    else:
        summary["checks_skipped"]["field"] = "no field column mapped"

    if ds.has("x") and ds.has("y"):
        x, y = ds.xy()
        flags["qc_missing_position"] = ~(np.isfinite(x) & np.isfinite(y))
        flags["qc_zero_position"] = (x == 0) & (y == 0)
        flags["qc_duplicate_position"] = duplicate_position_flags(x, y, p.duplicate_tolerance)
        gap, zero, sstats = spacing_flags(x, y, lines, p.gap_factor)
        flags["qc_gap_before"] = gap
        flags["qc_zero_step"] = zero
        summary["spacing_by_line"] = sstats
        summary["checks_run"] += ["positions", "duplicates", "spacing"]
        if ds.has("time"):
            t = ds.column("time")
            rev, irr, tstats = sampling_flags(t, lines, p.sampling_tolerance)
            flags["qc_time_reversal"] = rev
            flags["qc_irregular_sampling"] = irr
            summary["median_sampling_interval_s"] = tstats
            summary["checks_run"].append("sampling")
            if p.max_speed:
                sp, _ = speed_flags(x, y, t, lines, p.max_speed)
                flags["qc_speed"] = sp
                summary["checks_run"].append("GPS speed")
            else:
                summary["checks_skipped"]["speed"] = "max_speed not set"
        else:
            summary["checks_skipped"]["sampling/speed"] = "no time column mapped"
    else:
        summary["checks_skipped"]["positions"] = "no x/y columns mapped"
    if ds.has("lon") and ds.has("lat"):
        # (0, 0) is a common placeholder for a missing GPS fix in lon/lat as well.
        zero_ll = (ds.values("lon") == 0) & (ds.values("lat") == 0)
        flags["qc_zero_position"] = flags.get("qc_zero_position", np.zeros(n, dtype=bool)) | zero_ll

    df = pd.DataFrame(flags, index=ds.data.index)
    df["qc_any"] = df.any(axis=1) if len(df.columns) else False
    summary["flag_counts"] = {c: int(df[c].sum()) for c in df.columns}
    return QCResult(flags=df, summary=summary)
