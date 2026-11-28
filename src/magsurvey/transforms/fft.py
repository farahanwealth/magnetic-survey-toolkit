r"""Wavenumber-domain machinery shared by all FFT-based transforms.

Why preparation matters
-----------------------
The discrete Fourier transform treats a grid as one period of an infinitely
repeating pattern. If the left and right (or top and bottom) edges have different
values, the periodic repetition contains artificial steps; their high-wavenumber
energy is *amplified* by derivative and downward-continuation filters, producing
the well-known "edge effects". No-data holes have the same problem. Standard
mitigation (e.g. Blakely, 1995, ch. 11–12) is:

1. **Fill gaps** (here: nearest neighbour followed by Laplace smoothing of the
   filled cells only). Filled cells are masked again afterwards.
2. **Remove a trend** (mean or least-squares plane) so the data fluctuate about 0.
3. **Pad** the grid (here: mirror reflection, which keeps the field continuous at
   the data boundary) and **taper** the padded zone smoothly to zero with a cosine
   (Hann-type) window so the periodic extension has no step.
4. Transform, multiply by the operator :math:`H(k_x, k_y)`, inverse transform,
   crop to the original area, restore the trend where mathematically meaningful
   and re-apply the no-data mask.

Fourier convention
------------------
NumPy/SciPy use :math:`F(k)=\sum f(x)e^{-ikx}`, so :math:`\partial/\partial x
\leftrightarrow i k_x`, with angular wavenumbers :math:`k = 2\pi/\lambda`
(rad per coordinate unit). Grid rows are northings (row 0 = south), columns are
eastings, so :math:`k_y` is along axis 0 and :math:`k_x` along axis 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
from scipy import fft as sfft
from scipy import ndimage

Response = Callable[[np.ndarray, np.ndarray, np.ndarray], np.ndarray]

DETREND_MODES = ("none", "mean", "plane")
PAD_MODES = ("reflect", "zeros", "none")


def fill_gaps(values: np.ndarray, smoothing_iterations: int = 60) -> tuple[np.ndarray, np.ndarray]:
    """Fill NaN cells for FFT processing.

    Returns ``(filled, gap_mask)``. Gaps are first filled with the nearest valid
    value, then relaxed towards a smooth (harmonic) surface by Jacobi iterations
    of the Laplace equation applied *only* to the gap cells (valid cells stay
    fixed). This avoids the sharp steps of pure nearest-neighbour filling.
    """
    values = np.asarray(values, float)
    gap = ~np.isfinite(values)
    if not gap.any():
        return values.copy(), gap
    if gap.all():
        raise ValueError("Grid contains no valid data")
    idx = ndimage.distance_transform_edt(gap, return_distances=False, return_indices=True)
    filled = values[tuple(idx)]
    for _ in range(smoothing_iterations):
        p = np.pad(filled, 1, mode="edge")
        avg = 0.25 * (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:])
        filled[gap] = avg[gap]
    return filled, gap


@dataclass
class Trend:
    """A fitted trend ``a + b*x + c*y`` in grid *coordinate* units."""

    mode: str
    a: float = 0.0
    b: float = 0.0  # per unit x (east)
    c: float = 0.0  # per unit y (north)

    def evaluate(self, ny: int, nx: int, dx: float, dy: float) -> np.ndarray:
        x = np.arange(nx) * dx
        y = np.arange(ny) * dy
        return self.a + self.b * x[None, :] + self.c * y[:, None]


def fit_trend(values: np.ndarray, valid: np.ndarray, dx: float, dy: float, mode: str) -> Trend:
    if mode not in DETREND_MODES:
        raise ValueError(f"detrend must be one of {DETREND_MODES}")
    if mode == "none":
        return Trend("none")
    v = values[valid]
    if mode == "mean":
        return Trend("mean", a=float(v.mean()))
    ny, nx = values.shape
    yy, xx = np.nonzero(valid)
    A = np.column_stack([np.ones(v.size), xx * dx, yy * dy])
    coef, *_ = np.linalg.lstsq(A, v, rcond=None)
    return Trend("plane", a=float(coef[0]), b=float(coef[1]), c=float(coef[2]))


def _cosine_taper(n_total: int, start: int, n_data: int) -> np.ndarray:
    """1-D window: 1 over the data, cosine roll-off to 0 at the padded ends."""
    w = np.ones(n_total)
    left = start
    right = n_total - (start + n_data)
    if left > 0:
        t = np.arange(left) / left  # 0 at outer edge -> ~1 near data
        w[:left] = 0.5 * (1 - np.cos(np.pi * t))
    if right > 0:
        t = np.arange(right)[::-1] / right
        w[start + n_data:] = 0.5 * (1 - np.cos(np.pi * t))
    return w


@dataclass
class PreparedGrid:
    """A grid prepared for FFT: padded spectrum, wavenumbers and bookkeeping."""

    spectrum: np.ndarray
    kx: np.ndarray  # shape (1, nkx)
    ky: np.ndarray  # shape (nky, 1)
    padded_shape: tuple[int, int]
    crop: tuple[slice, slice]
    gap_mask: np.ndarray
    trend: Trend
    dx: float
    dy: float

    @property
    def k(self) -> np.ndarray:
        return np.sqrt(self.kx**2 + self.ky**2)

    def diagnostics(self) -> dict:
        return {
            "padded_shape": list(self.padded_shape),
            "filled_fraction": float(self.gap_mask.mean()),
            "detrend": self.trend.mode,
            "trend_coefficients": {"a": self.trend.a, "b_per_x": self.trend.b, "c_per_y": self.trend.c},
            "nyquist_wavelength_x": 2 * self.dx,
            "nyquist_wavelength_y": 2 * self.dy,
        }


def prepare(
    values: np.ndarray,
    dx: float,
    dy: float,
    *,
    detrend: str = "plane",
    pad: str = "reflect",
    pad_fraction: float = 0.5,
    taper: bool = True,
) -> PreparedGrid:
    """Fill gaps, detrend, pad, taper and transform a grid.

    ``pad_fraction`` is the padding added on *each* side as a fraction of the grid
    dimension (0.5 → the padded grid is about twice as large in each direction),
    rounded up to an FFT-efficient size.
    """
    if pad not in PAD_MODES:
        raise ValueError(f"pad must be one of {PAD_MODES}")
    filled, gap = fill_gaps(values)
    trend = fit_trend(filled, ~gap, dx, dy, detrend)
    ny, nx = filled.shape
    data = filled - trend.evaluate(ny, nx, dx, dy)

    if pad == "none":
        py0 = px0 = 0
        nyp, nxp = ny, nx
        padded = data
    else:
        py = int(np.ceil(ny * pad_fraction))
        px = int(np.ceil(nx * pad_fraction))
        nyp = sfft.next_fast_len(ny + 2 * py, real=True)
        nxp = sfft.next_fast_len(nx + 2 * px, real=True)
        py0 = (nyp - ny) // 2
        px0 = (nxp - nx) // 2
        widths = ((py0, nyp - ny - py0), (px0, nxp - nx - px0))
        if pad == "reflect":
            padded = np.pad(data, widths, mode="symmetric")
        else:
            padded = np.pad(data, widths, mode="constant")
        if taper:
            wy = _cosine_taper(nyp, py0, ny)
            wx = _cosine_taper(nxp, px0, nx)
            padded = padded * wy[:, None] * wx[None, :]

    spectrum = sfft.rfft2(padded)
    kx = 2 * np.pi * sfft.rfftfreq(nxp, dx)[None, :]
    ky = 2 * np.pi * sfft.fftfreq(nyp, dy)[:, None]
    crop = (slice(py0, py0 + ny), slice(px0, px0 + nx))
    return PreparedGrid(spectrum, kx, ky, (nyp, nxp), crop, gap, trend, float(dx), float(dy))


def inverse(prep: PreparedGrid, spectrum: np.ndarray) -> np.ndarray:
    """Inverse transform and crop to the original grid (gaps not yet masked)."""
    full = sfft.irfft2(spectrum, s=prep.padded_shape)
    return full[prep.crop]


def apply_filter(
    values: np.ndarray,
    dx: float,
    dy: float,
    response: Response,
    *,
    restore: str = "none",
    detrend: str = "plane",
    pad: str = "reflect",
    pad_fraction: float = 0.5,
    taper: bool = True,
) -> tuple[np.ndarray, dict]:
    """Apply a wavenumber-domain operator ``H(kx, ky, k)`` to a grid.

    Parameters
    ----------
    restore
        How to treat the removed trend afterwards:

        * ``"none"`` – not restored (operators that annihilate constants and
          planes, e.g. high-pass filters, vertical derivatives);
        * ``"full"`` – trend added back unchanged (operators that pass long
          wavelengths, e.g. upward continuation, low-pass filters, RTP);
        * ``"dx"`` / ``"dy"`` – the analytic x/y derivative of the plane is added
          back (horizontal derivative operators).

    Returns
    -------
    (result, diagnostics)
        ``result`` has NaN wherever the input had NaN.
    """
    prep = prepare(values, dx, dy, detrend=detrend, pad=pad, pad_fraction=pad_fraction, taper=taper)
    H = response(prep.kx, prep.ky, prep.k)
    H = np.broadcast_to(H, prep.spectrum.shape)
    out = inverse(prep, prep.spectrum * H)
    ny, nx = out.shape
    if restore == "full":
        out = out + prep.trend.evaluate(ny, nx, dx, dy)
    elif restore == "dx":
        out = out + prep.trend.b
    elif restore == "dy":
        out = out + prep.trend.c
    elif restore != "none":
        raise ValueError(f"Unknown restore mode {restore!r}")
    out[prep.gap_mask] = np.nan
    gain = np.abs(H)
    diag = prep.diagnostics()
    diag["max_gain"] = float(gain.max())
    diag["restore"] = restore
    return out, diag


def edge_zone(valid: np.ndarray, width_cells: int) -> np.ndarray:
    """Boolean mask of valid cells within ``width_cells`` of a grid edge or gap.

    Results of FFT operators in this zone are most affected by padding and gap
    filling. Useful for display and for excluding cells from validation metrics.
    """
    if width_cells <= 0:
        return np.zeros_like(valid, dtype=bool)
    padded = np.pad(valid, 1, mode="constant", constant_values=False)
    dist = ndimage.distance_transform_edt(padded)[1:-1, 1:-1]
    return valid & (dist <= width_cells)
