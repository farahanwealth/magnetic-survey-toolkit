"""Magnetic direction conventions.

Inclination ``I`` is the angle of the field vector below the horizontal
(positive **downward**, i.e. positive in the northern magnetic hemisphere).
Declination ``D`` is the angle of the horizontal component east of geographic
(grid) north.

In the toolkit's geometric frame (x = east, y = north, z = up) the unit vector
pointing in the direction of the field is::

    f = (cos I sin D,  cos I cos D,  -sin I)

(the z component is negative because a positive inclination points down).
"""

from __future__ import annotations

import numpy as np


def direction_vector(inclination_deg: float, declination_deg: float) -> np.ndarray:
    """Unit vector (east, north, up) of a direction given by inclination/declination."""
    inc = np.deg2rad(inclination_deg)
    dec = np.deg2rad(declination_deg)
    return np.array([np.cos(inc) * np.sin(dec), np.cos(inc) * np.cos(dec), -np.sin(inc)])


def vector_to_direction(east: float, north: float, up: float) -> tuple[float, float, float]:
    """Inverse of :func:`direction_vector`: return (intensity, inclination, declination)."""
    h = np.hypot(east, north)
    intensity = float(np.sqrt(east**2 + north**2 + up**2))
    inc = float(np.rad2deg(np.arctan2(-up, h)))
    dec = float(np.rad2deg(np.arctan2(east, north)))
    return intensity, inc, dec
