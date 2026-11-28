r"""Diurnal (time-variation) correction from a base-station magnetometer.

Principle
---------
The geomagnetic field varies with time because of external (ionospheric and
magnetospheric) current systems: the daily solar-quiet variation (tens of nT),
micropulsations, and magnetic storms (hundreds of nT). A stationary base-station
magnetometer records these variations; assuming they are spatially uniform over
the survey area, they can be subtracted from the roving readings:

.. math::

    T_{corr}(t) = T_{obs}(t) - \left[B(t) - B_0\right]

where :math:`B(t)` is the base-station reading interpolated to the survey time
and :math:`B_0` is the **base datum**. The datum convention fixes the absolute
level of the corrected data:

* ``"median"`` / ``"mean"`` – median/mean base reading within the survey time
  span (default ``"median"``: robust to storms/spikes at the base);
* ``"first"`` – the first base reading in the survey time span;
* ``"value"`` – a user-supplied value (e.g. a base value tied to a previous
  survey, so several surveys share one level).

The correction is additive and does **not** remove the main field; an absolute
total-field dataset remains absolute after diurnal correction.

Assumptions and limitations
---------------------------
* The time variation is the same at the survey and base locations. This fails
  for large distances (≳ 100 km), near the equatorial electrojet (strong
  latitude dependence near the dip equator) and in auroral zones, and during
  storms.
* Survey and base clocks are synchronised and in the same time reference
  (both tz-aware UTC, or both naive in the *same* zone — the latter must be
  confirmed explicitly).
* **No extrapolation**: readings outside the base-station coverage, or falling in
  base gaps longer than ``max_gap_s``, are *not* corrected (NaN) and are flagged.
* Base-station spikes/cultural noise propagate into every corrected reading;
  inspect the base record and optionally smooth it (``smoothing_s``).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from magsurvey.core.errors import MetadataError, PreconditionError

DATUM_MODES = ("median", "mean", "first", "value")


def times_to_seconds(times) -> tuple[np.ndarray, bool]:
    """Datetimes -> float seconds since 1970-01-01 (UTC if tz-aware). Returns
    (seconds, tz_aware)."""
    t = pd.Series(pd.to_datetime(pd.Series(times)))
    aware = isinstance(t.dtype, pd.DatetimeTZDtype)
    if aware:
        t = t.dt.tz_convert("UTC").dt.tz_localize(None)
    secs = (t - pd.Timestamp("1970-01-01")).dt.total_seconds().to_numpy(float)
    return secs, aware


def prepare_base(base_t: np.ndarray, base_v: np.ndarray, smoothing_s: float | None = None):
    """Sort base readings by time, average duplicate times, drop NaN and optionally
    apply a centred moving average of ``smoothing_s`` seconds."""
    ok = np.isfinite(base_t) & np.isfinite(base_v)
    df = pd.DataFrame({"t": base_t[ok], "v": base_v[ok]}).groupby("t", sort=True)["v"].mean()
    t = df.index.to_numpy(float)
    v = df.to_numpy(float)
    if t.size < 2:
        raise PreconditionError("The base-station record needs at least two valid readings.")
    if smoothing_s and smoothing_s > 0:
        dt = float(np.median(np.diff(t)))
        win = max(1, int(round(smoothing_s / dt)))
        if win > 1:
            v = pd.Series(v).rolling(win, center=True, min_periods=1).mean().to_numpy()
    return t, v


@dataclass
class DiurnalResult:
    correction: np.ndarray  # B(t) - B0, nT (NaN where not computable)
    corrected: np.ndarray
    base_interpolated: np.ndarray
    flag_outside_coverage: np.ndarray
    flag_in_gap: np.ndarray
    datum: float
    report: dict = field(default_factory=dict)


def diurnal_correction(
    survey_t: np.ndarray,
    survey_v: np.ndarray,
    base_t: np.ndarray,
    base_v: np.ndarray,
    *,
    datum: str = "median",
    datum_value: float | None = None,
    max_gap_s: float = 120.0,
    smoothing_s: float | None = None,
) -> DiurnalResult:
    """Compute the diurnal correction (all times as float seconds, same reference)."""
    if datum not in DATUM_MODES:
        raise MetadataError(f"datum must be one of {DATUM_MODES}")
    bt, bv = prepare_base(np.asarray(base_t, float), np.asarray(base_v, float), smoothing_s)
    st = np.asarray(survey_t, float)
    sv = np.asarray(survey_v, float)

    outside = ~np.isfinite(st) | (st < bt[0]) | (st > bt[-1])
    j = np.clip(np.searchsorted(bt, st), 1, bt.size - 1)
    gap_len = bt[j] - bt[j - 1]
    in_gap = ~outside & (gap_len > max_gap_s)
    b_interp = np.interp(st, bt, bv)
    b_interp[outside | in_gap] = np.nan

    span = (np.nanmin(st[~outside]) if (~outside).any() else bt[0],
            np.nanmax(st[~outside]) if (~outside).any() else bt[-1])
    in_span = (bt >= span[0]) & (bt <= span[1])
    base_span = bv[in_span] if in_span.any() else bv
    if datum == "median":
        b0 = float(np.median(base_span))
    elif datum == "mean":
        b0 = float(np.mean(base_span))
    elif datum == "first":
        b0 = float(base_span[0])
    else:
        if datum_value is None:
            raise MetadataError("datum='value' requires datum_value")
        b0 = float(datum_value)

    corr = b_interp - b0
    corrected = sv - corr
    report = {
        "datum_mode": datum,
        "datum_nT": b0,
        "base_readings": int(bt.size),
        "base_start": float(bt[0]),
        "base_end": float(bt[-1]),
        "base_median_interval_s": float(np.median(np.diff(bt))),
        "base_range_in_span_nT": float(np.ptp(base_span)) if base_span.size else float("nan"),
        "survey_records": int(st.size),
        "not_corrected_outside_coverage": int(outside.sum()),
        "not_corrected_in_base_gaps": int(in_gap.sum()),
        "correction_min_nT": float(np.nanmin(corr)) if np.isfinite(corr).any() else float("nan"),
        "correction_max_nT": float(np.nanmax(corr)) if np.isfinite(corr).any() else float("nan"),
        "max_gap_s": max_gap_s,
        "smoothing_s": smoothing_s,
    }
    return DiurnalResult(corr, corrected, b_interp, outside, in_gap, b0, report)
