"""Detection and exact gridding of points that already lie on a regular lattice.

Gridded products (e.g. national aeromagnetic grids) are often delivered as
X, Y, Z text files: one row per grid node. Interpolating such data again with
minimum curvature or triangulation is wasteful and slightly smooths the values.
If the points lie on a regular lattice, each value can be placed on its node
*exactly*, with no interpolation; missing nodes simply remain no-data.
"""

from __future__ import annotations

import numpy as np


def _axis(v: np.ndarray, tolerance: float):
    """Lattice parameters along one axis, robust to small coordinate noise.

    Sorted unique coordinates are grouped into clusters (columns/rows) by splitting
    at gaps larger than half the typical inter-cluster gap; the spacing is the
    median distance between cluster centres. Every point must then lie within
    ``tolerance`` × spacing of a node.
    """
    u = np.unique(np.round(v, 6))
    if u.size < 2:
        return None
    d = np.diff(u)
    big = d[d > 0.1 * d.max()]
    split = d > 0.5 * float(np.median(big))
    labels = np.concatenate([[0], np.cumsum(split)])
    centres = np.bincount(labels, weights=u) / np.bincount(labels)
    if centres.size < 2:
        return None
    step = float(np.median(np.diff(centres)))
    if step <= 0:
        return None
    # Refine from the full span: coordinates printed with few decimals (2.71667, 2.75000 ...)
    # make individual gaps alternate (0.03333 / 0.03334); their median would accumulate
    # a drift of several % of the spacing across hundreds of nodes.
    n_steps = int(np.rint((centres[-1] - centres[0]) / step))
    if n_steps > 0:
        step = float((centres[-1] - centres[0]) / n_steps)
    u = centres
    k = (v - u[0]) / step
    off = np.abs(k - np.rint(k))
    if off.max() > tolerance:
        return None
    n = int(np.rint((u[-1] - u[0]) / step)) + 1
    return float(u[0]), step, n, np.rint(k).astype(np.int64), float(off.max())


def regular_lattice(x, y, tolerance: float = 0.01) -> dict | None:
    """Return the lattice parameters if every point lies within ``tolerance``
    (fraction of the spacing) of a regular rectangular lattice, else ``None``.

    Result keys: x0, y0, dx, dy, nx, ny, i (row index), j (column index),
    filled_fraction, max_offset (fraction of spacing), square (dx ≈ dy).
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 4:
        return None
    ax = _axis(x[ok], tolerance)
    ay = _axis(y[ok], tolerance)
    if ax is None or ay is None:
        return None
    x0, dx, nx, j, ox = ax
    y0, dy, ny, i, oy = ay
    nodes = np.unique(i * nx + j).size
    return {
        "x0": x0, "y0": y0, "dx": dx, "dy": dy, "nx": nx, "ny": ny, "i": i, "j": j,
        "filled_fraction": nodes / (nx * ny), "max_offset": max(ox, oy),
        "square": abs(dx - dy) <= 1e-3 * max(dx, dy), "n_points": int(ok.sum()),
    }


#: Minimum fraction of lattice nodes holding a value before points are taken to be
#: a gridded product. Line surveys whose stations happen to fall on a regular
#: lattice fill only about station spacing / line spacing of it (often 5–20 %).
GRID_EXPORT_MIN_FILL = 0.5


def looks_like_grid_export(lat: dict | None) -> bool:
    """True when a :func:`regular_lattice` result describes a grid delivered as
    points: square cells and most nodes filled (not a line survey on a lattice)."""
    return bool(lat is not None and lat["square"] and lat["filled_fraction"] >= GRID_EXPORT_MIN_FILL)


def lattice_to_grid(i: np.ndarray, j: np.ndarray, v: np.ndarray, nx: int, ny: int) -> tuple[np.ndarray, int]:
    """Place values on nodes (row i, column j); duplicates are averaged; NaN values
    are ignored. Returns (grid, number_of_duplicate_points)."""
    v = np.asarray(v, float)
    good = np.isfinite(v)
    flat = i[good] * nx + j[good]
    s = np.zeros(nx * ny)
    c = np.zeros(nx * ny)
    np.add.at(s, flat, v[good])
    np.add.at(c, flat, 1.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        g = np.where(c > 0, s / c, np.nan)
    return g.reshape(ny, nx), int((c > 1).sum())
