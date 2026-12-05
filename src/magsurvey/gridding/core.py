r"""Gridding of scattered/line survey data onto a regular grid.

Methods
-------
``nearest``
    Value of the nearest observation. Honest but blocky; useful for QC.
``linear`` / ``cubic``
    Delaunay-triangulation interpolation (SciPy ``griddata``; cubic =
    Clough–Tocher C¹ scheme). Undefined (NaN) outside the convex hull of the data.
    Cubic can overshoot near steep gradients.
``idw``
    Inverse distance weighting, :math:`\hat u = \sum w_i d_i / \sum w_i`,
    :math:`w_i = r_i^{-p}`, over the ``k`` nearest points within
    ``search_radius``. Produces "bull's-eye" artefacts around isolated points.
``minimum_curvature``
    Smoothest surface that (nearly) honours the data: minimises

    .. math::

        J(u) = \sum_i (\mathcal{B}u - d_i)^2 +
        \lambda\left[(1-T)\iint (u_{xx}^2 + 2u_{xy}^2 + u_{yy}^2) + T \iint |\nabla u|^2\right]

    where :math:`\mathcal{B}` is bilinear interpolation of the grid to each datum.
    The bending-energy term is the thin-plate functional, whose interior
    Euler–Lagrange equation is the biharmonic equation :math:`\nabla^4 u = 0` used by
    Briggs (1974); the gradient term adds **tension** T∈[0,1) as in Smith & Wessel
    (1990), which suppresses overshoots and spurious extrema between widely
    spaced lines. λ (``smoothing``) trades data fit against smoothness; small λ
    → near-interpolation. Free (natural) edge conditions apply. Solved as a sparse
    least-squares problem (direct solver for ≤ ``direct_limit`` nodes; otherwise
    coarse-to-fine conjugate gradients, with the achieved residual reported).

Honesty about extrapolation
---------------------------
Every method is followed by **blanking**: nodes farther than ``blank_distance``
from the nearest observation are set to no-data (NaN). The default blanking
distance is 2 × the median nearest-neighbour distance between observations or
the cell size, whichever is larger, but for line data it should normally be
about one line spacing. The fraction of blanked nodes is reported.

Cell size
---------
A common rule of thumb for line surveys is a cell of ¼–⅕ of the line spacing
(e.g. Reeves, 2005); finer cells do not add information across lines, and
coarser cells alias along-line detail. :func:`suggest_cell_size` implements
this rule.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.interpolate import griddata
from scipy.sparse.linalg import cg, spsolve
from scipy.spatial import cKDTree

from magsurvey.qc.lines import classify_lines, estimate_line_spacing

METHODS = ("nearest", "linear", "cubic", "idw", "minimum_curvature")


@dataclass(frozen=True)
class GridSpec:
    x0: float
    y0: float
    nx: int
    ny: int
    dx: float
    dy: float

    @classmethod
    def from_extent(cls, xmin, xmax, ymin, ymax, cell: float, cell_y: float | None = None,
                    margin: float = 0.0, snap: bool = True) -> "GridSpec":
        if cell <= 0:
            raise ValueError("Cell size must be positive")
        cy = cell if cell_y is None else cell_y
        xmin, xmax, ymin, ymax = xmin - margin, xmax + margin, ymin - margin, ymax + margin
        if snap:
            x0 = np.floor(xmin / cell) * cell
            y0 = np.floor(ymin / cy) * cy
        else:
            x0, y0 = xmin, ymin
        nx = int(np.ceil((xmax - x0) / cell - 1e-9)) + 1
        ny = int(np.ceil((ymax - y0) / cy - 1e-9)) + 1
        return cls(float(x0), float(y0), max(nx, 2), max(ny, 2), float(cell), float(cy))

    @property
    def x(self) -> np.ndarray:
        return self.x0 + self.dx * np.arange(self.nx)

    @property
    def y(self) -> np.ndarray:
        return self.y0 + self.dy * np.arange(self.ny)

    @property
    def size(self) -> int:
        return self.nx * self.ny

    def mesh(self):
        return np.meshgrid(self.x, self.y)


def suggest_cell_size(x, y, line_ids=None) -> tuple[float, str]:
    """Suggested cell size and the reasoning behind it."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    if line_ids is not None:
        ids = np.asarray(line_ids)[ok]
        types = classify_lines(x[ok], y[ok], ids)
        spacing = estimate_line_spacing(x[ok], y[ok], ids, types)
        if np.isfinite(spacing) and spacing > 0:
            return spacing / 4.0, f"1/4 of the estimated line spacing ({spacing:.4g})"
    pts = np.unique(np.column_stack([x[ok], y[ok]]), axis=0)
    if len(pts) < 2:
        raise ValueError("Need at least two distinct positions")
    d, _ = cKDTree(pts).query(pts, k=2)
    nn = float(np.median(d[:, 1]))
    return nn, f"median nearest-neighbour station distance ({nn:.4g})"


def aggregate_points(x, y, v, mode: str = "mean", cell: float | None = None, spec: GridSpec | None = None):
    """Merge duplicate positions (mode 'mean') or reduce to one value per grid
    cell (``block_mean`` / ``block_median``) before interpolation."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    v = np.asarray(v, float)
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(v)
    df = pd.DataFrame({"x": x[ok], "y": y[ok], "v": v[ok]})
    if mode in ("block_mean", "block_median"):
        assert spec is not None
        df["i"] = np.rint((df.y - spec.y0) / spec.dy).astype(int)
        df["j"] = np.rint((df.x - spec.x0) / spec.dx).astype(int)
        agg = "mean" if mode == "block_mean" else "median"
        g = df.groupby(["i", "j"]).agg(x=("x", "mean"), y=("y", "mean"), v=("v", agg)).reset_index()
        return g.x.to_numpy(), g.y.to_numpy(), g.v.to_numpy()
    g = df.groupby(["x", "y"], sort=False)["v"].mean().reset_index()
    return g.x.to_numpy(), g.y.to_numpy(), g.v.to_numpy()


def distance_to_data(spec: GridSpec, x, y) -> np.ndarray:
    tree = cKDTree(np.column_stack([x, y]))
    X, Y = spec.mesh()
    d, _ = tree.query(np.column_stack([X.ravel(), Y.ravel()]), k=1)
    return d.reshape(spec.ny, spec.nx)


def default_blank_distance(x, y, spec: GridSpec) -> float:
    pts = np.column_stack([x, y])
    if len(pts) < 2:
        return 2 * max(spec.dx, spec.dy)
    d, _ = cKDTree(pts).query(pts, k=2)
    return float(max(2 * np.median(d[:, 1]), 2 * max(spec.dx, spec.dy)))


# ---------------------------------------------------------------------------
# Interpolators
# ---------------------------------------------------------------------------


def grid_nearest(spec, x, y, v):
    X, Y = spec.mesh()
    _, i = cKDTree(np.column_stack([x, y])).query(np.column_stack([X.ravel(), Y.ravel()]), k=1)
    return v[i].reshape(spec.ny, spec.nx)


def grid_delaunay(spec, x, y, v, method):
    X, Y = spec.mesh()
    return griddata(np.column_stack([x, y]), v, (X, Y), method=method)


def grid_idw(spec, x, y, v, power=2.0, k=12, search_radius=None):
    X, Y = spec.mesh()
    q = np.column_stack([X.ravel(), Y.ravel()])
    k = min(k, len(x))
    d, i = cKDTree(np.column_stack([x, y])).query(
        q, k=k, distance_upper_bound=np.inf if search_radius is None else search_radius)
    if k == 1:
        d, i = d[:, None], i[:, None]
    valid = np.isfinite(d)
    i = np.where(valid, i, 0)
    exact = d < 1e-12
    with np.errstate(divide="ignore"):
        w = np.where(valid, 1.0 / np.maximum(d, 1e-12) ** power, 0.0)
    vals = v[i]
    out = (w * vals).sum(axis=1) / np.where(w.sum(axis=1) > 0, w.sum(axis=1), np.nan)
    has_exact = exact.any(axis=1)
    out[has_exact] = vals[has_exact, np.argmax(exact[has_exact], axis=1)]
    return out.reshape(spec.ny, spec.nx)


def _bilinear_operator(spec, x, y):
    fx = np.clip((x - spec.x0) / spec.dx, 0, spec.nx - 1)
    fy = np.clip((y - spec.y0) / spec.dy, 0, spec.ny - 1)
    j0 = np.clip(np.floor(fx).astype(int), 0, spec.nx - 2)
    i0 = np.clip(np.floor(fy).astype(int), 0, spec.ny - 2)
    tx, ty = fx - j0, fy - i0
    n = x.size
    # Each row has exactly four entries, in increasing column order: build the CSR
    # arrays directly (no coordinate triplets), which matters for millions of points.
    itype = np.int32 if spec.size < 2**31 - 1 and 4 * n < 2**31 - 1 else np.int64
    base = (i0 * spec.nx + j0).astype(itype)
    cols = np.column_stack([base, base + 1, base + spec.nx, base + spec.nx + 1]).ravel()
    vals = np.column_stack([(1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty]).ravel()
    indptr = np.arange(0, 4 * n + 1, 4, dtype=itype)
    return sp.csr_matrix((vals, cols, indptr), shape=(n, spec.size))


def _diff_ops(ny, nx, ratio):
    """Bending (Dxx, Dyy, sqrt(2) Dxy) and gradient (Dx, Dy) operators in index
    units, with y differences scaled by ratio = dx/dy for anisotropic cells."""
    N = ny * nx
    idx = np.arange(N).reshape(ny, nx)

    def op(cols_list, coefs):
        m = cols_list[0].size
        r = np.tile(np.arange(m), len(cols_list))
        c = np.concatenate(cols_list)
        v = np.concatenate([np.full(m, cf) for cf in coefs])
        return sp.csr_matrix((v, (r, c)), shape=(m, N))

    dxx = op([idx[:, :-2].ravel(), idx[:, 1:-1].ravel(), idx[:, 2:].ravel()], [1, -2, 1])
    dyy = op([idx[:-2, :].ravel(), idx[1:-1, :].ravel(), idx[2:, :].ravel()], [1, -2, 1]) * ratio**2
    dxy = op([idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()],
             [1, -1, -1, 1]) * (np.sqrt(2) * ratio)
    dx = op([idx[:, :-1].ravel(), idx[:, 1:].ravel()], [-1, 1])
    dy = op([idx[:-1, :].ravel(), idx[1:, :].ravel()], [-1, 1]) * ratio
    return sp.vstack([dxx, dyy, dxy]).tocsr(), sp.vstack([dx, dy]).tocsr()


def _mc_system(spec, x, y, v, smoothing, tension):
    B = _bilinear_operator(spec, x, y)
    C, G = _diff_ops(spec.ny, spec.nx, spec.dx / spec.dy)
    A = (B.T @ B) + smoothing * ((1 - tension) * (C.T @ C) + tension * (G.T @ G))
    rhs = B.T @ v
    return A.tocsr(), rhs


def grid_minimum_curvature(spec, x, y, v, smoothing=1e-2, tension=0.25, direct_limit=300_000,
                           cg_maxiter=2000, cg_rtol=1e-8):
    """Minimum-curvature (thin-plate with tension) gridding. Returns (grid, info)."""
    if not (0 <= tension < 1):
        raise ValueError("tension must be in [0, 1)")
    if smoothing <= 0:
        raise ValueError("smoothing must be positive")
    mean = float(np.mean(v))
    vv = v - mean
    info = {"solver": "", "nodes": spec.size}
    if spec.size <= direct_limit:
        A, rhs = _mc_system(spec, x, y, vv, smoothing, tension)
        u = spsolve(A.tocsc(), rhs)
        info["solver"] = "direct (SuperLU)"
    else:
        # coarse-to-fine: solve a coarser grid, interpolate, refine with CG
        coarse = GridSpec(spec.x0, spec.y0, (spec.nx + 1) // 2 + 1, (spec.ny + 1) // 2 + 1,
                          spec.dx * 2, spec.dy * 2)
        uc, _ = grid_minimum_curvature(coarse, x, y, vv, smoothing, tension, direct_limit, cg_maxiter, cg_rtol)
        from scipy.interpolate import RegularGridInterpolator
        f = RegularGridInterpolator((coarse.y, coarse.x), uc, bounds_error=False, fill_value=None)
        X, Y = spec.mesh()
        u0 = f(np.column_stack([Y.ravel(), X.ravel()]))
        A, rhs = _mc_system(spec, x, y, vv, smoothing, tension)
        diag = A.diagonal()
        M = sp.diags(1.0 / np.where(diag > 0, diag, 1.0))
        u, status = cg(A, rhs, x0=u0, rtol=cg_rtol, maxiter=cg_maxiter, M=M)
        res = float(np.linalg.norm(A @ u - rhs) / max(np.linalg.norm(rhs), 1e-300))
        info.update(solver="coarse-to-fine conjugate gradients", cg_status=int(status),
                    relative_residual=res)
    u = np.asarray(u).reshape(spec.ny, spec.nx) + mean
    B = _bilinear_operator(spec, x, y)
    resid = B @ u.ravel() - v
    info.update(data_rms_misfit=float(np.sqrt(np.mean(resid**2))),
                data_max_abs_misfit=float(np.max(np.abs(resid))),
                smoothing=smoothing, tension=tension)
    return u, info


def grid_data(
    x, y, v, spec: GridSpec, *, method: str = "minimum_curvature", blank_distance: float | None = None,
    aggregate: str = "mean", **kw,
) -> tuple[np.ndarray, dict]:
    """Grid scattered values and blank nodes far from data. Returns (grid, info)."""
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    xa, ya, va = aggregate_points(x, y, v, aggregate, spec=spec)
    if xa.size < 3:
        raise ValueError("At least three valid observations are required for gridding")
    info: dict = {"method": method, "points_used": int(xa.size), "aggregate": aggregate,
                  "points_input": int(np.isfinite(np.asarray(v, float)).sum())}
    if method == "nearest":
        g = grid_nearest(spec, xa, ya, va)
    elif method in ("linear", "cubic"):
        g = grid_delaunay(spec, xa, ya, va, method)
    elif method == "idw":
        g = grid_idw(spec, xa, ya, va, kw.get("power", 2.0), int(kw.get("neighbours", 12)),
                     kw.get("search_radius"))
    else:
        g, mc = grid_minimum_curvature(spec, xa, ya, va, kw.get("smoothing", 1e-2), kw.get("tension", 0.25))
        info.update(mc)
    if blank_distance is None:
        blank_distance = default_blank_distance(xa, ya, spec)
    dist = distance_to_data(spec, xa, ya)
    blank = dist > blank_distance
    hull_nan = ~np.isfinite(g) & ~blank
    g = np.where(blank, np.nan, g)
    info.update(blank_distance=float(blank_distance), blanked_fraction=float(blank.mean()),
                undefined_fraction=float(hull_nan.mean()),
                valid_fraction=float(np.isfinite(g).mean()),
                max_distance_to_data_in_valid_nodes=float(np.nanmax(np.where(np.isfinite(g), dist, np.nan)))
                if np.isfinite(g).any() else float("nan"))
    return g, info
