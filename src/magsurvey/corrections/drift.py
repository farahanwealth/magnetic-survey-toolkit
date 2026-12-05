r"""Drift correction from repeated base-station readings ("looping").

Ground surveys without a recording base station control the time variation by
returning to one base station at intervals, so each block of readings is
enclosed in a *loop* that starts and ends at the base. Between two visits the
base reading changes by the combined external-field (diurnal) variation and
any instrument drift. Assuming that change is linear in time between visits,
it is interpolated to every reading and subtracted:

.. math::

    T_{corr}(t) = T_{obs}(t) - \left[B(t) - B_0\right]

where :math:`B(t)` is the straight line through the base readings either side
of time *t* and :math:`B_0` is the datum: the first base reading, or a chosen
value. This is the base-station diurnal formula; only the sampling of
:math:`B(t)` differs, a few readings minutes or hours apart instead of a
continuous record.

Assumptions and limitations
---------------------------
* The change between visits is linear in time. Variations faster than the loop
  (micropulsations, storm activity, the curvature of the daily variation) are
  not captured. Shorter loops capture more.
* The time variation is the same at the base and at the stations visited in the
  loop (they are usually within a few kilometres).
* Readings before the first or after the last base visit are NOT corrected (no
  extrapolation); they are flagged.
* Base readings are identified by a column value (e.g. station "BASE"). They
  stay in the dataset, flagged, so nothing is deleted.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from magsurvey.core.errors import MetadataError, PreconditionError
from magsurvey.corrections.diurnal import diurnal_correction

DATUM_MODES = ("first", "value")


@dataclass
class LoopDriftResult:
    correction: np.ndarray  # B(t) - B0, nT (NaN where not computable)
    corrected: np.ndarray
    base_interpolated: np.ndarray
    flag_outside: np.ndarray  # before the first / after the last base visit
    is_base: np.ndarray
    loops: pd.DataFrame  # one row per pair of consecutive base visits
    datum: float
    report: dict = field(default_factory=dict)


def match_base(values, base_value: str) -> np.ndarray:
    """Rows whose value equals ``base_value`` (as text, or numerically: '1' matches 1.0)."""
    s = pd.Series(values).astype("string").str.strip()
    hit = (s == str(base_value).strip()).fillna(False).to_numpy(bool)
    try:
        target = float(str(base_value).strip())
    except ValueError:
        return hit
    num = pd.to_numeric(s, errors="coerce").to_numpy(float)
    return hit | np.isclose(num, target, rtol=0.0, atol=1e-9)


def loop_drift_correction(times_s: np.ndarray, values: np.ndarray, is_base: np.ndarray, *,
                          datum: str = "first", datum_value: float | None = None) -> LoopDriftResult:
    """Correct ``values`` for the drift seen at the base visits ``is_base`` (times in seconds)."""
    if datum not in DATUM_MODES:
        raise MetadataError(f"datum must be one of {DATUM_MODES}")
    t = np.asarray(times_s, float)
    v = np.asarray(values, float)
    is_base = np.asarray(is_base, bool)
    ok_base = is_base & np.isfinite(t) & np.isfinite(v)
    if ok_base.sum() < 2:
        raise PreconditionError(f"Loop correction needs at least two base readings with a time and a value; "
                                f"found {int(ok_base.sum())}.")
    bt, bv = t[ok_base], v[ok_base]
    order = np.argsort(bt, kind="stable")
    bt, bv = bt[order], bv[order]
    if np.unique(bt).size < 2:
        raise PreconditionError("All base readings have the same time; at least two visits are needed.")
    # Linear interpolation between visits; no gap limit (the gaps ARE the loops).
    res = diurnal_correction(t, v, bt, bv, datum="first" if datum == "first" else "value",
                             datum_value=datum_value, max_gap_s=np.inf)
    if datum == "first":  # the first visit overall, not the first visit inside the survey span
        b0 = float(bv[0])
        corr = res.base_interpolated - b0
        corrected = v - corr
    else:
        b0, corr, corrected = res.datum, res.correction, res.corrected

    rows = []
    for k in range(bt.size - 1):
        t0, t1 = bt[k], bt[k + 1]
        dur_h = (t1 - t0) / 3600.0
        change = float(bv[k + 1] - bv[k])
        inside = (t > t0) & (t < t1) & ~is_base
        rows.append({"loop": k + 1, "start_s": float(t0), "end_s": float(t1), "duration_min": dur_h * 60.0,
                     "change_nT": change, "rate_nT_per_h": change / dur_h if dur_h > 0 else np.nan,
                     "readings_in_loop": int(inside.sum())})
    loops = pd.DataFrame(rows)
    outside = res.flag_outside_coverage
    rates = loops["rate_nT_per_h"].to_numpy(float) if len(loops) else np.array([])
    report = {
        "datum_mode": datum,
        "datum_nT": b0,
        "base_visits": int(bt.size),
        "loops": int(len(loops)),
        "first_visit_s": float(bt[0]),
        "last_visit_s": float(bt[-1]),
        "max_abs_change_nT": float(np.nanmax(np.abs(loops["change_nT"]))) if len(loops) else 0.0,
        "max_abs_rate_nT_per_h": float(np.nanmax(np.abs(rates))) if np.isfinite(rates).any() else float("nan"),
        "longest_loop_min": float(loops["duration_min"].max()) if len(loops) else 0.0,
        "not_corrected_outside_visits": int(outside.sum()),
        "correction_min_nT": float(np.nanmin(corr)) if np.isfinite(corr).any() else float("nan"),
        "correction_max_nT": float(np.nanmax(corr)) if np.isfinite(corr).any() else float("nan"),
    }
    return LoopDriftResult(correction=corr, corrected=corrected, base_interpolated=res.base_interpolated,
                           flag_outside=outside, is_base=is_base, loops=loops, datum=b0, report=report)
