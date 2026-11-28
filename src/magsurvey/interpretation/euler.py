r"""Standard 3-D Euler deconvolution (Reid et al., 1990; Thompson, 1982).

Principle
---------
A field T that is homogeneous of degree −N about a source point (x₀, y₀, z₀)
satisfies Euler's homogeneity equation (z positive **down**):

.. math::

    (x - x_0)\frac{\partial T}{\partial x} + (y - y_0)\frac{\partial T}{\partial y}
    + (z - z_0)\frac{\partial T}{\partial z} = N (B - T)

N is the **structural index** (SI), set by source geometry for total-field data:
3 sphere/dipole, 2 horizontal or vertical cylinder (pipe), 1 thin dyke or sill
edge, 0 contact of great depth extent (with the modified equation where NB is
replaced by an unknown constant). B is a regional background.

In each moving window the over-determined linear system
:math:`x_0 T_x + y_0 T_y + z_0 T_z + N B = x T_x + y T_y + z T_z + N T` is
solved by least squares for (x₀, y₀, z₀, B). Solutions are kept when the depth
is positive (below the sensor), its relative standard error is below
``max_depth_error`` and the position lies within ``acceptance_distance`` window
widths of the window centre.

Interpretation cautions
-----------------------
* Depths scale with the assumed SI: a wrong SI gives biased depths
  (larger SI → deeper). Solutions are estimates, not observations.
* Euler solutions cluster along sources; scattered solutions are usually noise
  or interference between neighbouring anomalies.
* Window size should cover the anomaly of interest but not neighbouring ones.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from magsurvey.transforms.derivatives import derivative_x, derivative_y, derivative_z


def euler_deconvolution(
    values: np.ndarray, x0: float, y0: float, dx: float, dy: float, *,
    structural_index: float, window: int = 10, step: int | None = None,
    observation_height: float = 0.0, max_depth_error: float = 0.15,
    acceptance_distance: float = 1.0, **fft_kw,
) -> tuple[pd.DataFrame, dict]:
    v = np.asarray(values, float)
    if window < 3:
        raise ValueError("window must be at least 3 cells")
    step = step or max(1, window // 2)
    tx, _ = derivative_x(v, dx, dy, "fd")
    ty, _ = derivative_y(v, dx, dy, "fd")
    tz, diag = derivative_z(v, dx, dy, 1, **fft_kw)
    ny, nx = v.shape
    X = x0 + dx * np.arange(nx)[None, :] * np.ones((ny, 1))
    Y = y0 + dy * np.arange(ny)[:, None] * np.ones((1, nx))
    zobs = -observation_height  # z down
    N = float(structural_index)
    rows = []
    n_windows = 0
    half_extent = 0.5 * window * max(dx, dy)
    for i in range(0, ny - window + 1, step):
        for j in range(0, nx - window + 1, step):
            sl = (slice(i, i + window), slice(j, j + window))
            T, gx, gy, gz = v[sl].ravel(), tx[sl].ravel(), ty[sl].ravel(), tz[sl].ravel()
            # all four inputs must be valid: near gaps, np.gradient along y can be NaN where x is not
            if not (np.isfinite(T).all() and np.isfinite(gx).all() and np.isfinite(gy).all()
                    and np.isfinite(gz).all()):
                continue
            n_windows += 1
            xs, ys = X[sl].ravel(), Y[sl].ravel()
            col4 = np.full(T.size, N if N > 0 else 1.0)
            A = np.column_stack([gx, gy, gz, col4])
            b = xs * gx + ys * gy + zobs * gz + N * T
            try:
                sol, res, rank, _ = np.linalg.lstsq(A, b, rcond=None)
            except np.linalg.LinAlgError:
                continue
            if rank < 4:
                continue
            r = b - A @ sol
            dof = max(T.size - 4, 1)
            s2 = float(r @ r) / dof
            try:
                cov = s2 * np.linalg.inv(A.T @ A)
            except np.linalg.LinAlgError:
                continue
            xe, ye, ze, base = sol
            depth = ze - zobs  # depth below sensor
            sig_z = float(np.sqrt(max(cov[2, 2], 0.0)))
            xc, yc = xs.mean(), ys.mean()
            dist = np.hypot(xe - xc, ye - yc)
            accepted = (depth > 0) and (sig_z / depth <= max_depth_error) and (
                dist <= acceptance_distance * 2 * half_extent)
            rows.append({"x": xe, "y": ye, "depth_below_datum": ze, "depth_below_sensor": depth,
                         "depth_std": sig_z, "relative_depth_error": sig_z / abs(depth) if depth else np.inf,
                         "background": base if N > 0 else base,  # for SI=0 this is the constant A
                         "window_x": xc, "window_y": yc, "accepted": bool(accepted)})
    df = pd.DataFrame(rows)
    info = {"structural_index": N, "window_cells": window, "step_cells": step,
            "windows_solved": n_windows, "solutions_accepted": int(df["accepted"].sum()) if len(df) else 0,
            "observation_height": observation_height, "max_depth_error": max_depth_error, **diag}
    return df, info
