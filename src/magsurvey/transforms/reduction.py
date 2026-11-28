r"""Reduction to the pole (RTP), reduction to the equator (RTE) and general
directional (phase) transformations of total-field anomalies.

Principle
---------
A total-field anomaly depends on two directions: the magnetisation direction
:math:`\hat m` of the source and the direction :math:`\hat f` of the ambient
field onto which the anomaly is projected. Anomalies are therefore asymmetric
and offset from their sources except at the magnetic poles. In the wavenumber
domain the dependence on each direction factorises (Blakely, 1995, eq. 12.31;
Baranov, 1957; Baranov & Naudy, 1964):

.. math::

    \Theta_{\hat u}(k_x, k_y) = \hat u_z + i\,\frac{\hat u_x k_x + \hat u_y k_y}{|k|}

with :math:`\hat u_z` the *downward* component (sin I) and :math:`(\hat u_x,
\hat u_y)` the horizontal (east, north) components. The anomaly that would be
observed with directions :math:`(\hat m', \hat f')` is

.. math::

    \mathcal{F}[\Delta T'] =
      \frac{\Theta_{\hat m'}\,\Theta_{\hat f'}}{\Theta_{\hat m}\,\Theta_{\hat f}}\,\mathcal{F}[\Delta T]

* **RTP**: :math:`\hat m' = \hat f' =` vertical, so :math:`\Theta' = 1`.
* **RTE**: :math:`\hat m'` and :math:`\hat f'` horizontal with the original
  declinations (I' = 0).

Assumptions
-----------
* The magnetisation direction is known. For purely induced magnetisation it equals
  the field direction (the default). Significant **remanence** violates this and
  produces RTP results with spurious lobes.
* The field direction is constant over the grid (adequate for surveys spanning
  up to a few hundred kilometres; IGRF can be used to check).

Instability at low latitude
---------------------------
For wavenumbers perpendicular to the declination, :math:`|\Theta| \to |\sin I|`,
so the RTP gain approaches :math:`1/\sin^2 I`: ≈ 11 at I = 17°, ≈ 33 at I = 10°,
→ ∞ at the magnetic equator. Noise and north–south features are then grossly
amplified. Options provided:

* **pseudo-inclination**: the *amplitude* part of the operator uses an inclination
  :math:`I_a` (|I_a| ≥ |I|) while the phase uses the true inclination, limiting
  the gain to about :math:`1/\sin^2 I_a` (concept as described by MacLeod et
  al., 1993). The result is an approximation that under-corrects the amplitude of
  north–south-striking features.
* **RTE** is stable at low latitudes (its numerator vanishes where the
  denominator does) and is the usual alternative there.
* The **analytic signal** amplitude is far less sensitive to magnetisation direction.
"""

from __future__ import annotations

import numpy as np

from magsurvey.transforms.fft import apply_filter


def _unit(inc_deg: float, dec_deg: float) -> tuple[float, float, float]:
    """(east, north, down) components of a unit vector."""
    i, d = np.deg2rad(inc_deg), np.deg2rad(dec_deg)
    return np.cos(i) * np.sin(d), np.cos(i) * np.cos(d), np.sin(i)


def theta(kx: np.ndarray, ky: np.ndarray, k: np.ndarray, inc_deg: float, dec_deg: float) -> np.ndarray:
    ue, un, ud = _unit(inc_deg, dec_deg)
    with np.errstate(invalid="ignore", divide="ignore"):
        horiz = np.where(k > 0, (ue * kx + un * ky) / np.where(k > 0, k, 1.0), 0.0)
    return ud + 1j * horiz


def reduction_response(
    kx, ky, k, *,
    field_inc: float, field_dec: float,
    mag_inc: float, mag_dec: float,
    target_field_inc: float, target_field_dec: float,
    target_mag_inc: float, target_mag_dec: float,
    pseudo_inclination: float | None = None,
) -> np.ndarray:
    tf = theta(kx, ky, k, field_inc, field_dec)
    tm = theta(kx, ky, k, mag_inc, mag_dec)
    tf2 = theta(kx, ky, k, target_field_inc, target_field_dec)
    tm2 = theta(kx, ky, k, target_mag_inc, target_mag_dec)
    num = tf2 * tm2
    if pseudo_inclination is None:
        den = tf * tm
        with np.errstate(divide="ignore", invalid="ignore"):
            H = num / den
    else:
        # Phase from the true directions, amplitude from the pseudo-inclination:
        # 1/(tf tm) = conj(tf) conj(tm) / (|tf|^2 |tm|^2); replace one |.| of each
        # factor by its pseudo-inclination counterpart.
        sign_f = np.sign(field_inc) or 1.0
        sign_m = np.sign(mag_inc) or 1.0
        ia_f = sign_f * max(abs(pseudo_inclination), abs(field_inc))
        ia_m = sign_m * max(abs(pseudo_inclination), abs(mag_inc))
        tfa = theta(kx, ky, k, ia_f, field_dec)
        tma = theta(kx, ky, k, ia_m, mag_dec)
        with np.errstate(divide="ignore", invalid="ignore"):
            H = num * np.conj(tf) * np.conj(tm) / (np.abs(tf) * np.abs(tfa) * np.abs(tm) * np.abs(tma))
    H = np.where(np.isfinite(H), H, 0.0)
    H = np.where(k == 0, 1.0, H)  # DC term (removed by detrending anyway)
    return H


def max_rtp_gain(inc_deg: float, mag_inc_deg: float | None = None) -> float:
    """Theoretical maximum amplitude gain of exact RTP, 1/(|sin I_f| |sin I_m|)."""
    mi = inc_deg if mag_inc_deg is None else mag_inc_deg
    s = abs(np.sin(np.deg2rad(inc_deg))) * abs(np.sin(np.deg2rad(mi)))
    return float("inf") if s == 0 else 1.0 / s


def reduce_to_pole(
    values, dx, dy, *, inclination: float, declination: float,
    mag_inclination: float | None = None, mag_declination: float | None = None,
    pseudo_inclination: float | None = None, **fft_kw,
):
    mi = inclination if mag_inclination is None else mag_inclination
    md = declination if mag_declination is None else mag_declination

    def resp(kx, ky, k):
        return reduction_response(
            kx, ky, k, field_inc=inclination, field_dec=declination, mag_inc=mi, mag_dec=md,
            target_field_inc=90.0, target_field_dec=0.0, target_mag_inc=90.0, target_mag_dec=0.0,
            pseudo_inclination=pseudo_inclination,
        )

    out, diag = apply_filter(values, dx, dy, resp, restore="none", **fft_kw)
    diag.update(theoretical_max_gain=max_rtp_gain(inclination, mi))
    return out, diag


def reduce_to_equator(
    values, dx, dy, *, inclination: float, declination: float,
    mag_inclination: float | None = None, mag_declination: float | None = None, **fft_kw,
):
    mi = inclination if mag_inclination is None else mag_inclination
    md = declination if mag_declination is None else mag_declination

    def resp(kx, ky, k):
        return reduction_response(
            kx, ky, k, field_inc=inclination, field_dec=declination, mag_inc=mi, mag_dec=md,
            target_field_inc=0.0, target_field_dec=declination, target_mag_inc=0.0, target_mag_dec=md,
        )

    return apply_filter(values, dx, dy, resp, restore="none", **fft_kw)
