r"""Lag (parallax) correction: move each reading to where it was really measured.

A reading time-stamped *t* was measured where the sensor was at time *t − lag*:

.. math::

    P_{reading}(t) = P_{GPS}(t - \text{lag})

The lag has two parts. One is the delay of the magnetometer's electronics and
filters between measuring and time-stamping. The other is the distance *d*
between the GPS antenna and the sensor (a tail stinger or a towed bird), which
at ground speed *v* is a time offset *d / v*. Left uncorrected, every anomaly
is displaced along the direction of travel. Lines flown in opposite directions
are displaced in opposite directions, so a straight geological contact appears
as a zig-zag ("herringbone" or "saw-tooth") pattern across the lines.

The lag can be given in three ways:

* ``seconds``: needs the time column; positions are interpolated at *t − lag*.
* ``records``: positions are interpolated at record index *i − lag*. This
  assumes a constant sampling interval.
* ``metres``: positions are moved back along the track by that distance. This
  needs metric x/y coordinates.

A positive lag moves each reading back towards the start of its line, and a
negative lag moves it forward. The correction is applied within each line
only, never across line ends. Readings whose shifted position would fall
outside their line get no position and are flagged; positions are never
extrapolated.

The magnetic values themselves are not changed; only their positions are. The
original coordinate columns are kept.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from magsurvey.core.errors import ParameterError, PreconditionError

LAG_UNITS = ("seconds", "records", "metres")


@dataclass
class LagResult:
    coords: dict[str, np.ndarray]  # shifted coordinate arrays, same keys as the input
    flag: np.ndarray  # True where the shifted position is undefined
    per_line: pd.DataFrame
    report: dict = field(default_factory=dict)


def _collapse(a: np.ndarray, cols: dict[str, np.ndarray]) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Average coordinates at repeated abscissa values (np.interp needs increasing x)."""
    df = pd.DataFrame({"a": a, **cols}).groupby("a", sort=True).mean()
    return df.index.to_numpy(float), {k: df[k].to_numpy(float) for k in cols}


def lag_shift(coords: dict[str, np.ndarray], lines: np.ndarray, lag: float, unit: str, *,
              times_s: np.ndarray | None = None, x: np.ndarray | None = None,
              y: np.ndarray | None = None) -> LagResult:
    """Shift ``coords`` (e.g. {'x': .., 'y': ..}) along each line by ``lag`` in ``unit``.

    ``times_s`` is needed for ``seconds``; metric ``x``/``y`` for ``metres``
    (they measure the distance along the track).
    """
    if unit not in LAG_UNITS:
        raise ParameterError(f"lag unit must be one of {LAG_UNITS}")
    if not np.isfinite(lag):
        raise ParameterError("The lag must be a finite number.")
    n = len(lines)
    if unit == "seconds" and times_s is None:
        raise PreconditionError("A lag in seconds needs the time column.")
    if unit == "metres" and (x is None or y is None):
        raise PreconditionError("A lag in metres needs metric x/y coordinates to measure distance along track.")
    out = {k: np.full(n, np.nan) for k in coords}
    flag = np.zeros(n, dtype=bool)
    rows = []
    lines = np.asarray(lines)
    keys = pd.unique(pd.Series(lines).dropna())
    for line in keys:
        idx = np.flatnonzero(lines == line)
        if unit == "seconds":
            a = np.asarray(times_s, float)[idx]
        elif unit == "records":
            a = np.arange(idx.size, dtype=float)
        else:
            xi, yi = np.asarray(x, float)[idx], np.asarray(y, float)[idx]
            step = np.hypot(np.diff(xi), np.diff(yi))
            step[~np.isfinite(step)] = 0.0
            a = np.concatenate([[0.0], np.cumsum(step)])
        cols = {k: np.asarray(v, float)[idx] for k, v in coords.items()}
        good = np.isfinite(a)
        for v in cols.values():
            good &= np.isfinite(v)
        if good.sum() < 2:
            flag[idx] = True
            rows.append({"line": line, "records": int(idx.size), "unpositioned": int(idx.size),
                         "reason": "fewer than two positioned records"})
            continue
        if unit == "seconds" and np.any(np.diff(a[good]) < 0):
            raise PreconditionError(f"Times go backwards within line {line}; sort the records or check the "
                                    "line assignment before correcting lag.")
        ax, cx = _collapse(a[good], {k: v[good] for k, v in cols.items()})
        target = a - lag
        inside = np.isfinite(target) & (target >= ax[0]) & (target <= ax[-1])
        for k in coords:
            vals = np.interp(target, ax, cx[k])
            vals[~inside] = np.nan
            out[k][idx] = vals
        flag[idx] = ~inside
        rows.append({"line": line, "records": int(idx.size), "unpositioned": int((~inside).sum()), "reason": ""})

    per_line = pd.DataFrame(rows)
    report = {"lag": float(lag), "unit": unit, "lines": int(len(keys)),
              "records_unpositioned": int(flag.sum()), "records": int(n)}
    if times_s is not None:
        t = np.asarray(times_s, float)
        dt = []
        for line in keys:
            ti = t[lines == line]
            d = np.diff(ti[np.isfinite(ti)])
            dt.extend(d[d > 0].tolist())
        if dt:
            report["median_sample_interval_s"] = float(np.median(dt))
    if times_s is not None and x is not None and y is not None:
        t, xx, yy = (np.asarray(v, float) for v in (times_s, x, y))
        speeds = []
        for line in keys:
            m = lines == line
            dts, ds = np.diff(t[m]), np.hypot(np.diff(xx[m]), np.diff(yy[m]))
            ok = np.isfinite(dts) & np.isfinite(ds) & (dts > 0)
            speeds.extend((ds[ok] / dts[ok]).tolist())
        if speeds:
            v = float(np.median(speeds))
            report["median_speed_m_per_s"] = v
            if unit == "seconds":
                report["equivalent_distance_m"] = float(lag * v)
            elif unit == "metres" and v > 0:
                report["equivalent_time_s"] = float(lag / v)
    return LagResult(coords=out, flag=flag, per_line=per_line, report=report)
