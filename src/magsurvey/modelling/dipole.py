r"""Magnetic field of point dipoles (and therefore of uniformly magnetised spheres).

Principle
---------
The magnetic flux density of a point dipole with moment **m** (A·m²) at
displacement **r** = P − Q from the dipole Q to the observation point P is
(e.g. Blakely, 1995, eq. 4.13):

.. math::

    \mathbf{B}(P) = \frac{\mu_0}{4\pi} \,
        \frac{3(\mathbf{m}\cdot\hat{\mathbf{r}})\hat{\mathbf{r}} - \mathbf{m}}{r^3}

Outside a uniformly magnetised sphere the field is *exactly* that of a dipole at
its centre with moment ``m = M · (4/3)πR³`` (M = magnetisation in A/m).

Units: positions in metres, moment in A·m², output in **nT**.
"""

from __future__ import annotations

import numpy as np

from magsurvey.core.units import CM


def dipole_field(
    east: np.ndarray,
    north: np.ndarray,
    up: np.ndarray,
    source_east: float | np.ndarray,
    source_north: float | np.ndarray,
    source_up: float | np.ndarray,
    moment: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Field components (east, north, up) in nT of one or more dipoles.

    Parameters
    ----------
    east, north, up
        Observation coordinates (m); any broadcastable shape.
    source_east, source_north, source_up
        Dipole positions (m). Scalars or 1-D arrays of length ``n_sources``.
    moment
        Moment vector(s) (A·m²) as shape (3,) or (n_sources, 3), components
        ordered (east, north, up).
    """
    east, north, up = np.broadcast_arrays(
        np.asarray(east, float), np.asarray(north, float), np.asarray(up, float)
    )
    se = np.atleast_1d(np.asarray(source_east, float))
    sn = np.atleast_1d(np.asarray(source_north, float))
    su = np.atleast_1d(np.asarray(source_up, float))
    m = np.atleast_2d(np.asarray(moment, float))
    if m.shape[0] == 1 and se.size > 1:
        m = np.repeat(m, se.size, axis=0)
    if not (se.size == sn.size == su.size == m.shape[0]):
        raise ValueError("Source position and moment arrays must have the same length")

    be = np.zeros(east.shape)
    bn = np.zeros(east.shape)
    bu = np.zeros(east.shape)
    for k in range(se.size):
        rx = east - se[k]
        ry = north - sn[k]
        rz = up - su[k]
        r2 = rx * rx + ry * ry + rz * rz
        if np.any(r2 == 0):
            raise ValueError("Observation point coincides with a dipole location")
        r = np.sqrt(r2)
        mdotr = m[k, 0] * rx + m[k, 1] * ry + m[k, 2] * rz
        inv_r5 = 1.0 / (r2 * r2 * r)
        inv_r3 = 1.0 / (r2 * r)
        be += 3.0 * mdotr * rx * inv_r5 - m[k, 0] * inv_r3
        bn += 3.0 * mdotr * ry * inv_r5 - m[k, 1] * inv_r3
        bu += 3.0 * mdotr * rz * inv_r5 - m[k, 2] * inv_r3
    scale = CM * 1e9  # T -> nT
    return be * scale, bn * scale, bu * scale


def total_field_anomaly(
    be: np.ndarray, bn: np.ndarray, bu: np.ndarray, field_direction: np.ndarray
) -> np.ndarray:
    r"""Projection of the anomalous field onto the main-field direction.

    :math:`\Delta T \approx \hat{\mathbf{f}}\cdot\Delta\mathbf{B}` — valid when the
    anomaly is small compared with the main field (|ΔB| ≪ |F|), which holds for
    almost all crustal anomalies (a 1000 nT anomaly in a 50 000 nT field gives an
    error of order 10 nT; see :func:`exact_total_field_anomaly`).
    """
    f = np.asarray(field_direction, float)
    return be * f[0] + bn * f[1] + bu * f[2]


def exact_total_field_anomaly(
    be: np.ndarray,
    bn: np.ndarray,
    bu: np.ndarray,
    field_intensity_nt: float,
    field_direction: np.ndarray,
) -> np.ndarray:
    """Exact scalar anomaly |F + ΔB| − |F| (what a total-field magnetometer measures)."""
    f = np.asarray(field_direction, float) * field_intensity_nt
    return np.sqrt((f[0] + be) ** 2 + (f[1] + bn) ** 2 + (f[2] + bu) ** 2) - field_intensity_nt
