r"""Edge- and source-enhancement transforms built from first derivatives.

Analytic signal amplitude (total gradient)
------------------------------------------
:math:`|A| = \sqrt{T_x^2 + T_y^2 + T_z^2}` (Nabighian, 1972; Roest et al., 1992).
For 2-D sources it is exactly independent of magnetisation direction; for 3-D
sources only approximately (MacLeod et al., 1993). Maxima lie over source edges
(contacts) or centres of narrow bodies. Units: nT/m.

Tilt derivative (tilt angle)
----------------------------
:math:`\theta_{tilt} = \arctan\left(T_z / THD\right)` (Miller & Singh, 1994),
bounded to ±90°, so weak and strong anomalies are displayed with comparable
amplitude (an automatic-gain-control effect). Over RTP data of vertical
contacts, the zero contour lies over the contact (Salem et al., 2007).

Horizontal derivative of the tilt (Verduzco et al., 2004)
---------------------------------------------------------
:math:`THD_{tilt}` sharpens edges and is independent of field amplitude
(units rad/m).

Theta map (Wijns et al., 2005)
------------------------------
:math:`\cos\theta = THD / |A|`, dimensionless in [0, 1]; maxima over edges.

Note: T_z here is the derivative with respect to depth (positive down) computed by
:func:`magsurvey.transforms.derivatives.derivative_z`.
"""

from __future__ import annotations

import numpy as np

from magsurvey.transforms.derivatives import derivative_x, derivative_y, derivative_z


def first_derivatives(values, dx, dy, horizontal_method="fd", **fft_kw):
    tx, _ = derivative_x(values, dx, dy, horizontal_method, **fft_kw)
    ty, _ = derivative_y(values, dx, dy, horizontal_method, **fft_kw)
    tz, diag = derivative_z(values, dx, dy, 1, **fft_kw)
    return tx, ty, tz, diag


def analytic_signal(values, dx, dy, horizontal_method="fd", **fft_kw):
    tx, ty, tz, diag = first_derivatives(values, dx, dy, horizontal_method, **fft_kw)
    return np.sqrt(tx**2 + ty**2 + tz**2), diag


def tilt_derivative(values, dx, dy, horizontal_method="fd", **fft_kw):
    """Tilt angle in **degrees** (−90..90)."""
    tx, ty, tz, diag = first_derivatives(values, dx, dy, horizontal_method, **fft_kw)
    return np.rad2deg(np.arctan2(tz, np.hypot(tx, ty))), diag


def tilt_horizontal_derivative(values, dx, dy, horizontal_method="fd", **fft_kw):
    """Total horizontal derivative of the tilt angle (radians per unit length)."""
    tilt_deg, diag = tilt_derivative(values, dx, dy, horizontal_method, **fft_kw)
    tilt = np.deg2rad(tilt_deg)
    gx = np.gradient(tilt, dx, axis=1)
    gy = np.gradient(tilt, dy, axis=0)
    return np.hypot(gx, gy), diag


def theta_map(values, dx, dy, horizontal_method="fd", **fft_kw):
    """cos(theta) = THD / analytic signal amplitude (dimensionless)."""
    tx, ty, tz, diag = first_derivatives(values, dx, dy, horizontal_method, **fft_kw)
    thd = np.hypot(tx, ty)
    asig = np.sqrt(thd**2 + tz**2)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(asig > 0, thd / asig, np.nan)
    return out, diag
