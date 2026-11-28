r"""Radially averaged power spectrum (RAPS) and spectral depth estimates.

Principle (Spector & Grant, 1970)
---------------------------------
For a statistical ensemble of sources whose tops lie at depth h below the
observation plane, the power spectrum of the anomaly contains the factor
:math:`e^{-2hk}` (k = angular wavenumber, rad per unit length). On a plot of
:math:`\ln P(k)` against k, straight-line segments therefore have slope
:math:`-2h`, giving an *ensemble average* depth for the wavenumber band fitted:

.. math::  h \approx -\frac{1}{2}\frac{d \ln P}{dk}

Uses
----
* Choosing filter cut-offs: a break in slope separates deep (regional) and shallow
  (residual) source ensembles; the corresponding wavelength is a defensible
  separation cut-off.
* Identifying the noise floor (flat spectrum at high k).

Limitations
-----------
* Depths are statistical estimates for ensembles, not depths of individual bodies.
* Other spectral factors (source size, depth extent, magnetisation direction)
  also shape the spectrum; estimates are typically uncertain by tens of percent.
* Results depend on the fitted wavenumber band, which is the user's choice.
"""

from __future__ import annotations

import numpy as np
from scipy import fft as sfft

from magsurvey.transforms.fft import fill_gaps, fit_trend


def _tukey(n: int, alpha: float) -> np.ndarray:
    if alpha <= 0:
        return np.ones(n)
    w = np.ones(n)
    edge = int(np.floor(alpha * (n - 1) / 2))
    if edge > 0:
        t = np.arange(edge) / edge
        w[:edge] = 0.5 * (1 - np.cos(np.pi * t))
        w[-edge:] = w[:edge][::-1]
    return w


def radial_power_spectrum(values, dx, dy, *, taper_fraction: float = 0.1, n_bins: int | None = None):
    """Return dict with wavenumber bin centres ``k`` (rad/unit), ``wavelength``,
    mean ``power`` and ``log_power`` (natural log), and ``counts`` per bin."""
    filled, gap = fill_gaps(values)
    tr = fit_trend(filled, ~gap, dx, dy, "plane")
    ny, nx = filled.shape
    data = filled - tr.evaluate(ny, nx, dx, dy)
    w = _tukey(ny, 2 * taper_fraction)[:, None] * _tukey(nx, 2 * taper_fraction)[None, :]
    F = sfft.fft2(data * w)
    P = (np.abs(F) ** 2) / (nx * ny)
    kx = 2 * np.pi * sfft.fftfreq(nx, dx)[None, :]
    ky = 2 * np.pi * sfft.fftfreq(ny, dy)[:, None]
    k = np.sqrt(kx**2 + ky**2)
    k_nyq = np.pi / max(dx, dy)
    dk = 2 * np.pi / max(nx * dx, ny * dy)
    nb = n_bins or int(k_nyq / dk)
    edges = np.linspace(0, k_nyq, nb + 1)
    which = np.digitize(k.ravel(), edges) - 1
    sel = (which >= 0) & (which < nb) & (k.ravel() > 0)
    sums = np.bincount(which[sel], weights=P.ravel()[sel], minlength=nb)
    counts = np.bincount(which[sel], minlength=nb)
    with np.errstate(invalid="ignore", divide="ignore"):
        power = np.where(counts > 0, sums / counts, np.nan)
    centres = 0.5 * (edges[:-1] + edges[1:])
    keep = counts > 0
    k_out = centres[keep]
    return {
        "k": k_out,
        "wavelength": 2 * np.pi / k_out,
        "power": power[keep],
        "log_power": np.log(power[keep]),
        "counts": counts[keep],
        "filled_fraction": float(gap.mean()),
    }


def spectral_depth(k, log_power, k_min: float, k_max: float) -> dict:
    """Fit ln P = c − 2 h k over [k_min, k_max]; return depth and fit statistics."""
    k = np.asarray(k, float)
    lp = np.asarray(log_power, float)
    sel = (k >= k_min) & (k <= k_max) & np.isfinite(lp)
    if sel.sum() < 3:
        raise ValueError("Need at least three spectral estimates in the fitted band")
    slope, intercept = np.polyfit(k[sel], lp[sel], 1)
    pred = intercept + slope * k[sel]
    ss_res = np.sum((lp[sel] - pred) ** 2)
    ss_tot = np.sum((lp[sel] - lp[sel].mean()) ** 2)
    return {
        "depth": float(-slope / 2.0),
        "slope": float(slope),
        "intercept": float(intercept),
        "r2": float(1 - ss_res / ss_tot) if ss_tot > 0 else float("nan"),
        "n_points": int(sel.sum()),
        "k_min": float(k_min),
        "k_max": float(k_max),
    }
