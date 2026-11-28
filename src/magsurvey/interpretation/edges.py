r"""Automatic location of horizontal-gradient maxima (Blakely & Simpson, 1986).

Principle
---------
For vertical contacts with vertical magnetisation and field (i.e. RTP data, or
pseudo-gravity), the total horizontal derivative (THD) is maximal directly over
the contact (Cordell & Grauch, 1985). Blakely & Simpson (1986) locate maxima on a
grid by comparing each node with its neighbours in four directions (row,
column, two diagonals). In each direction where the node exceeds both
neighbours, a parabola through the three values gives the sub-cell position and
amplitude of the maximum. The number of directions satisfied (1–4) is a measure
of how ridge-like the maximum is; requiring ≥ 2 suppresses noise.

Interpretation cautions
-----------------------
* Maxima are offset from true contacts when the data are not reduced to the pole,
  when contacts dip, or when sources are close together.
* A maximum is a *mathematical* feature; calling it a fault or lithological
  contact is an interpretation that requires geological evidence.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

DIRECTIONS = ((0, 1), (1, 0), (1, 1), (1, -1))  # (di, dj): along x, along y, two diagonals


def gradient_maxima(values: np.ndarray, x0: float, y0: float, dx: float, dy: float, *,
                    min_directions: int = 2, min_value: float | None = None) -> pd.DataFrame:
    g = np.asarray(values, float)
    ny, nx = g.shape
    count = np.zeros((ny, nx), dtype=int)
    best_off = np.zeros((ny, nx, 2))
    best_amp = np.full((ny, nx), np.nan)
    best_curv = np.zeros((ny, nx))
    c = g[1:-1, 1:-1]
    for di, dj in DIRECTIONS:
        a = g[1 - di: ny - 1 - di, 1 - dj: nx - 1 - dj]
        b = g[1 + di: ny - 1 + di, 1 + dj: nx - 1 + dj]
        is_max = (c > a) & (c > b) & np.isfinite(a) & np.isfinite(b) & np.isfinite(c)
        curv = a - 2 * c + b  # negative at a maximum
        with np.errstate(invalid="ignore", divide="ignore"):
            t = np.where(curv != 0, 0.5 * (a - b) / curv, 0.0)  # offset in steps, |t| <= 0.5
            amp = c - 0.25 * (a - b) * t
        inner = count[1:-1, 1:-1]
        inner += is_max
        sharper = is_max & (np.abs(curv) > best_curv[1:-1, 1:-1])
        bo = best_off[1:-1, 1:-1]
        bo[..., 0] = np.where(sharper, t * dj * dx, bo[..., 0])
        bo[..., 1] = np.where(sharper, t * di * dy, bo[..., 1])
        best_amp[1:-1, 1:-1] = np.where(sharper, amp, best_amp[1:-1, 1:-1])
        best_curv[1:-1, 1:-1] = np.where(sharper, np.abs(curv), best_curv[1:-1, 1:-1])
    sel = count >= min_directions
    if min_value is not None:
        sel &= g >= min_value
    ii, jj = np.nonzero(sel)
    return pd.DataFrame({
        "x": x0 + jj * dx + best_off[ii, jj, 0],
        "y": y0 + ii * dy + best_off[ii, jj, 1],
        "value": best_amp[ii, jj],
        "directions": count[ii, jj],
        "node_x": x0 + jj * dx,
        "node_y": y0 + ii * dy,
    })
