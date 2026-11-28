"""Geological source bodies built from dipoles and prisms.

All bodies use **depth below the survey datum (z = 0), positive down**, because
that is how geologists think; internally the forward models use z = up.

Magnetisation
-------------
Induced magnetisation (weak-field, low-susceptibility approximation, no
self-demagnetisation):

    M_induced = χ · H = χ · F / μ0          (F in tesla, M in A/m, χ in SI)

pointing along the inducing field. Remanent magnetisation is an independent
vector (intensity, inclination, declination). The Koenigsberger ratio
Q = |M_rem| / |M_induced| is reported for orientation. Self-demagnetisation is
neglected, which is accurate to about χ/3 for spheres (≈3 % for χ = 0.1 SI);
strongly magnetic bodies (e.g. massive magnetite, χ > 0.1 SI) need demagnetisation
corrections that are **not** applied here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar

import numpy as np

from magsurvey.core.directions import direction_vector
from magsurvey.core.units import MU_0
from magsurvey.modelling.dipole import dipole_field
from magsurvey.modelling.prism import Prism, prism_field


@dataclass(frozen=True)
class InducingField:
    """The ambient (main) geomagnetic field that induces magnetisation."""

    intensity_nt: float = 50000.0
    inclination: float = 60.0
    declination: float = 0.0

    @property
    def direction(self) -> np.ndarray:
        return direction_vector(self.inclination, self.declination)


@dataclass(frozen=True)
class Magnetization:
    """Induced (via susceptibility) plus optional remanent magnetisation."""

    susceptibility: float = 0.01
    remanent_intensity: float = 0.0
    remanent_inclination: float = 0.0
    remanent_declination: float = 0.0

    def vector(self, inducing: InducingField) -> np.ndarray:
        """Total magnetisation vector (east, north, up) in A/m."""
        h = inducing.intensity_nt * 1e-9 / MU_0  # A/m
        m = self.susceptibility * h * inducing.direction
        if self.remanent_intensity:
            m = m + self.remanent_intensity * direction_vector(
                self.remanent_inclination, self.remanent_declination
            )
        return m

    def koenigsberger(self, inducing: InducingField) -> float:
        induced = abs(self.susceptibility) * inducing.intensity_nt * 1e-9 / MU_0
        return float(self.remanent_intensity / induced) if induced > 0 else float("inf")


class Source:
    """Base class: a body that can compute its field at observation points."""

    type_name: ClassVar[str] = "source"
    magnetization: Magnetization

    def field(
        self, east: np.ndarray, north: np.ndarray, up: np.ndarray, inducing: InducingField
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        raise NotImplementedError

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)  # type: ignore[call-overload]
        d["type"] = self.type_name
        return d

    def top_depth(self) -> float:
        raise NotImplementedError


def _rotated_prism_field(
    east, north, up, centre_e, centre_n, strike_deg, prism_local: Prism, m_global: np.ndarray
):
    """Field of a prism whose local y' axis points along ``strike_deg`` (azimuth
    from north). Rotates observation points and magnetisation into the local
    frame, evaluates the axis-aligned prism, and rotates the field back."""
    a = np.deg2rad(strike_deg)
    s = np.array([np.sin(a), np.cos(a)])  # along strike (east, north)
    c = np.array([np.cos(a), -np.sin(a)])  # across strike, to the right of strike
    de = np.asarray(east, float) - centre_e
    dn = np.asarray(north, float) - centre_n
    xl = de * c[0] + dn * c[1]
    yl = de * s[0] + dn * s[1]
    m_local = np.array(
        [m_global[0] * c[0] + m_global[1] * c[1], m_global[0] * s[0] + m_global[1] * s[1], m_global[2]]
    )
    bx, by, bz = prism_field(xl, yl, up, prism_local, m_local)
    be = bx * c[0] + by * s[0]
    bn = bx * c[1] + by * s[1]
    return be, bn, bz


@dataclass(frozen=True)
class Sphere(Source):
    """Uniformly magnetised sphere (exactly equivalent to a centred dipole)."""

    type_name: ClassVar[str] = "sphere"
    east: float = 0.0
    north: float = 0.0
    depth: float = 100.0  # to centre
    radius: float = 20.0
    magnetization: Magnetization = field(default_factory=Magnetization)

    def __post_init__(self) -> None:
        if self.radius <= 0 or self.depth <= self.radius:
            raise ValueError("Sphere needs radius > 0 and depth (to centre) > radius (fully buried)")

    def top_depth(self) -> float:
        return self.depth - self.radius

    def field(self, east, north, up, inducing):
        volume = 4.0 / 3.0 * np.pi * self.radius**3
        moment = self.magnetization.vector(inducing) * volume
        return dipole_field(east, north, up, self.east, self.north, -self.depth, moment)


@dataclass(frozen=True)
class Block(Source):
    """Rectangular block (prism) of given strike, length, width and depth range."""

    type_name: ClassVar[str] = "block"
    east: float = 0.0
    north: float = 0.0
    length: float = 200.0  # along strike
    width: float = 100.0  # across strike
    depth_top: float = 50.0
    depth_bottom: float = 150.0
    strike: float = 0.0  # azimuth of the length axis, degrees from north
    magnetization: Magnetization = field(default_factory=Magnetization)

    def __post_init__(self) -> None:
        if self.length <= 0 or self.width <= 0 or not (0 < self.depth_top < self.depth_bottom):
            raise ValueError("Block needs positive size and 0 < depth_top < depth_bottom")

    def top_depth(self) -> float:
        return self.depth_top

    def field(self, east, north, up, inducing):
        p = Prism(
            -self.width / 2, self.width / 2, -self.length / 2, self.length / 2,
            -self.depth_bottom, -self.depth_top,
        )
        return _rotated_prism_field(
            east, north, up, self.east, self.north, self.strike, p, self.magnetization.vector(inducing)
        )


@dataclass(frozen=True)
class Dyke(Source):
    """Tabular dyke of finite strike length and depth extent.

    Dip is measured from horizontal towards the dip direction ``strike + 90°``
    (right-hand rule). Non-vertical dykes are approximated by ``n_steps``
    horizontally offset prisms (a stair-step approximation whose error decreases
    as ``n_steps`` increases).
    """

    type_name: ClassVar[str] = "dyke"
    east: float = 0.0  # centre of the dyke top
    north: float = 0.0
    strike: float = 0.0
    length: float = 2000.0
    thickness: float = 20.0  # true thickness
    depth_top: float = 30.0
    depth_extent: float = 500.0  # vertical extent
    dip: float = 90.0
    n_steps: int = 20
    magnetization: Magnetization = field(default_factory=Magnetization)

    def __post_init__(self) -> None:
        if not (0 < self.dip <= 90):
            raise ValueError("Dyke dip must be in (0, 90] degrees")
        if self.thickness <= 0 or self.length <= 0 or self.depth_top <= 0 or self.depth_extent <= 0:
            raise ValueError("Dyke dimensions and depth to top must be positive")

    def top_depth(self) -> float:
        return self.depth_top

    def field(self, east, north, up, inducing):
        m = self.magnetization.vector(inducing)
        dip = np.deg2rad(self.dip)
        horiz_width = self.thickness / np.sin(dip)
        n = 1 if self.dip == 90 else max(1, int(self.n_steps))
        dz = self.depth_extent / n
        out = [np.zeros(np.broadcast(east, north, up).shape) for _ in range(3)]
        a = np.deg2rad(self.strike)
        c = np.array([np.cos(a), -np.sin(a)])  # dip direction (right of strike)
        for k in range(n):
            z_top = self.depth_top + k * dz
            z_mid = z_top + dz / 2 - self.depth_top
            offset = 0.0 if self.dip == 90 else z_mid / np.tan(dip)
            ce = self.east + offset * c[0]
            cn = self.north + offset * c[1]
            p = Prism(-horiz_width / 2, horiz_width / 2, -self.length / 2, self.length / 2,
                      -(z_top + dz), -z_top)
            b = _rotated_prism_field(east, north, up, ce, cn, self.strike, p, m)
            for i in range(3):
                out[i] = out[i] + b[i]
        return tuple(out)


@dataclass(frozen=True)
class Sill(Source):
    """Thin horizontal tabular body (a flat-lying prism)."""

    type_name: ClassVar[str] = "sill"
    east: float = 0.0
    north: float = 0.0
    length: float = 1000.0
    width: float = 600.0
    depth_top: float = 100.0
    thickness: float = 10.0
    strike: float = 0.0
    magnetization: Magnetization = field(default_factory=Magnetization)

    def __post_init__(self) -> None:
        if min(self.length, self.width, self.depth_top, self.thickness) <= 0:
            raise ValueError("Sill dimensions and depth must be positive")

    def top_depth(self) -> float:
        return self.depth_top

    def field(self, east, north, up, inducing):
        p = Prism(-self.width / 2, self.width / 2, -self.length / 2, self.length / 2,
                  -(self.depth_top + self.thickness), -self.depth_top)
        return _rotated_prism_field(
            east, north, up, self.east, self.north, self.strike, p, self.magnetization.vector(inducing)
        )


@dataclass(frozen=True)
class FaultStep(Source):
    """A magnetic layer offset by a vertical fault (a "step" model).

    The fault trace passes through (east, north) with azimuth ``strike``. On the
    right-hand side (strike + 90°) the layer top is at ``depth_top_right``; on the
    left at ``depth_top_left``. The layer has constant ``thickness``. Each side is a
    finite prism extending ``extent`` metres away from the fault and ``length``
    metres along strike; place survey points well inside these limits to avoid
    seeing the far edges.
    """

    type_name: ClassVar[str] = "fault_step"
    east: float = 0.0
    north: float = 0.0
    strike: float = 0.0
    depth_top_right: float = 100.0
    depth_top_left: float = 300.0
    thickness: float = 200.0
    length: float = 20000.0
    extent: float = 10000.0
    magnetization: Magnetization = field(default_factory=Magnetization)

    def __post_init__(self) -> None:
        if min(self.depth_top_left, self.depth_top_right, self.thickness, self.length, self.extent) <= 0:
            raise ValueError("FaultStep depths and dimensions must be positive")

    def top_depth(self) -> float:
        return min(self.depth_top_left, self.depth_top_right)

    def field(self, east, north, up, inducing):
        m = self.magnetization.vector(inducing)
        right = Prism(0.0, self.extent, -self.length / 2, self.length / 2,
                      -(self.depth_top_right + self.thickness), -self.depth_top_right)
        left = Prism(-self.extent, 0.0, -self.length / 2, self.length / 2,
                     -(self.depth_top_left + self.thickness), -self.depth_top_left)
        b1 = _rotated_prism_field(east, north, up, self.east, self.north, self.strike, right, m)
        b2 = _rotated_prism_field(east, north, up, self.east, self.north, self.strike, left, m)
        return tuple(u + v for u, v in zip(b1, b2))


SOURCE_TYPES: dict[str, type[Source]] = {
    cls.type_name: cls for cls in (Sphere, Block, Dyke, Sill, FaultStep)
}


def source_from_dict(d: dict[str, Any]) -> Source:
    """Rebuild a source from :meth:`Source.to_dict` output."""
    d = dict(d)
    type_name = d.pop("type")
    if type_name not in SOURCE_TYPES:
        raise ValueError(f"Unknown source type {type_name!r}; known: {sorted(SOURCE_TYPES)}")
    mag = d.pop("magnetization", {}) or {}
    return SOURCE_TYPES[type_name](magnetization=Magnetization(**mag), **d)


def total_field(
    sources: list[Source], east, north, up, inducing: InducingField
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Sum of the field vectors of several sources (superposition)."""
    shape = np.broadcast(east, north, up).shape
    be, bn, bu = np.zeros(shape), np.zeros(shape), np.zeros(shape)
    for s in sources:
        if np.any(np.asarray(up) <= -s.top_depth()):
            raise ValueError(
                f"Observation height must be above the top of every source "
                f"({s.type_name} top at depth {s.top_depth()} m)."
            )
        e, n, u = s.field(east, north, up, inducing)
        be, bn, bu = be + e, bn + n, bu + u
    return be, bn, bu
