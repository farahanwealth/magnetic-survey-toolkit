r"""Spatial derivatives of potential-field grids.

Horizontal derivatives
----------------------
:math:`\partial T/\partial x` and :math:`\partial T/\partial y` can be computed in
the space domain (central finite differences, ``method="fd"``, robust near
edges and gaps) or in the wavenumber domain (``method="fft"``, operator
:math:`i k_x`, :math:`i k_y`).

Vertical derivative
-------------------
Because a potential field above its sources satisfies Laplace's equation, its
vertical derivative can be computed from a single horizontal grid
(Blakely, 1995, eq. 12.14). The toolkit follows the usual industry convention
and reports the derivative with respect to **depth** (z positive *down*):

.. math::  \mathcal{F}\left[\frac{\partial^n T}{\partial z^n}\right] = |k|^n \,\mathcal{F}[T]

so the first vertical derivative (1VD) is positive over the centre of a positive
anomaly. Equivalently 1VD = −∂T/∂h, where h is height above the datum.
Vertical derivatives amplify short wavelengths (gain |k|ⁿ) and therefore noise.

Total horizontal derivative
---------------------------
:math:`THD = \sqrt{(\partial T/\partial x)^2 + (\partial T/\partial y)^2}`; its
maxima lie approximately over steep source boundaries (Cordell & Grauch, 1985;
Blakely & Simpson, 1986), exactly so only for vertical contacts with vertical
magnetisation and field (i.e. RTP data).

Units: input unit per coordinate unit (nT/m for nT on a metre grid).
"""

from __future__ import annotations

import numpy as np

from magsurvey.transforms.fft import apply_filter

METHODS = ("fd", "fft")


def derivative_x(values: np.ndarray, dx: float, dy: float, method: str = "fd", **fft_kw):
    """∂T/∂x (east). Returns (result, diagnostics)."""
    if method == "fd":
        return np.gradient(np.asarray(values, float), dx, axis=1), {"method": "fd"}
    if method == "fft":
        out, diag = apply_filter(values, dx, dy, lambda kx, ky, k: 1j * kx, restore="dx", **fft_kw)
        return out, {**diag, "method": "fft"}
    raise ValueError(f"method must be one of {METHODS}")


def derivative_y(values: np.ndarray, dx: float, dy: float, method: str = "fd", **fft_kw):
    """∂T/∂y (north). Returns (result, diagnostics)."""
    if method == "fd":
        return np.gradient(np.asarray(values, float), dy, axis=0), {"method": "fd"}
    if method == "fft":
        out, diag = apply_filter(values, dx, dy, lambda kx, ky, k: 1j * ky, restore="dy", **fft_kw)
        return out, {**diag, "method": "fft"}
    raise ValueError(f"method must be one of {METHODS}")


def derivative_z(values: np.ndarray, dx: float, dy: float, order: int = 1, **fft_kw):
    """n-th vertical derivative with respect to depth (z down), operator |k|^n."""
    if order < 1:
        raise ValueError("order must be >= 1")
    out, diag = apply_filter(values, dx, dy, lambda kx, ky, k: k**order, restore="none", **fft_kw)
    return out, {**diag, "order": order}


def total_horizontal_derivative(values: np.ndarray, dx: float, dy: float, method: str = "fd", **fft_kw):
    gx, d1 = derivative_x(values, dx, dy, method, **fft_kw)
    gy, _ = derivative_y(values, dx, dy, method, **fft_kw)
    return np.hypot(gx, gy), d1
