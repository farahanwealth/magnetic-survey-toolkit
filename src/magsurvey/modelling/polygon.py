r"""Magnetic field of a body with a polygonal cross-section and a finite strike length.

Principle
---------
The body is drawn as a polygon in a vertical section (x along the section, z up) and
extended at right angles to it from ``y1`` to ``y2``. This is the "2¾-D" body of profile
modelling; with both ends at infinity it is the classical 2-D body (Talwani & Heirtzler,
1964). For uniform magnetisation **M** the field outside is (Blakely, 1995, ch. 5)

.. math::

    B_i = \frac{\mu_0}{4\pi} \sum_j M_j V_{ij},
    \qquad V_{ij} = \partial_i \partial_j \int \frac{dv}{r}

as for the prism (:mod:`magsurvey.modelling.prism`). The integral along strike is done
first, and the divergence theorem turns the remaining area integral into a sum over the
polygon's edges. With coordinates relative to the observation point, ρ² = x² + z² and
r² = ρ² + y²,

.. math::

    \int \partial_x \frac{1}{r}\,dy = -\frac{x\,y}{\rho^2 r}\Big|_{y_1}^{y_2}
    \quad\Rightarrow\quad
    V_{xx} = \oint g_x n_x\,dl,\; V_{xz} = \oint g_z n_x\,dl,\; V_{zz} = \oint g_z n_z\,dl,

.. math::

    V_{xy} = \oint \Big[\frac{1}{r}\Big]_{y_1}^{y_2} n_x\,dl,\quad
    V_{yz} = \oint \Big[\frac{1}{r}\Big]_{y_1}^{y_2} n_z\,dl,\quad
    V_{yy} = -V_{xx} - V_{zz}.

On an edge, with s the distance along it and h its (constant) distance from the
observation point, the integrals are elementary:

.. math::

    \int \frac{s\,y}{\rho^2 r} ds = -\operatorname{artanh}\frac{y}{r},\quad
    \int \frac{h\,y}{\rho^2 r} ds = \arctan\frac{s\,y}{h\,r},\quad
    \int \frac{ds}{r} = \operatorname{arsinh}\frac{s}{\sqrt{h^2 + y^2}}.

For infinite strike they become ln ρ² and 2 arctan(s/h), and the last one vanishes.

The formulas hold at every point outside the body, so a sensor may be below the top of a
neighbouring body (rugged ground). Inside a body they do not apply, and such points are
refused.

Validation (``tests/test_profile_model.py``): a rectangle equals the prism of
``prism.py``; polygons equal a sum of small dipoles and Harmonica's prisms; a long body
tends to the 2-D one; a body cut in two gives the same field.

Units: metres and A/m in, nT out.
"""

from __future__ import annotations

import numpy as np

from magsurvey.core.units import CM


def polygon_area(v: np.ndarray) -> float:
    """Signed area (positive when the vertices run anticlockwise)."""
    v = np.asarray(v, float)
    x, z = v[:, 0], v[:, 1]
    return float(0.5 * np.sum(x * np.roll(z, -1) - np.roll(x, -1) * z))


def points_in_polygon(x, z, v) -> np.ndarray:
    """True for points strictly inside the polygon (even-odd rule)."""
    x, z = np.broadcast_arrays(np.asarray(x, float), np.asarray(z, float))
    v = np.asarray(v, float)
    inside = np.zeros(x.shape, bool)
    for (xa, za), (xb, zb) in zip(v, np.roll(v, -1, axis=0)):
        if za == zb:
            continue
        crosses = (za > z) != (zb > z)
        inside ^= crosses & (x < xa + (z - za) * (xb - xa) / (zb - za))
    return inside


def is_simple_polygon(v) -> bool:
    """True if no two edges cross or touch, except neighbours at their shared vertex."""
    v = np.asarray(v, float)
    n = len(v)
    if n < 3 or abs(polygon_area(v)) < 1e-12 * max(np.ptp(v[:, 0]) * np.ptp(v[:, 1]), 1e-300):
        return False

    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    for i in range(n):
        a, b = v[i], v[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = v[j], v[(j + 1) % n]
            if side(a, b, c) * side(a, b, d) <= 0 and side(c, d, a) * side(c, d, b) <= 0:
                return False
    return True


def polygon_tensor(x, y, z, vertices, y1: float = -np.inf, y2: float = np.inf) -> tuple[np.ndarray, ...]:
    """(Vxx, Vyy, Vzz, Vxy, Vxz, Vyz) at points (x, y, z), z up.

    ``vertices``: (n, 2) array of section coordinates (x, z up), in either sense.
    """
    x, y, z = (np.asarray(a, float) for a in np.broadcast_arrays(x, y, z))
    shape = x.shape
    x, y, z = x.ravel()[:, None], y.ravel()[:, None], z.ravel()[:, None]
    v = np.asarray(vertices, float)
    if v.ndim != 2 or v.shape[1] != 2 or len(v) < 3:
        raise ValueError("A polygon needs at least three (x, z) vertices.")
    if not y2 > y1:
        raise ValueError("The strike limits must satisfy y1 < y2.")
    if polygon_area(v) < 0:
        v = v[::-1]
    a, b = v, np.roll(v, -1, axis=0)
    keep = np.hypot(*(b - a).T) > 0
    a, b = a[keep], b[keep]
    t = (b - a) / np.hypot(*(b - a).T)[:, None]
    tx, tz = t[:, 0], t[:, 1]
    nx, nz = tz, -tx  # outward for an anticlockwise polygon

    inside = points_in_polygon(x[:, 0], z[:, 0], v) & (y[:, 0] > y1) & (y[:, 0] < y2)
    if inside.any():
        raise ValueError("An observation point lies inside a body; the external field is not defined there.")

    ax, az, bx, bz = a[:, 0] - x, a[:, 1] - z, b[:, 0] - x, b[:, 1] - z
    h = ax * nx + az * nz
    sa, sb = ax * tx + az * tz, bx * tx + bz * tz
    tiny = 1e-12 * max(1.0, float(np.abs(v).max()))
    rho_a, rho_b = np.hypot(ax, az), np.hypot(bx, bz)
    rho_a, rho_b = np.maximum(rho_a, tiny), np.maximum(rho_b, tiny)
    flat = np.abs(h) < tiny  # the point is in line with the edge: the arctangent terms vanish
    h_safe = np.where(flat, 1.0, h)

    def ends(yy):
        """Integrals between the edge's ends at strike distance ``yy`` (relative)."""
        ra, rb = np.hypot(rho_a, yy), np.hypot(rho_b, yy)
        sgn, ay = np.sign(yy), np.abs(yy)
        ia = sgn * (np.log(ra + ay) - np.log(rho_a)) - sgn * (np.log(rb + ay) - np.log(rho_b))
        ib = np.arctan(sb * yy / (h_safe * rb)) - np.arctan(sa * yy / (h_safe * ra))
        q = np.maximum(np.hypot(h, yy), tiny)
        return ia, np.where(flat, 0.0, ib), np.arcsinh(sb / q) - np.arcsinh(sa / q)

    def infinite(sign):
        """One end at infinity (the constant that the closed polygon cancels is left out)."""
        ib = sign * (np.arctan(sb / h_safe) - np.arctan(sa / h_safe))
        return sign * (np.log(rho_b) - np.log(rho_a)), np.where(flat, 0.0, ib), np.zeros_like(h)

    a2, b2, c2 = infinite(1.0) if np.isinf(y2) else ends(y2 - y)
    a1, b1, c1 = infinite(-1.0) if np.isinf(y1) else ends(y1 - y)
    ia, ib, ic = a2 - a1, b2 - b1, c2 - c1
    gx, gz = -(tx * ia + nx * ib), -(tz * ia + nz * ib)
    vxx, vxz, vzz = (gx * nx).sum(1), (gz * nx).sum(1), (gz * nz).sum(1)
    vxy, vyz = (ic * nx).sum(1), (ic * nz).sum(1)
    return tuple(q.reshape(shape) for q in (vxx, -vxx - vzz, vzz, vxy, vxz, vyz))


def polygon_field(x, y, z, vertices, magnetization, y1: float = -np.inf, y2: float = np.inf):
    """Field (Bx, By, Bz) in nT of a polygonal body with magnetisation (Mx, My, Mz) in A/m."""
    vxx, vyy, vzz, vxy, vxz, vyz = polygon_tensor(x, y, z, vertices, y1, y2)
    m = np.asarray(magnetization, float)
    s = CM * 1e9
    return (s * (vxx * m[0] + vxy * m[1] + vxz * m[2]), s * (vxy * m[0] + vyy * m[1] + vyz * m[2]),
            s * (vxz * m[0] + vyz * m[1] + vzz * m[2]))
