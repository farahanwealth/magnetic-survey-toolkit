r"""Equivalent sources: gridding with a physical model of the field.

Principle
---------
A potential field above its sources is harmonic, so it can be reproduced by a
layer of fictitious sources below the observations (Dampney, 1969). Here the
sources are points, each contributing :math:`c_j / r`, where *r* is its distance
to the observation point:

.. math::  T(\mathbf p) \approx \sum_{j=1}^{m} \frac{c_j}{\lvert \mathbf p - \mathbf q_j \rvert}.

The coefficients :math:`c_j` are fitted to the observations by damped least
squares. The fitted sources then give the field **anywhere above them**: on a
regular grid, and at a constant height even when the readings were taken at
different heights (drape surveys, ground surveys over topography, merged
surveys). Because the model is harmonic, the grid is a field that could exist,
not just a smooth surface through the points (Cordell, 1992).

Sources, depth and damping
--------------------------
This follows Harmonica's ``EquivalentSources`` (Fatiando a Terra Project):

* one source per block of ``spacing``, below the block median of the
  observation positions (block-averaged sources; Soler & Uieda, 2021);
* at ``depth`` below that median height; by default 4.5 times the mean
  distance between neighbouring sources, Harmonica's default. Deeper sources
  give a smoother field; shallower ones follow short wavelengths and noise;
* the Jacobian columns are scaled to unit variance before solving
  :math:`(\tilde A^T \tilde A + \alpha I)\,\tilde c = \tilde A^T d`, so the
  damping α is dimensionless. α is chosen by spatial-block cross-validation
  unless given: whole blocks of data are left out in turn and predicted from
  the rest, which tests the grid *between* lines as well as on them.

Assumptions and limitations
---------------------------
* The field must be harmonic above the source layer: a total-field anomaly
  (main field removed), not the absolute total field, whose core-field part
  cannot be represented by shallow sources.
* Heights must share one vertical reference and the coordinates' unit.
* Predicting below the lowest observation is downward continuation and
  amplifies noise; the output height should be at or above the observations.
* The solver forms a dense m × m matrix, so the number of sources is limited
  (``MAX_SOURCES``); for larger surveys the source spacing is increased, which
  smooths wavelengths shorter than about twice that spacing. Gradient-boosted
  equivalent sources (Soler & Uieda, 2021) remove this limit and are on the
  roadmap.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from scipy import linalg
from scipy.spatial import cKDTree

#: Largest number of sources solved densely (the normal matrix is m × m).
MAX_SOURCES = 4000
#: Damping values tried by cross-validation (the Jacobian is scaled, so α is dimensionless).
DAMPINGS = (1e-4, 1e-3, 1e-2, 1e-1, 1.0, 10.0)
#: Kernel entries per chunk (about 16 MB of float64).
CHUNK_ENTRIES = 2_000_000


def block_positions(x, y, z, spacing: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Block-median positions (x, y, z): one per block of ``spacing`` that holds data."""
    x, y, z = (np.asarray(a, float) for a in (x, y, z))
    i = np.floor((y - y.min()) / spacing).astype(np.int64)
    j = np.floor((x - x.min()) / spacing).astype(np.int64)
    g = pd.DataFrame({"i": i, "j": j, "x": x, "y": y, "z": z}).groupby(["i", "j"], sort=True).median()
    return g.x.to_numpy(), g.y.to_numpy(), g.z.to_numpy()


def default_depth(sx, sy) -> float:
    """4.5 × the mean distance from each source to its nearest neighbour (Harmonica's default)."""
    pts = np.column_stack([sx, sy])
    if len(pts) < 2:
        raise ValueError("need at least two sources to choose a depth")
    d, _ = cKDTree(pts).query(pts, k=2)
    return 4.5 * float(np.mean(d[:, 1]))


def kernel(px, py, pz, sx, sy, sz) -> np.ndarray:
    """The (n, m) matrix of 1 / distance between points p and sources s."""
    dx = px[:, None] - sx[None, :]
    dy = py[:, None] - sy[None, :]
    dz = pz[:, None] - sz[None, :]
    return 1.0 / np.sqrt(dx * dx + dy * dy + dz * dz)


def _rows_per_chunk(m: int) -> int:
    return max(1, CHUNK_ENTRIES // max(m, 1))


def _accumulate(px, py, pz, v, src):
    """A^T A, A^T v, column sums and column sums of squares, over row chunks."""
    m = src[0].size
    AtA = np.zeros((m, m))
    Atv = np.zeros(m)
    s1 = np.zeros(m)
    s2 = np.zeros(m)
    step = _rows_per_chunk(m)
    for a in range(0, px.size, step):
        b = slice(a, a + step)
        A = kernel(px[b], py[b], pz[b], *src)
        AtA += A.T @ A
        Atv += A.T @ v[b]
        s1 += A.sum(axis=0)
        s2 += (A * A).sum(axis=0)
    return AtA, Atv, s1, s2


def _scale(s1, s2, n) -> np.ndarray:
    """Column standard deviations (population), as scikit-learn's StandardScaler."""
    var = np.maximum(s2 / n - (s1 / n) ** 2, 0.0)
    sd = np.sqrt(var)
    return np.where(sd > 0, sd, 1.0)


def _solve(AtA, Atv, scale, damping: float) -> np.ndarray:
    M = AtA / np.outer(scale, scale)
    M[np.diag_indices_from(M)] += damping
    rhs = Atv / scale
    try:
        w = linalg.solve(M, rhs, assume_a="pos", check_finite=False)
    except linalg.LinAlgError:
        w = linalg.lstsq(M, rhs, check_finite=False)[0]
    return w / scale


def predict(px, py, pz, src, coefs, threads: int | None = None) -> np.ndarray:
    """The field of the sources at the points p, computed in chunks in parallel."""
    px, py, pz = (np.asarray(a, float).ravel() for a in (px, py, pz))
    out = np.empty(px.size)
    step = _rows_per_chunk(src[0].size)
    starts = range(0, px.size, step)

    def one(a):
        b = slice(a, a + step)
        out[b] = kernel(px[b], py[b], pz[b], *src) @ coefs

    with ThreadPoolExecutor(max_workers=threads or min(8, os.cpu_count() or 1)) as pool:
        list(pool.map(one, starts))
    return out


def _fold_ids(x, y, block: float, k: int, seed: int) -> np.ndarray:
    i = np.floor((y - y.min()) / block).astype(np.int64)
    j = np.floor((x - x.min()) / block).astype(np.int64)
    key = i * (j.max() + 1) + j
    uniq, inv = np.unique(key, return_inverse=True)
    perm = np.random.default_rng(seed).permutation(uniq.size)
    return (perm % k)[inv]


def choose_damping(x, y, z, v, src, dampings=DAMPINGS, *, folds: int = 5, block: float, seed: int = 0,
                   full=None) -> tuple[float, pd.DataFrame]:
    """Spatial-block K-fold cross-validation of the damping. Blocks of size
    ``block`` are assigned at random to ``folds`` folds; each fold is predicted
    from the others. Returns (best damping, table of damping vs RMS error)."""
    AtA, Atv, s1, s2 = full if full is not None else _accumulate(x, y, z, v, src)
    scale = _scale(s1, s2, x.size)
    fid = _fold_ids(x, y, block, folds, seed)
    sq = np.zeros(len(dampings))
    count = 0
    for f in range(folds):
        test = fid == f
        if not test.any() or test.all():
            continue
        tA, tv, _, _ = _accumulate(x[test], y[test], z[test], v[test], src)
        for k, d in enumerate(dampings):
            c = _solve(AtA - tA, Atv - tv, scale, d)
            r = predict(x[test], y[test], z[test], src, c) - v[test]
            sq[k] += float(r @ r)
        count += int(test.sum())
    rms = np.sqrt(sq / max(count, 1))
    table = pd.DataFrame({"damping": dampings, "cv_rms_error": rms})
    return float(dampings[int(np.argmin(rms))]), table


def fit(x, y, z, v, src, damping: float | None = None, *, cv_block: float | None = None,
        progress=None) -> tuple[np.ndarray, dict, pd.DataFrame | None]:
    """Fit the source coefficients. ``damping=None`` chooses it by
    cross-validation. Returns (coefficients, info, cross-validation table)."""
    x, y, z, v = (np.asarray(a, float) for a in (x, y, z, v))
    if progress:
        progress(0.05, "forming the normal equations")
    full = _accumulate(x, y, z, v, src)
    table = None
    if damping is None:
        if x.size < 20:
            damping = 1e-2
        else:
            if progress:
                progress(0.3, "cross-validating the damping")
            if cv_block is None:
                cv_block = 2.0 * default_depth(src[0], src[1]) / 4.5
            damping, table = choose_damping(x, y, z, v, src, block=cv_block, full=full)
    scale = _scale(full[2], full[3], x.size)
    if progress:
        progress(0.6, "solving")
    coefs = _solve(full[0], full[1], scale, damping)
    resid = predict(x, y, z, src, coefs) - v
    info = {"damping": float(damping), "damping_chosen_by": "user" if table is None else "cross-validation",
            "data_rms_misfit": float(np.sqrt(np.mean(resid**2))), "data_max_abs_misfit": float(np.max(np.abs(resid))),
            "observations_fitted": int(x.size), "sources": int(src[0].size)}
    if table is not None:
        info["cv_rms_error"] = float(table.cv_rms_error.min())
    return coefs, info, table
