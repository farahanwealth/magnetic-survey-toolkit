r"""Regional–residual separation by polynomial surface fitting.

Principle
---------
The regional field is modelled as a low-order polynomial surface

.. math::  R(x, y) = \sum_{i+j \le n} a_{ij}\, x^i y^j

fitted by least squares to the observed field; the residual is
:math:`T - R`. Coordinates are scaled to [−1, 1] for numerical conditioning.

Choice of order is subjective: order 1 removes a planar gradient; orders 2–3
remove broad curvature but begin to absorb large anomalies. Ordinary least
squares is biased by large anomalies; ``robust=True`` applies iteratively
reweighted least squares with Tukey bisquare weights (Beaton & Tukey, 1974) so
that the fit follows the background rather than the anomalies.

Limitation: a polynomial has no physical basis; upward continuation provides a
physically meaningful alternative regional (see ``continuation``).
"""

from __future__ import annotations

import numpy as np


def _design(xn, yn, degree):
    cols, terms = [], []
    for total in range(degree + 1):
        for i in range(total + 1):
            j = total - i
            cols.append(xn**i * yn**j)
            terms.append((i, j))
    return np.column_stack(cols), terms


def polynomial_surface(values, dx, dy, degree: int = 1, robust: bool = False, iterations: int = 10):
    """Return (regional_grid, info) for a polynomial of total degree ``degree``."""
    if not 0 <= degree <= 6:
        raise ValueError("degree must be between 0 and 6")
    v = np.asarray(values, float)
    ny, nx = v.shape
    x = np.arange(nx) * dx
    y = np.arange(ny) * dy
    X, Y = np.meshgrid(x, y)
    xn = (X - x.mean()) / max((x.max() - x.min()) / 2, 1e-12)
    yn = (Y - y.mean()) / max((y.max() - y.min()) / 2, 1e-12)
    ok = np.isfinite(v)
    A, terms = _design(xn[ok], yn[ok], degree)
    b = v[ok]
    w = np.ones(b.size)
    coef = None
    for _ in range(iterations if robust else 1):
        sw = np.sqrt(w)
        coef, *_ = np.linalg.lstsq(A * sw[:, None], b * sw, rcond=None)
        if not robust:
            break
        r = b - A @ coef
        # IRLS scale about zero (not about the median residual): after an OLS fit
        # biased by anomalies, most residuals share a common offset, and a
        # median-centred MAD would collapse and reject every point.
        s = 1.4826 * np.median(np.abs(r))
        if s <= 0:
            break
        u = r / (4.685 * s)
        w_new = np.where(np.abs(u) < 1, (1 - u**2) ** 2, 0.0)
        if np.count_nonzero(w_new) < A.shape[1]:
            break
        w = w_new
    Afull, _ = _design(xn.ravel(), yn.ravel(), degree)
    regional = (Afull @ coef).reshape(ny, nx)
    regional[~ok] = np.nan
    return regional, {"degree": degree, "robust": robust, "coefficients": coef.tolist(),
                      "terms_xy_powers": terms}
