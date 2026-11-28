r"""Upward and downward continuation.

A potential field measured on a horizontal plane determines the field on any
higher plane (Blakely, 1995, eq. 12.9):

.. math::  \mathcal{F}[T(h + \Delta h)] = e^{-|k|\Delta h}\,\mathcal{F}[T(h)]

**Upward continuation** (Δh > 0) is a smooth, stable low-pass filter that
attenuates short wavelengths (shallow sources, noise). It is a physically
meaningful regional field estimate: "the field as it would be measured Δh higher".

**Downward continuation** (Δh < 0) multiplies by :math:`e^{|k||\Delta h|}`, which
grows without bound: it is *ill-posed*. Noise at wavelength λ is amplified by
exp(2π|Δh|/λ) — e.g. a 4-cell wavelength noise continued down one cell is amplified
by e^{π/2} ≈ 4.8, and down 4 cells by ≈ 535. The operation is only meaningful
(a) towards but not past the shallowest sources and (b) with a stabilising
low-pass filter. Here a Butterworth low-pass with a required cut-off is applied,
and the maximum gain actually used is reported.
"""

from __future__ import annotations

import numpy as np

from magsurvey.transforms.fft import apply_filter
from magsurvey.transforms.filters import butterworth_lowpass_response


def upward_continuation(values: np.ndarray, dx: float, dy: float, height: float, **fft_kw):
    """Continue a grid upward by ``height`` (> 0, same units as dx)."""
    if height <= 0:
        raise ValueError("Upward continuation height must be positive")
    out, diag = apply_filter(
        values, dx, dy, lambda kx, ky, k: np.exp(-k * height), restore="full", **fft_kw
    )
    return out, {**diag, "height": height}


def downward_continuation(
    values: np.ndarray,
    dx: float,
    dy: float,
    depth: float,
    cutoff_wavelength: float,
    order: int = 4,
    **fft_kw,
):
    """Continue a grid downward by ``depth`` (> 0) with a Butterworth low-pass
    stabiliser of the given cut-off wavelength and order."""
    if depth <= 0:
        raise ValueError("Downward continuation depth must be positive")
    if cutoff_wavelength <= 0:
        raise ValueError("A positive stabilising cut-off wavelength is required")

    def response(kx, ky, k):
        return np.exp(k * depth) * butterworth_lowpass_response(k, cutoff_wavelength, order)

    out, diag = apply_filter(values, dx, dy, response, restore="full", **fft_kw)
    return out, {**diag, "depth": depth, "cutoff_wavelength": cutoff_wavelength, "order": order}
