r"""International Geomagnetic Reference Field (IGRF-14) synthesis.

Principle
---------
Outside its sources the core field is a potential field, :math:`\mathbf{B} =
-\nabla V`, expanded in spherical harmonics (geocentric spherical coordinates
r, θ = colatitude, φ = longitude; reference radius a = 6371.2 km):

.. math::

    V(r,\theta,\varphi,t) = a\sum_{n=1}^{N}\sum_{m=0}^{n}\left(\frac{a}{r}\right)^{n+1}
        \left[g_n^m(t)\cos m\varphi + h_n^m(t)\sin m\varphi\right] P_n^m(\cos\theta)

with Schmidt semi-normalised associated Legendre functions :math:`P_n^m` and
Gauss coefficients :math:`g_n^m, h_n^m` (nT) published by IAGA Division V
(IGRF-14: Beggan et al., 2026; N = 13 from 2000 onwards, N = 10 before).

* Between 5-year model epochs (1900–2025) coefficients are interpolated linearly.
* From 2025.0 to 2030.0 the predictive secular variation (SV) is applied linearly.
  Predictions degrade with time; a geomagnetic jerk around 2024 has already
  reduced their accuracy, so dates after 2025 trigger a warning.
* Dates outside 1900–2030 are **refused**.

Components are computed in geocentric coordinates and rotated into the local
geodetic (WGS84 ellipsoid) frame: X north, Y east, Z down, H horizontal
intensity, F total intensity, D declination (east of north), I inclination
(positive down).

Validation: exact axial-dipole solution (only g₁⁰ non-zero) and comparison with
the independent ``ppigrf`` implementation (see ``tests/test_igrf.py``).

What IGRF is *not*
------------------
IGRF models only the large-scale core field (wavelengths ≳ 3000 km). Removing it
leaves crustal anomalies **plus** any external (diurnal) field, any model error and
the long-wavelength crustal field. For small surveys the IGRF varies almost
linearly across the area, so its removal is close to subtracting a constant plus
a gentle gradient.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

import numpy as np
import pandas as pd

from magsurvey.core.errors import MetadataError, ScientificWarning

REFERENCE_RADIUS_KM = 6371.2
WGS84_A_KM = 6378.137
WGS84_F = 1.0 / 298.257223563
COEFFICIENT_FILE = "igrf14coeffs.txt"
MODEL_NAME = "IGRF-14"
VALID_RANGE = (1900.0, 2030.0)
LAST_DEFINITIVE_EPOCH = 2020.0
LAST_MODEL_EPOCH = 2025.0


@dataclass(frozen=True)
class IGRFCoefficients:
    epochs: np.ndarray  # (n_epochs,)
    g: np.ndarray  # (n_epochs, nmax+1, nmax+1)
    h: np.ndarray
    sv_g: np.ndarray  # (nmax+1, nmax+1) nT/yr
    sv_h: np.ndarray
    nmax: int


@lru_cache(maxsize=1)
def load_coefficients() -> IGRFCoefficients:
    """Parse the official IAGA coefficient table shipped with the package."""
    text = resources.files("magsurvey.corrections").joinpath("data", COEFFICIENT_FILE).read_text()
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    header = lines[1].split()  # g/h n m 1900.0 ... 2025.0 2025-30
    epochs = np.array([float(v) for v in header[3:-1]])
    rows = [ln.split() for ln in lines[2:]]
    nmax = max(int(r[1]) for r in rows)
    g = np.zeros((epochs.size, nmax + 1, nmax + 1))
    h = np.zeros_like(g)
    sv_g = np.zeros((nmax + 1, nmax + 1))
    sv_h = np.zeros_like(sv_g)
    for r in rows:
        kind, n, m = r[0], int(r[1]), int(r[2])
        vals = np.array([float(v) for v in r[3:3 + epochs.size]])
        sv = float(r[3 + epochs.size])
        if kind == "g":
            g[:, n, m] = vals
            sv_g[n, m] = sv
        else:
            h[:, n, m] = vals
            sv_h[n, m] = sv
    return IGRFCoefficients(epochs, g, h, sv_g, sv_h, nmax)


def model_segment(decimal_year: float) -> str:
    if decimal_year <= LAST_DEFINITIVE_EPOCH:
        return "definitive (DGRF)"
    if decimal_year <= LAST_MODEL_EPOCH:
        return "provisional (IGRF 2020-2025 interpolation)"
    return "predictive (secular variation 2025-2030)"


def coefficients_at(decimal_year: float) -> tuple[np.ndarray, np.ndarray]:
    """Gauss coefficients (g, h) in nT at a decimal year."""
    c = load_coefficients()
    t = float(decimal_year)
    if not (VALID_RANGE[0] <= t <= VALID_RANGE[1]):
        raise MetadataError(
            f"Date {t:.3f} is outside the {MODEL_NAME} validity range {VALID_RANGE}. "
            "The toolkit does not extrapolate the main-field model."
        )
    if t >= c.epochs[-1]:
        dt = t - c.epochs[-1]
        return c.g[-1] + dt * c.sv_g, c.h[-1] + dt * c.sv_h
    i = int(np.searchsorted(c.epochs, t, side="right") - 1)
    i = min(max(i, 0), c.epochs.size - 2)
    w = (t - c.epochs[i]) / (c.epochs[i + 1] - c.epochs[i])
    return (1 - w) * c.g[i] + w * c.g[i + 1], (1 - w) * c.h[i] + w * c.h[i + 1]


def schmidt_legendre(theta: np.ndarray, nmax: int) -> tuple[np.ndarray, np.ndarray]:
    """Schmidt semi-normalised P_n^m(cos θ) and dP_n^m/dθ, shape (nmax+1, nmax+1, npts).

    Recursions (no Condon–Shortley phase):
    P_n^n = sqrt((2n-1)/(2n)) sinθ P_{n-1}^{n-1}  (n ≥ 2), P_1^1 = sinθ;
    P_n^m = [(2n-1) cosθ P_{n-1}^m − sqrt((n-1)²−m²) P_{n-2}^m] / sqrt(n²−m²).
    The θ-derivatives follow by differentiating the recursions, which avoids
    dividing by sinθ.
    """
    th = np.atleast_1d(np.asarray(theta, float))
    ct, st = np.cos(th), np.sin(th)
    P = np.zeros((nmax + 1, nmax + 1, th.size))
    dP = np.zeros_like(P)
    P[0, 0] = 1.0
    for n in range(1, nmax + 1):
        if n == 1:
            P[1, 1] = st
            dP[1, 1] = ct
        else:
            f = np.sqrt((2 * n - 1) / (2 * n))
            P[n, n] = f * st * P[n - 1, n - 1]
            dP[n, n] = f * (ct * P[n - 1, n - 1] + st * dP[n - 1, n - 1])
        for m in range(0, n):
            a = (2 * n - 1) / np.sqrt(n * n - m * m)
            b = np.sqrt(max((n - 1) ** 2 - m * m, 0)) / np.sqrt(n * n - m * m)
            p2 = P[n - 2, m] if n >= 2 else 0.0
            dp2 = dP[n - 2, m] if n >= 2 else 0.0
            P[n, m] = a * ct * P[n - 1, m] - b * p2
            dP[n, m] = a * (ct * dP[n - 1, m] - st * P[n - 1, m]) - b * dp2
    return P, dP


def geodetic_to_geocentric(lat_deg, height_km):
    """Return (r_km, colatitude_rad, delta_rad) for WGS84 geodetic latitude/height.

    ``delta`` = geodetic − geocentric latitude, used to rotate vector components.
    """
    lat = np.deg2rad(np.asarray(lat_deg, float))
    h = np.asarray(height_km, float)
    e2 = WGS84_F * (2 - WGS84_F)
    N = WGS84_A_KM / np.sqrt(1 - e2 * np.sin(lat) ** 2)
    p = (N + h) * np.cos(lat)  # distance from rotation axis
    z = (N * (1 - e2) + h) * np.sin(lat)
    r = np.hypot(p, z)
    lat_gc = np.arctan2(z, p)
    return r, np.pi / 2 - lat_gc, lat - lat_gc


def synthesise_geocentric(r_km, colat_rad, lon_rad, g, h, nmax):
    """Geocentric components (X north, Y east, Z down) in nT for one coefficient set."""
    theta = np.clip(np.atleast_1d(colat_rad), 1e-10, np.pi - 1e-10)
    r = np.atleast_1d(r_km)
    phi = np.atleast_1d(lon_rad)
    P, dP = schmidt_legendre(theta, nmax)
    st = np.sin(theta)
    br = np.zeros(theta.size)
    bt = np.zeros(theta.size)
    bp = np.zeros(theta.size)
    ratio = REFERENCE_RADIUS_KM / r
    for n in range(1, nmax + 1):
        ar = ratio ** (n + 2)
        for m in range(0, n + 1):
            cm, sm = np.cos(m * phi), np.sin(m * phi)
            gc = g[n, m] * cm + h[n, m] * sm
            br += (n + 1) * ar * gc * P[n, m]
            bt -= ar * gc * dP[n, m]
            if m:
                bp += ar * m * (g[n, m] * sm - h[n, m] * cm) * P[n, m] / st
    return -bt, bp, -br


def decimal_year(times) -> np.ndarray:
    """Convert datetimes (any pandas-parsable form, naive = UTC) to decimal years."""
    t = pd.DatetimeIndex(pd.to_datetime(times))
    if t.tz is not None:
        t = t.tz_convert("UTC").tz_localize(None)
    year = t.year.to_numpy()
    start = pd.to_datetime(year.astype(str), format="%Y")
    end = pd.to_datetime((year + 1).astype(str), format="%Y")
    frac = (t - start) / (end - start)
    return year + np.asarray(frac, float)


def igrf(lon_deg, lat_deg, height_m, decimal_years) -> dict[str, np.ndarray]:
    """Evaluate IGRF-14 at geodetic positions.

    Parameters
    ----------
    lon_deg, lat_deg
        WGS84 geodetic longitude/latitude (degrees).
    height_m
        Height above the WGS84 **ellipsoid** (m). Heights above mean sea level
        differ by the geoid undulation (up to ~±100 m); with a vertical main-field
        gradient of roughly 0.01–0.03 nT/m this causes errors of a few nT at most.
    decimal_years
        Scalar or per-point decimal years.

    Returns
    -------
    dict with X, Y, Z, H, F (nT) and D, I (degrees); arrays of the broadcast shape.
    """
    lon, lat, hm, ty = np.broadcast_arrays(
        np.asarray(lon_deg, float), np.asarray(lat_deg, float),
        np.asarray(height_m, float), np.asarray(decimal_years, float),
    )
    shape = lon.shape
    lon, lat, hm, ty = lon.ravel(), lat.ravel(), hm.ravel(), ty.ravel()
    if np.any(np.abs(lat) > 90):
        raise MetadataError("Latitude outside [-90, 90] degrees; are coordinates really geographic?")
    if np.nanmax(ty) > LAST_MODEL_EPOCH:
        warnings.warn(
            f"Some dates are after {LAST_MODEL_EPOCH:.0f}: {MODEL_NAME} uses its predictive "
            "secular-variation segment, whose accuracy degrades with time (a geomagnetic jerk "
            "was reported around 2024). Re-process when the next IGRF generation is released.",
            ScientificWarning, stacklevel=2,
        )
    r, colat, delta = geodetic_to_geocentric(lat, hm / 1000.0)
    phi = np.deg2rad(lon)
    X = np.empty(lon.size)
    Y = np.empty(lon.size)
    Z = np.empty(lon.size)
    c = load_coefficients()
    # Group points by date (rounded to ~1 minute; SV < 200 nT/yr -> < 0.001 nT error).
    keys = np.round(ty, 6)
    for key in np.unique(keys):
        sel = keys == key
        g, h = coefficients_at(float(key))
        xg, yg, zg = synthesise_geocentric(r[sel], colat[sel], phi[sel], g, h, c.nmax)
        cd, sd = np.cos(delta[sel]), np.sin(delta[sel])
        X[sel] = xg * cd + zg * sd
        Z[sel] = zg * cd - xg * sd
        Y[sel] = yg
    H = np.hypot(X, Y)
    F = np.hypot(H, Z)
    out = {
        "X": X, "Y": Y, "Z": Z, "H": H, "F": F,
        "D": np.rad2deg(np.arctan2(Y, X)), "I": np.rad2deg(np.arctan2(Z, H)),
    }
    return {k: v.reshape(shape) for k, v in out.items()}
