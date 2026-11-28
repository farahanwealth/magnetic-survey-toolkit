r"""Magnetic field of uniformly magnetised right rectangular prisms.

Principle
---------
For a body with uniform magnetisation **M** (A/m) the external field is
(Blakely, 1995, ch. 5; Bhattacharyya, 1964)

.. math::

    B_i(P) = \frac{\mu_0}{4\pi} \sum_j M_j \, \partial_i \partial_j V(P),
    \qquad V(P) = \int_{\text{prism}} \frac{dv}{|P - Q|}

i.e. the magnetic field is the magnetisation contracted with the second
derivatives of the Newtonian potential kernel (the "gravity-gradient tensor"
without G and density). For a rectangular prism these derivatives have closed
forms obtained by evaluating antiderivatives at the eight corners with relative
coordinates ``(x, y, z) = corner − P`` and alternating signs (Nagy et al., 2000):

=========  ===================================
component  corner function (r = √(x²+y²+z²))
=========  ===================================
V_xx       −arctan( y z / (x r) )
V_yy       −arctan( x z / (y r) )
V_zz       −arctan( x y / (z r) )
V_xy       ln(z + r)
V_xz       ln(y + r)
V_yz       ln(x + r)
=========  ===================================

(Terms that depend on fewer than all three corner coordinates cancel in the
alternating 8-corner sum and are omitted.)

Numerical care
--------------
* Observation points must lie strictly **above** the top of every prism. Then all
  relative z are negative, which guarantees the singular cases cancel. We use
  ``ln(z + r) = ln(x²+y²) − ln(r − z)`` and drop the ``ln(x²+y²)`` term (it
  cancels in the sum over the two z-corners). This removes the singularity
  directly above vertical prism edges.
* ``ln(y + r)`` for negative ``y`` uses ``ln(x²+z²) − ln(r − y)`` to avoid
  catastrophic cancellation.
* ``arctan(yz/(xr))`` at ``x = 0`` is set to 0; its ±π/2 limits cancel in the sum
  over z-corners for points above the prism.

Validation: far-field equivalence with a dipole of moment M·V, Laplace
(trace-free tensor), the null external field of a laterally infinite uniformly
magnetised slab, and cross-checks against Harmonica (see ``tests/``).

Coordinates: x = east, y = north, z = **up** (m). Output: nT.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from magsurvey.core.units import CM


@dataclass(frozen=True)
class Prism:
    """Axis-aligned prism bounds in metres (z = up, so ``bottom < top``)."""

    west: float
    east: float
    south: float
    north: float
    bottom: float
    top: float

    def __post_init__(self) -> None:
        if not (self.west < self.east and self.south < self.north and self.bottom < self.top):
            raise ValueError(f"Invalid prism bounds {self}")

    @property
    def volume(self) -> float:
        return (self.east - self.west) * (self.north - self.south) * (self.top - self.bottom)

    @property
    def centre(self) -> tuple[float, float, float]:
        return (
            0.5 * (self.west + self.east),
            0.5 * (self.south + self.north),
            0.5 * (self.bottom + self.top),
        )


def _log_plus_r(a: np.ndarray, r: np.ndarray, b2: np.ndarray) -> np.ndarray:
    """ln(a + r) computed stably, where ``b2 = r**2 - a**2 > 0``."""
    out = np.empty_like(a)
    pos = a >= 0
    out[pos] = np.log(a[pos] + r[pos])
    neg = ~pos
    out[neg] = np.log(b2[neg]) - np.log(r[neg] - a[neg])
    return out


def _atan_term(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    out = np.zeros_like(num)
    nz = den != 0
    out[nz] = np.arctan(num[nz] / den[nz])
    return out


def prism_tensor(
    east: np.ndarray, north: np.ndarray, up: np.ndarray, prism: Prism
) -> tuple[np.ndarray, ...]:
    """Second derivatives (Vxx, Vyy, Vzz, Vxy, Vxz, Vyz) of the prism kernel at
    observation points (units: dimensionless, i.e. m³/m³)."""
    east, north, up = np.broadcast_arrays(
        np.asarray(east, float), np.asarray(north, float), np.asarray(up, float)
    )
    if np.any(up <= prism.top):
        raise ValueError(
            "Prism forward model requires every observation point to be strictly "
            f"above the prism top ({prism.top} m); min observation height {np.min(up)} m."
        )
    vxx = np.zeros(east.shape)
    vyy = np.zeros(east.shape)
    vzz = np.zeros(east.shape)
    vxy = np.zeros(east.shape)
    vxz = np.zeros(east.shape)
    vyz = np.zeros(east.shape)
    xs = (prism.west, prism.east)
    ys = (prism.south, prism.north)
    zs = (prism.bottom, prism.top)
    for a in (0, 1):
        x = xs[a] - east
        for b in (0, 1):
            y = ys[b] - north
            for c in (0, 1):
                z = zs[c] - up  # always negative
                # (-1)**(3-a-b-c): +1 for the all-upper corner (1,1,1)
                sign = (-1.0) ** (3 - a - b - c)
                x2, y2, z2 = x * x, y * y, z * z
                r = np.sqrt(x2 + y2 + z2)
                vxx += sign * -_atan_term(y * z, x * r)
                vyy += sign * -_atan_term(x * z, y * r)
                vzz += sign * -np.arctan(x * y / (z * r))
                vxy += sign * -np.log(r - z)  # ln(z+r) minus a term cancelling in the sum
                vxz += sign * _log_plus_r(y, r, x2 + z2)
                vyz += sign * _log_plus_r(x, r, y2 + z2)
    return vxx, vyy, vzz, vxy, vxz, vyz


def prism_field(
    east: np.ndarray,
    north: np.ndarray,
    up: np.ndarray,
    prism: Prism,
    magnetization: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Magnetic field (east, north, up) in nT of a uniformly magnetised prism.

    ``magnetization`` is the vector (Me, Mn, Mu) in A/m.
    """
    m = np.asarray(magnetization, float)
    vxx, vyy, vzz, vxy, vxz, vyz = prism_tensor(east, north, up, prism)
    scale = CM * 1e9
    be = scale * (vxx * m[0] + vxy * m[1] + vxz * m[2])
    bn = scale * (vxy * m[0] + vyy * m[1] + vyz * m[2])
    bu = scale * (vxz * m[0] + vyz * m[1] + vzz * m[2])
    return be, bn, bu
