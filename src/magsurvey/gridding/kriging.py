r"""Ordinary kriging: gridding with a statistical model of spatial correlation.

Principle
---------
Kriging (Matheron, 1963) estimates the value at an unsampled point as a weighted
sum of nearby observations, :math:`\hat z_0 = \sum_i \lambda_i z_i`, with the
weights chosen so that the estimate is **unbiased** and its **error variance is
the smallest possible** for the assumed spatial correlation. The correlation is
described by the semivariogram

.. math::  \gamma(h) = \tfrac12\,\mathrm{E}\big[(z(\mathbf x + \mathbf h) - z(\mathbf x))^2\big],

half the expected squared difference between two values a distance *h* apart.
*Ordinary* kriging assumes an unknown mean that is constant within the search
neighbourhood; the weights then solve

.. math::

    \sum_j \lambda_j\,\gamma(\mathbf x_i - \mathbf x_j) + \mu = \gamma(\mathbf x_i - \mathbf x_0),
    \qquad \sum_j \lambda_j = 1,

and the kriging variance is
:math:`\sigma^2_{OK} = \sum_i \lambda_i\,\gamma(\mathbf x_i - \mathbf x_0) + \mu`
(Isaaks & Srivastava, 1989, ch. 12). Unlike the other gridding methods, kriging
therefore gives an estimate **and** its standard deviation at every node.

Variogram
---------
The experimental semivariogram is Matheron's estimator,
:math:`\hat\gamma(h_k) = \frac{1}{2N_k}\sum (z_i - z_j)^2` over the :math:`N_k`
pairs in lag bin *k*, computed from at most ``max_points`` randomly chosen
observations. A model is fitted by weighted least squares with Cressie's (1985)
weights, which give more weight to bins with many pairs and to short lags. The
models and their parameters follow PyKrige (``range`` is the *practical* range,
where the model reaches about 95 % of the sill; ``sill`` is the total sill,
nugget included):

* spherical:   :math:`c_0 + c\,(1.5\,h/a - 0.5\,(h/a)^3)` for :math:`h \le a`, else :math:`c_0 + c`;
* exponential: :math:`c_0 + c\,(1 - e^{-3h/a})`;
* gaussian:    :math:`c_0 + c\,(1 - e^{-(h / (4a/7))^2})`.

γ(0) = 0 by definition, so kriging honours the data exactly at observation
points even with a nugget; between them the variance is at least the nugget.
A fitted gaussian model keeps a nugget of at least ``GAUSSIAN_MIN_NUGGET`` of
the largest semivariance: without one its kriging equations are nearly singular
for closely spaced points.

Neighbourhood
-------------
Each node uses at most ``neighbours`` observations. Line data are dense along
the lines and sparse across them, so the nearest points all come from one line;
the **quadrant search** keeps at most ``per_quadrant`` nearest points from each
quadrant around the node, so neighbouring lines contribute too. The data should
first be reduced to about one value per cell (block mean): near-duplicate
points make the kriging system nearly singular and add no information.

Assumptions and limitations
---------------------------
* Second-order stationarity of the increments within a neighbourhood, and an
  isotropic variogram. Geological anisotropy (elongated anomalies) is not
  modelled.
* The kriging standard deviation measures uncertainty *under the fitted model*:
  it depends on the data geometry and the variogram, not on the values
  themselves. Cross-validation (leave one observation out, predict it, compare)
  checks whether the model's uncertainty is realistic: the standardised errors
  should have a mean near 0 and a standard deviation near 1.
* A potential field is smoother than most variogram models assume; kriging is
  most useful for irregularly sampled data (ground surveys, compilations) and
  where an uncertainty map is wanted. For dense line data minimum curvature is
  the usual choice.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy.optimize import least_squares
from scipy.spatial import cKDTree
from scipy.spatial.distance import pdist

MODELS = ("spherical", "exponential", "gaussian")

#: Relative regularisation added to the diagonal of each kriging system, so that
#: nearly coincident observations (or a gaussian model without nugget) do not
#: make it singular. It changes the weights by about this fraction of the sill.
JITTER = 1e-10
#: Smallest nugget fitted for the gaussian model, as a fraction of the largest
#: experimental semivariance (see :func:`fit_variogram`).
GAUSSIAN_MIN_NUGGET = 1e-4


@dataclass(frozen=True)
class Variogram:
    """An isotropic variogram model. ``sill`` includes the nugget; ``range`` is
    the practical range."""

    model: str
    nugget: float
    sill: float
    range: float

    def __post_init__(self):
        if self.model not in MODELS:
            raise ValueError(f"variogram model must be one of {MODELS}")
        if self.range <= 0:
            raise ValueError("the variogram range must be positive")
        if self.nugget < 0 or self.sill <= self.nugget:
            raise ValueError("the sill must be larger than the nugget, and the nugget at least 0")

    @property
    def partial_sill(self) -> float:
        return self.sill - self.nugget

    def __call__(self, h) -> np.ndarray:
        """γ(h) for h > 0 (the nugget is included; γ(0) = 0 is applied by the kriging code)."""
        h = np.asarray(h, float)
        c, a, c0 = self.partial_sill, self.range, self.nugget
        if self.model == "spherical":
            r = np.minimum(h / a, 1.0)
            return c0 + c * (1.5 * r - 0.5 * r**3)
        if self.model == "exponential":
            return c0 + c * (1.0 - np.exp(-3.0 * h / a))
        return c0 + c * (1.0 - np.exp(-((h / (a * 4.0 / 7.0)) ** 2)))

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Variogram estimation
# ---------------------------------------------------------------------------


def experimental_variogram(x, y, v, *, n_lags: int = 20, max_lag: float | None = None,
                           max_points: int = 3000, seed: int = 0) -> pd.DataFrame:
    """Matheron's semivariogram in ``n_lags`` equal bins up to ``max_lag``
    (default: a third of the data extent's diagonal). Uses at most ``max_points``
    observations, chosen at random with a fixed seed, so the result is
    reproducible. Returns lag (mean pair distance in the bin), gamma and pairs."""
    x, y, v = (np.asarray(a, float) for a in (x, y, v))
    n = x.size
    if n < 3:
        raise ValueError("at least three observations are needed for a variogram")
    if n > max_points:
        pick = np.random.default_rng(seed).choice(n, max_points, replace=False)
        x, y, v = x[pick], y[pick], v[pick]
    if max_lag is None:
        max_lag = float(np.hypot(np.ptp(x), np.ptp(y))) / 3.0
    if not max_lag > 0:
        raise ValueError("the observations do not span any distance")
    xy = np.column_stack([x, y])
    d = pdist(xy)
    g = 0.5 * pdist(v[:, None], "sqeuclidean")
    keep = (d > 0) & (d <= max_lag)
    d, g = d[keep], g[keep]
    edges = np.linspace(0.0, max_lag, n_lags + 1)
    b = np.clip(np.searchsorted(edges, d, side="right") - 1, 0, n_lags - 1)
    pairs = np.bincount(b, minlength=n_lags)
    with np.errstate(invalid="ignore", divide="ignore"):
        lag = np.bincount(b, weights=d, minlength=n_lags) / pairs
        gamma = np.bincount(b, weights=g, minlength=n_lags) / pairs
    df = pd.DataFrame({"lag": lag, "gamma": gamma, "pairs": pairs,
                       "bin_from": edges[:-1], "bin_to": edges[1:]})
    return df[df.pairs > 0].reset_index(drop=True)


def fit_variogram(exp: pd.DataFrame, model: str = "spherical", *, nugget: float | None = None,
                  sill: float | None = None, range_: float | None = None) -> tuple[Variogram, dict]:
    """Fit a variogram model to an experimental variogram by weighted least
    squares (Cressie, 1985): minimise :math:`\\sum_k N_k\\,(\\hat\\gamma_k/\\gamma(h_k) - 1)^2`.
    Parameters given explicitly are held fixed. Returns (variogram, info)."""
    if model not in MODELS:
        raise ValueError(f"variogram model must be one of {MODELS}")
    exp = exp[(exp.pairs >= 10) & np.isfinite(exp.gamma)] if (exp.pairs >= 10).sum() >= 3 else exp
    h = exp.lag.to_numpy(float)
    gh = exp.gamma.to_numpy(float)
    w = np.sqrt(exp.pairs.to_numpy(float))
    gmax = float(np.nanmax(gh))
    if not gmax > 0:
        raise ValueError("the observations do not vary: no variogram can be fitted")
    hmax = float(h.max())
    free = {"nugget": nugget is None, "sill": sill is None, "range": range_ is None}

    def unpack(p):
        it = iter(p)
        c0 = next(it) if free["nugget"] else nugget
        s = next(it) if free["sill"] else sill
        a = next(it) if free["range"] else range_
        return c0, s, a

    def resid(p):
        c0, s, a = unpack(p)
        s = max(s, c0 + 1e-12 * gmax)
        model_g = Variogram(model, c0, s, a)(h)
        return w * (gh / np.maximum(model_g, 1e-12 * gmax) - 1.0)

    lo, hi, best = [], [], None
    if free["nugget"]:
        # Without a nugget the gaussian model's kriging equations are numerically
        # unstable (its covariance matrix is nearly singular for close points).
        lo.append(GAUSSIAN_MIN_NUGGET * gmax if model == "gaussian" else 0.0)
        hi.append(gmax)
    if free["sill"]:
        lo.append(1e-9 * gmax)
        hi.append(4.0 * gmax)
    if free["range"]:
        lo.append(0.05 * hmax)
        hi.append(5.0 * hmax)
    if not lo:
        vg = Variogram(model, float(nugget), float(sill), float(range_))
        return vg, {"fitted": [], "weighted_rms": float(np.sqrt(np.mean(resid([]) ** 2)))}
    for a0 in (0.25, 0.5, 1.0, 2.0):  # several starting ranges; keep the best fit
        p0 = []
        if free["nugget"]:
            p0.append(min(0.05 * gmax, 0.5 * gh[0]))
        if free["sill"]:
            p0.append(gmax)
        if free["range"]:
            p0.append(a0 * hmax)
        p0 = np.clip(p0, np.array(lo) + 1e-12, np.array(hi) - 1e-12)
        r = least_squares(resid, p0, bounds=(lo, hi))
        if best is None or r.cost < best.cost:
            best = r
    c0, s, a = unpack(best.x)
    s = max(s, c0 + 1e-9 * gmax)
    vg = Variogram(model, float(c0), float(s), float(a))
    info = {"fitted": [k for k, f in free.items() if f], "weighted_rms": float(np.sqrt(np.mean(best.fun ** 2))),
            # no sill within the lag range: the variance keeps growing with distance (a trend)
            "reaches_sill_within_lags": bool(vg.range < 0.9 * hmax or not free["range"]),
            "max_lag": hmax}
    return vg, info


# ---------------------------------------------------------------------------
# Kriging
# ---------------------------------------------------------------------------


def _neighbours(tree, xd, yd, qx, qy, neighbours, per_quadrant, exclude=None):
    """Indices (B, K) of the observations used at each query point, and a mask of
    the slots that hold an observation (False = empty slot)."""
    n = xd.size
    quad = per_quadrant is not None and per_quadrant > 0
    k_cand = min(n, max(4 * neighbours, 64) if quad else neighbours + (1 if exclude is not None else 0))
    _, idx = tree.query(np.column_stack([qx, qy]), k=k_cand)
    idx = idx.reshape(len(qx), -1)
    keep = np.ones(idx.shape, bool)
    if exclude is not None:
        keep &= idx != exclude[:, None]
    if quad:
        q = (xd[idx] >= qx[:, None]).astype(np.int8) + 2 * (yd[idx] >= qy[:, None]).astype(np.int8)
        rank = np.zeros(idx.shape, np.int32)
        for k in range(4):  # rank of each candidate within its quadrant, nearest first
            m = (q == k) & keep
            rank = np.where(m, np.cumsum(m, axis=1) - 1, rank)
        keep &= rank < per_quadrant
    keep &= (np.cumsum(keep, axis=1) - 1) < neighbours
    K = int(min(neighbours, keep.sum(axis=1).max()))
    order = np.argsort(~keep, axis=1, kind="stable")[:, :K]
    return np.take_along_axis(idx, order, axis=1), np.take_along_axis(keep, order, axis=1)


def _solve_block(xd, yd, vd, qx, qy, sel, mask, vario):
    B, K = sel.shape
    px, py = xd[sel], yd[sel]
    tiny = 1e-9 * vario.range
    dij = np.hypot(px[:, :, None] - px[:, None, :], py[:, :, None] - py[:, None, :])
    G = np.where(dij > tiny, vario(dij), 0.0)
    pair = mask[:, :, None] & mask[:, None, :]
    G = np.where(pair, G, 0.0)
    eye = np.eye(K, dtype=bool)[None]
    G = G + np.where(eye & mask[:, :, None], JITTER * vario.sill, 0.0)
    G = G + np.where(eye & ~mask[:, :, None], 1.0, 0.0)  # empty slot: λ = 0
    A = np.zeros((B, K + 1, K + 1))
    A[:, :K, :K] = G
    A[:, :K, K] = mask
    A[:, K, :K] = mask
    d0 = np.hypot(px - qx[:, None], py - qy[:, None])
    g0 = np.where(mask & (d0 > tiny), vario(d0), 0.0)
    b = np.concatenate([g0, np.ones((B, 1))], axis=1)
    sol = np.linalg.solve(A, b[:, :, None])[:, :, 0]
    lam, mu = sol[:, :K], sol[:, K]
    est = np.sum(lam * vd[sel], axis=1)
    var = np.sum(lam * g0, axis=1) + mu
    return est, np.maximum(var, 0.0)


def ordinary_kriging(qx, qy, x, y, v, vario: Variogram, *, neighbours: int = 32, per_quadrant: int | None = 8,
                     exclude=None, block: int = 4000, progress=None) -> tuple[np.ndarray, np.ndarray]:
    """Ordinary kriging at the points (qx, qy). Returns (estimate, variance).
    ``exclude``: for each query point, the index of an observation to leave out
    (cross-validation)."""
    xd, yd, vd = (np.asarray(a, float) for a in (x, y, v))
    qx, qy = np.asarray(qx, float).ravel(), np.asarray(qy, float).ravel()
    if xd.size < 2:
        raise ValueError("kriging needs at least two observations")
    neighbours = int(max(2, min(neighbours, xd.size - (1 if exclude is not None else 0))))
    tree = cKDTree(np.column_stack([xd, yd]))
    est = np.empty(qx.size)
    var = np.empty(qx.size)
    for s in range(0, qx.size, block):
        e = slice(s, min(s + block, qx.size))
        ex = None if exclude is None else np.asarray(exclude)[e]
        sel, mask = _neighbours(tree, xd, yd, qx[e], qy[e], neighbours, per_quadrant, ex)
        est[e], var[e] = _solve_block(xd, yd, vd, qx[e], qy[e], sel, mask, vario)
        if progress is not None:
            progress(e.stop / qx.size)
    return est, var


def choose_variogram(x, y, v, model: str = "auto", *, nugget: float | None = None, sill: float | None = None,
                     range_: float | None = None, neighbours: int = 32, per_quadrant: int | None = 8,
                     max_cv_points: int = 1000) -> tuple[Variogram, dict, pd.DataFrame, pd.DataFrame]:
    """Experimental variogram, model fit and cross-validation. With ``model="auto"``
    each of the three models is fitted and the one with the smallest leave-one-out
    RMS error is chosen. Returns (variogram, info, experimental variogram,
    comparison table of the models tried)."""
    exp = experimental_variogram(x, y, v)
    models = MODELS if model == "auto" else (model,)
    rows, fits = [], {}
    for m in models:
        vg, info = fit_variogram(exp, m, nugget=nugget, sill=sill, range_=range_)
        cv = cross_validate(x, y, v, vg, neighbours=neighbours, per_quadrant=per_quadrant, max_points=max_cv_points)
        fits[m] = (vg, info, cv)
        rows.append({"model": m, "nugget": vg.nugget, "sill": vg.sill, "range": vg.range,
                     "fit_weighted_rms": info["weighted_rms"], "cv_rms_error": cv["rms_error"],
                     "cv_std_standardised_error": cv["std_standardised_error"]})
    table = pd.DataFrame(rows)
    best = str(table.loc[table.cv_rms_error.idxmin(), "model"])
    vg, info, cv = fits[best]
    exp = exp.assign(model_gamma=vg(exp.lag.to_numpy(float)))
    info = {**info, "model": best, "chosen_by": "smallest cross-validation error" if model == "auto" else "user",
            "cross_validation": cv, "variogram": vg.to_dict()}
    return vg, info, exp, table


def krige_nodes(X, Y, active, x, y, v, vario: Variogram, *, neighbours: int = 32, per_quadrant: int | None = 8,
                progress=None) -> tuple[np.ndarray, np.ndarray]:
    """Kriging estimate and standard deviation at the grid nodes where ``active``
    is True (others are NaN). Nodes that will be blanked need not be kriged."""
    est = np.full(X.shape, np.nan)
    sd = np.full(X.shape, np.nan)
    if active.any():
        e, var = ordinary_kriging(X[active], Y[active], x, y, v, vario, neighbours=neighbours,
                                  per_quadrant=per_quadrant, progress=progress)
        est[active] = e
        sd[active] = np.sqrt(var)
    return est, sd


def cross_validate(x, y, v, vario: Variogram, *, neighbours: int = 32, per_quadrant: int | None = 8,
                   max_points: int = 1000, seed: int = 0) -> dict:
    """Leave-one-out cross-validation on up to ``max_points`` observations: each
    is predicted from the others. If the model's uncertainty is realistic, the
    standardised errors (error / kriging standard deviation) have mean ≈ 0 and
    standard deviation ≈ 1, and about 5 % exceed 2 in absolute value."""
    x, y, v = (np.asarray(a, float) for a in (x, y, v))
    n = x.size
    pick = np.arange(n) if n <= max_points else np.sort(np.random.default_rng(seed).choice(n, max_points, False))
    est, var = ordinary_kriging(x[pick], y[pick], x, y, v, vario, neighbours=neighbours,
                                per_quadrant=per_quadrant, exclude=pick)
    err = est - v[pick]
    sd = np.sqrt(var)
    ok = sd > 0
    z = err[ok] / sd[ok]
    return {"points": int(pick.size), "rms_error": float(np.sqrt(np.mean(err**2))),
            "mean_error": float(np.mean(err)),
            "mean_standardised_error": float(np.mean(z)) if z.size else float("nan"),
            "std_standardised_error": float(np.std(z)) if z.size else float("nan"),
            "fraction_beyond_2_sd": float(np.mean(np.abs(z) > 2)) if z.size else float("nan")}
