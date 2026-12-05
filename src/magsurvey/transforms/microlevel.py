r"""Grid microlevelling (directional decorrelation of line-parallel noise).

Principle
---------
After tie-line levelling, small residual level errors often remain, visible as
streaks parallel to the flight lines. Following the approach of Minty (1991),
the line-noise component is *estimated* by two directional filters applied to
the grid:

1. a **high-pass across the lines** (cut-off ≈ ``across_factor`` × line
   spacing), which keeps only variations whose across-line wavelength is
   comparable to the line spacing — where line-to-line level errors live; then
2. a **low-pass along the lines** (long cut-off wavelength), because level errors
   vary slowly along a line whereas geology varies in all directions.

The result is the estimated noise grid N; the corrected grid is T − N.
Optionally the noise estimate is clipped to ±``amplitude_limit`` so that strong
real anomalies are not altered.

Limitations
-----------
Microlevelling *cannot distinguish* level errors from real elongate anomalies
parallel to the flight lines (Minty, 1991). Always inspect the removed-noise grid:
if it contains coherent geological features, the parameters are too aggressive.
Default parameters are starting points, not values from the literature.
"""

from __future__ import annotations

import numpy as np

from magsurvey.transforms.fft import apply_filter
from magsurvey.transforms.filters import butterworth_highpass_response, butterworth_lowpass_response


def microlevel(
    values: np.ndarray, dx: float, dy: float, *, line_azimuth: float, line_spacing: float,
    across_factor: float = 4.0, along_wavelength: float | None = None, order: int = 4,
    amplitude_limit: float | None = None, **fft_kw,
):
    """Return (corrected, noise, diagnostics)."""
    if line_spacing <= 0:
        raise ValueError("line_spacing must be positive")
    along_wl = along_wavelength or 10.0 * line_spacing
    across_wl = across_factor * line_spacing
    a = np.deg2rad(line_azimuth)
    along = np.array([np.sin(a), np.cos(a)])
    across = np.array([np.cos(a), -np.sin(a)])

    def resp(kx, ky, k):
        k_along = np.abs(kx * along[0] + ky * along[1])
        k_across = np.abs(kx * across[0] + ky * across[1])
        return butterworth_highpass_response(k_across, across_wl, order) * butterworth_lowpass_response(
            k_along, along_wl, order)

    noise, diag = apply_filter(values, dx, dy, resp, restore="none", **fft_kw)
    if amplitude_limit is not None:
        fin = np.isfinite(noise)
        # Many nodes at the limit means the filter passes much that is larger than
        # the limit, which is usually geology rather than level error.
        diag["clipped_fraction"] = float(np.mean(np.abs(noise[fin]) > amplitude_limit)) if fin.any() else 0.0
        noise = np.clip(noise, -amplitude_limit, amplitude_limit)
    corrected = np.asarray(values, float) - noise
    diag.update(across_cutoff_wavelength=across_wl, along_cutoff_wavelength=along_wl,
                noise_rms=float(np.sqrt(np.nanmean(noise**2))),
                noise_max_abs=float(np.nanmax(np.abs(noise))), amplitude_limit=amplitude_limit)
    return corrected, noise, diag
