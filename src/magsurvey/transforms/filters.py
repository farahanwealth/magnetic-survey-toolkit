r"""Wavelength filters.

All cut-offs are specified as **wavelengths** λ (in grid coordinate units, e.g.
metres) because geophysicists think in anomaly widths; internally the angular
cut-off wavenumber is :math:`k_c = 2\pi/\lambda_c`.

Butterworth filters (amplitude response, order n):

.. math::

   H_{LP}(k) = \frac{1}{\sqrt{1 + (k/k_c)^{2n}}}, \qquad
   H_{HP}(k) = \frac{1}{\sqrt{1 + (k_c/k)^{2n}}}

Both have amplitude 1/√2 at :math:`k_c`. Higher order → sharper transition but
more ringing (Gibbs oscillation) around strong anomalies. A band-pass is the
product of a low-pass (short-wavelength cut-off) and a high-pass (long-wavelength
cut-off).

Gaussian filter: :math:`H(k) = \exp(-\ln 2 \, (k/k_c)^2)` (amplitude 0.5 at
:math:`k_c`); no ringing but a gradual transition.

Directional cosine filter: removes features with a chosen **strike** azimuth α.
A linear feature striking along α has its energy in wavenumbers perpendicular to
α. With φ the azimuth of the wavenumber vector,

.. math::  H(\varphi) = 1 - |\sin(\varphi - \alpha)|^{n}

which is 0 for wavenumbers perpendicular to the strike (features along α removed)
and 1 parallel to it. The exponent n controls the angular width of the rejection
(larger n → narrower).
"""

from __future__ import annotations

import numpy as np

from magsurvey.transforms.fft import apply_filter


def _kc(wavelength: float) -> float:
    if wavelength <= 0:
        raise ValueError("Cut-off wavelength must be positive")
    return 2 * np.pi / wavelength


def butterworth_lowpass_response(k: np.ndarray, cutoff_wavelength: float, order: int = 4) -> np.ndarray:
    kc = _kc(cutoff_wavelength)
    return 1.0 / np.sqrt(1.0 + (k / kc) ** (2 * order))


def butterworth_highpass_response(k: np.ndarray, cutoff_wavelength: float, order: int = 4) -> np.ndarray:
    kc = _kc(cutoff_wavelength)
    with np.errstate(divide="ignore"):
        ratio = np.where(k > 0, kc / np.where(k > 0, k, 1.0), np.inf)
    return 1.0 / np.sqrt(1.0 + ratio ** (2 * order))


def gaussian_lowpass_response(k: np.ndarray, cutoff_wavelength: float) -> np.ndarray:
    kc = _kc(cutoff_wavelength)
    return np.exp(-np.log(2.0) * (k / kc) ** 2)


def directional_response(kx: np.ndarray, ky: np.ndarray, strike_deg: float, exponent: float = 2.0):
    phi = np.arctan2(kx, ky)  # azimuth of the wavenumber vector from north
    alpha = np.deg2rad(strike_deg)
    return 1.0 - np.abs(np.sin(phi - alpha)) ** exponent


def lowpass(values, dx, dy, cutoff_wavelength, order=4, kind="butterworth", **fft_kw):
    if kind == "butterworth":
        def resp(kx, ky, k):
            return butterworth_lowpass_response(k, cutoff_wavelength, order)
    elif kind == "gaussian":
        def resp(kx, ky, k):
            return gaussian_lowpass_response(k, cutoff_wavelength)
    else:
        raise ValueError("kind must be 'butterworth' or 'gaussian'")
    out, diag = apply_filter(values, dx, dy, resp, restore="full", **fft_kw)
    return out, {**diag, "cutoff_wavelength": cutoff_wavelength, "order": order, "kind": kind}


def highpass(values, dx, dy, cutoff_wavelength, order=4, kind="butterworth", **fft_kw):
    if kind == "butterworth":
        def resp(kx, ky, k):
            return butterworth_highpass_response(k, cutoff_wavelength, order)
    elif kind == "gaussian":
        def resp(kx, ky, k):
            return 1.0 - gaussian_lowpass_response(k, cutoff_wavelength)
    else:
        raise ValueError("kind must be 'butterworth' or 'gaussian'")
    out, diag = apply_filter(values, dx, dy, resp, restore="none", **fft_kw)
    return out, {**diag, "cutoff_wavelength": cutoff_wavelength, "order": order, "kind": kind}


def bandpass(values, dx, dy, short_wavelength, long_wavelength, order=4, **fft_kw):
    """Keep wavelengths between ``short_wavelength`` and ``long_wavelength``."""
    if not short_wavelength < long_wavelength:
        raise ValueError("short_wavelength must be smaller than long_wavelength")

    def resp(kx, ky, k):
        return butterworth_lowpass_response(k, short_wavelength, order) * butterworth_highpass_response(
            k, long_wavelength, order
        )

    out, diag = apply_filter(values, dx, dy, resp, restore="none", **fft_kw)
    return out, {**diag, "short_wavelength": short_wavelength, "long_wavelength": long_wavelength}


def directional_filter(values, dx, dy, strike_deg, exponent=2.0, **fft_kw):
    def resp(kx, ky, k):
        h = directional_response(kx, ky, strike_deg, exponent)
        return np.where(k == 0, 1.0, h)

    out, diag = apply_filter(values, dx, dy, resp, restore="full", **fft_kw)
    return out, {**diag, "strike_deg": strike_deg, "exponent": exponent}
