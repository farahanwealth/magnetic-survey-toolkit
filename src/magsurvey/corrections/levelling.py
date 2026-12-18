r"""Tie-line levelling of line-based (typically airborne) surveys.

Principle
---------
Residual errors that are constant or slowly varying along a line (imperfect
diurnal correction, heading effects, altitude variations, instrument drift) make
adjacent lines sit at slightly different levels, producing "corrugation" parallel
to the lines. Tie lines flown perpendicular to the traverse lines intersect them
at **crossover points**, where two independent measurements of (ideally) the same
field exist. The **crossover difference** (misfit)

.. math::  \delta = T_{tie}(x_c) - T_{line}(x_c)

measures the relative level error. Levelling adjusts lines to minimise
crossover differences (Luyendyk, 1997; Yarger et al., 1978 for least-squares
adjustment):

* ``ties_fixed_constant`` – tie lines are taken as the reference; each traverse
  line is shifted by the median of its crossover differences.
* ``ties_fixed_linear`` – as above, but a straight-line trend of misfit against
  along-line distance is fitted (≥ 2 crossovers) and evaluated, held constant
  beyond the first/last crossover (no extrapolation of trends).
* ``network_least_squares`` – one constant offset per line **and** per tie, solving
  :math:`c_{line} - c_{tie} = \delta` in the least-squares sense with the
  constraint that tie offsets average to zero (gauge condition).
* ``network_robust`` – the same network with Huber weights (Huber, 1964),
  found by iteratively reweighted least squares: crossovers that disagree with
  the rest (a level error that changes along a tie, a spike at a crossing)
  count less, so they cannot pull whole lines. The weight of every crossover
  is reported.

Assumptions & limitations
-------------------------
* Values at a crossover are linearly interpolated along each line, so steep
  gradients at crossovers cause misfits unrelated to level errors; robust
  statistics (median) reduce their influence.
* Differences in flying height between line and tie at a crossover are not
  modelled.
* Levelling cannot recover a common (absolute) level; only relative levels.
* If no line or tie joins two groups of lines (``network_parts`` > 1 in the
  report), the crossovers say nothing about the level of one group relative to
  the other. A network adjustment levels each group within itself, but the
  offset between them is arbitrary.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix, diags
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import lsqr

from magsurvey.qc.lines import along_line_distance, line_groups

METHODS = ("ties_fixed_constant", "ties_fixed_linear", "network_least_squares", "network_robust")


def _bbox(x, y):
    return np.nanmin(x), np.nanmax(x), np.nanmin(y), np.nanmax(y)


def _segments_in_box(x, y, box, pad):
    x0, x1, y0, y1 = box
    sx0 = np.minimum(x[:-1], x[1:])
    sx1 = np.maximum(x[:-1], x[1:])
    sy0 = np.minimum(y[:-1], y[1:])
    sy1 = np.maximum(y[:-1], y[1:])
    return np.nonzero((sx1 >= x0 - pad) & (sx0 <= x1 + pad) & (sy1 >= y0 - pad) & (sy0 <= y1 + pad))[0]


#: The value at a crossover is interpolated between the nearest records with a
#: value on either side, but only if they are at most this many median
#: along-line steps apart. A crossover in a longer gap is not used.
MAX_GAP_STEPS = 5.0


def _valued(idx: np.ndarray, x: np.ndarray, y: np.ndarray, dist: np.ndarray, v: np.ndarray):
    """A line's along-line distances and values where both exist, and the widest gap that may be bridged."""
    placed = np.isfinite(x[idx]) & np.isfinite(y[idx])
    steps = np.diff(dist[idx][placed])
    steps = steps[steps > 0]
    limit = MAX_GAP_STEPS * float(np.median(steps)) if steps.size else 0.0
    ok = placed & np.isfinite(v[idx])
    return dist[idx][ok], v[idx][ok], limit


def _value_at(d: np.ndarray, val: np.ndarray, limit: float, dc: float) -> float:
    """Value at along-line distance ``dc``, linear between the valued records either side.

    ``d`` is non-decreasing. NaN beyond the first or last valued record, or in a
    gap wider than ``limit``.
    """
    if d.size == 0 or not np.isfinite(dc):
        return np.nan
    eps = 1e-9 * max(1.0, abs(float(d[-1])))  # rounding in the crossover's distance
    if dc < d[0] - eps or dc > d[-1] + eps:
        return np.nan
    dc = min(max(dc, float(d[0])), float(d[-1]))
    k = int(np.searchsorted(d, dc, side="left"))  # first valued record at or beyond dc
    if d[k] - dc <= eps:
        return float(val[k])
    d0, d1 = d[k - 1], d[k]
    if d1 - d0 > limit:
        return np.nan
    return float(val[k - 1] + (dc - d0) / (d1 - d0) * (val[k] - val[k - 1]))


def find_crossovers(x, y, values, line_ids, line_type: dict) -> pd.DataFrame:
    """Intersections between every traverse line and every tie line.

    Returns a table with positions, interpolated values on both lines, along-line
    distances and the misfit ``tie_value - line_value``.

    The crossing is found from the records' positions, whether or not they have
    a value. The value at the crossing is interpolated along each line between
    the nearest records that have one, if they are at most ``MAX_GAP_STEPS``
    median steps apart. ``out.attrs["skipped_in_gaps"]`` counts the crossings
    that fall in longer gaps and were left out.
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    v = np.asarray(values, float)
    groups = line_groups(line_ids)
    dist = along_line_distance(x, y, line_ids)
    lines = [k for k in groups if line_type.get(k) == "line"]
    ties = [k for k in groups if line_type.get(k) == "tie"]
    boxes = {k: _bbox(x[i], y[i]) for k, i in groups.items() if i.size >= 2}
    valued = {k: _valued(i, x, y, dist, v) for k, i in groups.items() if i.size >= 2}
    rows = []
    for L in lines:
        iL = groups[L]
        if iL.size < 2:
            continue
        for T in ties:
            iT = groups[T]
            if iT.size < 2:
                continue
            bl, bt = boxes[L], boxes[T]
            if bl[1] < bt[0] or bt[1] < bl[0] or bl[3] < bt[2] or bt[3] < bl[2]:
                continue
            sl = _segments_in_box(x[iL], y[iL], bt, 0.0)
            st = _segments_in_box(x[iT], y[iT], bl, 0.0)
            if sl.size == 0 or st.size == 0:
                continue
            p = np.column_stack([x[iL][sl], y[iL][sl]])
            r = np.column_stack([x[iL][sl + 1], y[iL][sl + 1]]) - p
            q = np.column_stack([x[iT][st], y[iT][st]])
            s = np.column_stack([x[iT][st + 1], y[iT][st + 1]]) - q
            P, R = p[:, None, :], r[:, None, :]
            Q, S = q[None, :, :], s[None, :, :]
            rxs = R[..., 0] * S[..., 1] - R[..., 1] * S[..., 0]
            qp = Q - P
            with np.errstate(divide="ignore", invalid="ignore"):
                t = (qp[..., 0] * S[..., 1] - qp[..., 1] * S[..., 0]) / rxs
                u = (qp[..., 0] * R[..., 1] - qp[..., 1] * R[..., 0]) / rxs
            hit = (rxs != 0) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
            for a, b in zip(*np.nonzero(hit)):
                ta, ub = t[a, b], u[a, b]
                i0, j0 = iL[sl[a]], iT[st[b]]
                i1, j1 = iL[sl[a] + 1], iT[st[b] + 1]
                dl = dist[i0] + ta * (dist[i1] - dist[i0])
                dt = dist[j0] + ub * (dist[j1] - dist[j0])
                vl = _value_at(*valued[L], dl)
                vt = _value_at(*valued[T], dt)
                rows.append({
                    "line": L, "tie": T,
                    "x": p[a, 0] + ta * r[a, 0], "y": p[a, 1] + ta * r[a, 1],
                    "line_value": vl, "tie_value": vt, "misfit": vt - vl,
                    "line_distance": dl, "tie_distance": dt,
                })
    cols = ["line", "tie", "x", "y", "line_value", "tie_value", "misfit", "line_distance", "tie_distance"]
    out = pd.DataFrame(rows, columns=cols)
    if len(out):
        # A crossover exactly on a shared station vertex is found by both adjacent
        # segments of each line: keep one per (line, tie, position).
        tol = 1e-6 * max(np.nanmax(np.abs(x)), 1.0)
        key = pd.DataFrame({"line": out.line, "tie": out.tie, "kx": np.round(out.x / tol), "ky": np.round(out.y / tol)})
        out = out.loc[~key.duplicated()].reset_index(drop=True)
    in_gap = ~np.isfinite(out.misfit.to_numpy(float))
    out = out.loc[~in_gap].reset_index(drop=True)
    out.attrs["skipped_in_gaps"] = int(in_gap.sum())
    return out


def network_parts(xo: pd.DataFrame) -> int:
    """Number of separate networks the crossovers form: groups of lines and ties
    joined by crossovers, with no crossover between one group and another."""
    if len(xo) == 0:
        return 0
    names = pd.unique(pd.concat([xo.line, xo.tie], ignore_index=True))
    col = {k: i for i, k in enumerate(names)}
    rows = np.array([col[k] for k in xo.line])
    cols = np.array([col[k] for k in xo.tie])
    graph = coo_matrix((np.ones(rows.size), (rows, cols)), shape=(len(names), len(names)))
    return int(connected_components(graph, directed=False)[0])


def level_lines(
    x, y, values, line_ids, line_type: dict, method: str = "network_robust",
) -> tuple[np.ndarray, pd.DataFrame, pd.DataFrame, dict]:
    """Return (levelled_values, crossovers, per-line corrections table, report)."""
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    v = np.asarray(values, float)
    xo = find_crossovers(x, y, v, line_ids, line_type)
    groups = line_groups(line_ids)
    dist = along_line_distance(x, y, line_ids)
    correction = np.zeros(v.size)
    rows = []
    report: dict = {"method": method, "crossovers": int(len(xo)),
                    "crossovers_skipped_in_gaps": int(xo.attrs.get("skipped_in_gaps", 0)),
                    "network_parts": network_parts(xo)}
    if len(xo) == 0:
        report["warning"] = "No crossovers found: check line/tie classification."
        return v.copy(), xo, pd.DataFrame(columns=["line", "type", "n_crossovers", "correction"]), report

    if method in ("ties_fixed_constant", "ties_fixed_linear"):
        for k, idx in groups.items():
            if line_type.get(k) != "line":
                rows.append({"line": k, "type": line_type.get(k), "n_crossovers": int(((xo.tie == k)).sum()),
                             "correction": 0.0, "slope_per_unit": 0.0})
                continue
            sub = xo[xo.line == k]
            if len(sub) == 0:
                rows.append({"line": k, "type": "line", "n_crossovers": 0, "correction": np.nan,
                             "slope_per_unit": np.nan})
                continue
            m = sub.misfit.to_numpy()
            d = sub.line_distance.to_numpy()
            if method == "ties_fixed_linear" and len(sub) >= 2 and np.ptp(d) > 0:
                b, a = np.polyfit(d, m, 1)
                dd = np.clip(dist[idx], d.min(), d.max())
                correction[idx] = a + b * dd
                rows.append({"line": k, "type": "line", "n_crossovers": len(sub),
                             "correction": float(np.mean(correction[idx])), "slope_per_unit": float(b)})
            else:
                c = float(np.median(m))
                correction[idx] = c
                rows.append({"line": k, "type": "line", "n_crossovers": len(sub), "correction": c,
                             "slope_per_unit": 0.0})
    else:  # network adjustments
        names = list(groups)
        col = {k: i for i, k in enumerate(names)}
        n_eq = len(xo)
        r_idx = np.concatenate([np.arange(n_eq), np.arange(n_eq)])
        c_idx = np.concatenate([[col[k] for k in xo.line], [col[k] for k in xo.tie]])
        vals = np.concatenate([np.ones(n_eq), -np.ones(n_eq)])
        tie_cols = [col[k] for k in names if line_type.get(k) == "tie"]
        w = 1e3
        r_idx = np.concatenate([r_idx, np.full(len(tie_cols), n_eq)])
        c_idx = np.concatenate([c_idx, tie_cols])
        vals = np.concatenate([vals, np.full(len(tie_cols), w / max(len(tie_cols), 1))])
        A = coo_matrix((vals, (r_idx, c_idx)), shape=(n_eq + 1, len(names))).tocsr()
        rhs = np.concatenate([xo.misfit.to_numpy(), [0.0]])
        if method == "network_robust":
            sol, weights, info = _huber_network(A, rhs, n_eq)
            xo = xo.copy()
            xo["weight"] = weights
            report.update(info)
        else:
            sol = lsqr(A, rhs, atol=1e-12, btol=1e-12)[0]
        involved = set(xo.line) | set(xo.tie)
        for k, idx in groups.items():
            c = float(sol[col[k]]) if k in involved else np.nan
            if np.isfinite(c):
                correction[idx] = c
            rows.append({"line": k, "type": line_type.get(k), "n_crossovers":
                         int(((xo.line == k) | (xo.tie == k)).sum()), "correction": c, "slope_per_unit": 0.0})

    levelled = v + correction
    # residual misfits after levelling
    corr_at = {}
    for i, rec in xo.iterrows():
        cl = _correction_at(rec.line, rec.line_distance, groups, dist, correction)
        ct = _correction_at(rec.tie, rec.tie_distance, groups, dist, correction)
        corr_at[i] = (rec.tie_value + ct) - (rec.line_value + cl)
    xo = xo.copy()
    xo["misfit_after"] = pd.Series(corr_at)
    report.update(
        misfit_rms_before=float(np.sqrt(np.mean(xo.misfit**2))),
        misfit_rms_after=float(np.sqrt(np.mean(xo.misfit_after**2))),
        misfit_median_abs_before=float(np.median(np.abs(xo.misfit))),
        misfit_median_abs_after=float(np.median(np.abs(xo.misfit_after))),
        lines_without_crossovers=[str(r["line"]) for r in rows if r["type"] == "line" and r["n_crossovers"] == 0],
    )
    table = pd.DataFrame(rows)
    # Median misfit (tie - line) of each line's and each tie's crossovers, before
    # and after: a tie far from zero after a ties-fixed levelling is a tie that
    # disagrees with the others.
    for when, col in (("before", "misfit"), ("after", "misfit_after")):
        med = pd.concat([xo.groupby("line")[col].median(), xo.groupby("tie")[col].median()])
        med = med[~med.index.duplicated()]
        table[f"median_misfit_{when}"] = table["line"].map(med).astype(float)
    return levelled, xo, table, report


#: Huber's tuning constant: 95 % efficiency when the misfits are Gaussian.
HUBER_K = 1.345


def _huber_network(A, rhs, n_eq: int, max_iter: int = 50):
    """Network adjustment with Huber weights by iteratively reweighted least squares.

    Each pass solves the weighted least-squares problem, then gives every
    crossover the weight w = min(1, k·s/|r|): r is its misfit left after
    levelling, s = 1.4826·median|r| a robust scale (taken about zero, as the
    misfits after levelling should be) and k = HUBER_K. A crossover within k·s
    keeps full weight; a larger one counts only as much as one k·s away, so a
    few bad crossovers cannot pull a line far. The gauge row keeps weight 1.
    s is kept above 1e-6 of the largest misfit: on noise-free data the misfits
    left go to zero, and the weights would otherwise follow round-off.
    Returns (solution, weights, report entries).
    """
    weights = np.ones(n_eq)
    sol = np.zeros(A.shape[1])
    floor = 1e-6 * max(float(np.max(np.abs(rhs[:n_eq]))), 1e-12)
    scale = np.nan
    it = 0
    for it in range(1, max_iter + 1):
        sw = diags(np.concatenate([np.sqrt(weights), [1.0]]))
        new = lsqr(sw @ A, sw @ rhs, atol=1e-12, btol=1e-12)[0]
        change = float(np.max(np.abs(new - sol)))
        sol = new
        r = rhs[:n_eq] - A[:n_eq] @ sol
        scale = max(1.4826 * float(np.median(np.abs(r))), floor)
        weights = np.minimum(1.0, HUBER_K * scale / np.maximum(np.abs(r), 1e-300))
        if it > 1 and change <= 1e-6 * (1.0 + float(np.max(np.abs(sol)))):
            break
    return sol, weights, {"robust_scale": scale, "robust_iterations": it,
                          "crossovers_downweighted": int(np.sum(weights < 1.0))}


def _correction_at(line, distance, groups, dist, correction):
    idx = groups[line]
    return float(np.interp(distance, dist[idx], correction[idx])) if idx.size > 1 else float(correction[idx[0]])
