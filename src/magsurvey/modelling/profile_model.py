r"""Modelling a magnetic profile with polygonal bodies (2-D and 2¾-D), and fitting them.

The question
------------
Which bodies under a profile could cause the measured anomaly? The bodies are drawn in a
vertical section as polygons, each with a susceptibility and, if needed, a remanent
magnetisation. Their field is calculated (:mod:`magsurvey.modelling.polygon`) and compared
with the readings; the bodies are then changed, by hand or by a least-squares fit, until
the two agree.

What a good fit does and does not mean
--------------------------------------
Infinitely many magnetisation distributions give the same anomaly, so a good fit shows
that a model is *possible*, not that it is right. Susceptibility trades off against size,
and depth against width. Only independent information (geology, boreholes, measured
susceptibilities) narrows the choice. The fit is therefore split in steps:

``susceptibility``
    The anomaly is linear in susceptibility and in the regional (a constant plus a slope),
    so for fixed shapes there is one best answer. Solved by bounded linear least squares.
``position``
    Each body may also move sideways and up or down, keeping its shape. Non-linear; the
    susceptibilities and the regional are solved again for every trial position
    ("variable projection"), so they need no starting values.
``shape``
    Every vertex may move. This has far more freedom than a profile can control, so the
    vertices are held near the starting shape by a damping term: the result is the model
    closest to the one you drew that explains the readings.

Geometry
--------
Distances run along the profile, depths are positive down from the datum (depth 0), as a
geologist draws a section. A body extends ``left`` and ``right`` of the profile (looking
in the direction of increasing distance), measured along strike; None means "without end"
(2-D). Strike is at right angles to the profile unless given. Lengths may be in any one
unit: the field depends only on their ratios.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from magsurvey.core.directions import direction_vector
from magsurvey.core.errors import Cancelled, ParameterError
from magsurvey.core.units import CM, MU_0
from magsurvey.modelling.bodies import InducingField, Magnetization
from magsurvey.modelling.polygon import is_simple_polygon, polygon_area, polygon_tensor

#: A section closer than this to the strike direction cannot show the bodies' shapes.
MIN_STRIKE_ANGLE = 15.0
FIT_MODES = ("none", "susceptibility", "position", "shape")


@dataclass(frozen=True)
class SectionBody:
    """A polygonal body: vertices are (distance along the profile, depth)."""

    name: str
    vertices: tuple[tuple[float, float], ...]
    magnetization: Magnetization = field(default_factory=Magnetization)
    left: float | None = None
    right: float | None = None
    #: Held as it is by a fit.
    fixed: bool = False

    def __post_init__(self) -> None:
        try:
            v = tuple((float(a), float(b)) for a, b in self.vertices)
        except (TypeError, ValueError) as exc:
            raise ParameterError(f"Body '{self.name}': each vertex must be [distance, depth].") from exc
        object.__setattr__(self, "vertices", v)
        if not np.isfinite(np.array(v)).all() or len(v) < 3:
            raise ParameterError(f"Body '{self.name}' needs at least three vertices with finite coordinates.")
        if not is_simple_polygon(v):
            raise ParameterError(f"The outline of body '{self.name}' crosses itself or has no area.")
        for side in ("left", "right"):
            s = getattr(self, side)
            if s is not None:
                object.__setattr__(self, side, float(s))
        if (self.left is not None and self.right is not None) and self.left + self.right <= 0:
            raise ParameterError(f"Body '{self.name}' has no length along strike (left + right must be above 0).")

    @property
    def xz(self) -> np.ndarray:
        return np.asarray(self.vertices, float)

    @property
    def top_depth(self) -> float:
        return float(self.xz[:, 1].min())

    @property
    def bottom_depth(self) -> float:
        return float(self.xz[:, 1].max())

    @property
    def area(self) -> float:
        return abs(polygon_area(self.xz))

    @property
    def centroid(self) -> tuple[float, float]:
        v = self.xz - self.xz[0]
        x, z = v[:, 0], v[:, 1]
        x1, z1 = np.roll(x, -1), np.roll(z, -1)
        c = x * z1 - x1 * z
        a = c.sum() / 2
        return (float(((x + x1) * c).sum() / (6 * a) + self.xz[0, 0]), float(((z + z1) * c).sum() / (6 * a) + self.xz[0, 1]))

    def moved(self, dx: float, dz: float) -> "SectionBody":
        return replace(self, vertices=tuple((a + dx, b + dz) for a, b in self.vertices))

    def with_susceptibility(self, chi: float) -> "SectionBody":
        return replace(self, magnetization=replace(self.magnetization, susceptibility=float(chi)))

    def to_dict(self) -> dict[str, Any]:
        m = self.magnetization
        d: dict[str, Any] = {"name": self.name, "vertices": [[round(a, 4), round(b, 4)] for a, b in self.vertices],
                             "susceptibility": m.susceptibility}
        if m.remanent_intensity:
            d.update(remanent_intensity=m.remanent_intensity, remanent_inclination=m.remanent_inclination,
                     remanent_declination=m.remanent_declination)
        for k in ("left", "right"):
            if getattr(self, k) is not None:
                d[k] = getattr(self, k)
        if self.fixed:
            d["fixed"] = True
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any], default_name: str = "body") -> "SectionBody":
        known = {"name", "vertices", "susceptibility", "remanent_intensity", "remanent_inclination",
                 "remanent_declination", "left", "right", "fixed"}
        if not isinstance(d, dict) or "vertices" not in d:
            raise ParameterError("Each body needs a list of 'vertices' ([distance, depth] pairs).")
        unknown = set(d) - known
        if unknown:
            raise ParameterError(f"Unknown entries in a body: {sorted(unknown)} (known: {sorted(known)}).")
        mag = Magnetization(float(d.get("susceptibility", 0.01)), float(d.get("remanent_intensity", 0.0)),
                            float(d.get("remanent_inclination", 0.0)), float(d.get("remanent_declination", 0.0)))
        return cls(str(d.get("name", default_name)), d["vertices"], mag, d.get("left"), d.get("right"),
                   bool(d.get("fixed", False)))


@dataclass(frozen=True)
class SectionModel:
    """Bodies in a vertical section, the main field, the section's direction and the regional."""

    bodies: tuple[SectionBody, ...]
    inducing: InducingField
    #: Direction of increasing distance, degrees clockwise from north.
    azimuth: float
    #: Strike of the bodies, degrees from north; None = at right angles to the section.
    strike: float | None = None
    #: Regional = constant + slope x distance (nT, nT per unit length).
    regional: tuple[float, float] = (0.0, 0.0)

    def __post_init__(self) -> None:
        object.__setattr__(self, "bodies", tuple(self.bodies))
        object.__setattr__(self, "regional", (float(self.regional[0]), float(self.regional[1])))
        if self.strike is not None and self.strike_angle < MIN_STRIKE_ANGLE:
            raise ParameterError(
                f"The profile runs only {self.strike_angle:.0f}° from the bodies' strike. A section must cross "
                f"the strike at {MIN_STRIKE_ANGLE:.0f}° or more; use a profile across the bodies.")

    # -- geometry -------------------------------------------------------------------------
    @property
    def strike_angle(self) -> float:
        """Angle between the section and the strike (90 = at right angles)."""
        if self.strike is None:
            return 90.0
        a = abs((self.azimuth - self.strike + 90.0) % 180.0 - 90.0)
        return float(a)

    @property
    def _across(self) -> float:
        """Azimuth of the axis at right angles to the strike (nearest the section)."""
        if self.strike is None:
            return self.azimuth
        a = self.strike + 90.0
        return a if np.cos(np.deg2rad(a - self.azimuth)) > 0 else a + 180.0

    def _axes(self) -> np.ndarray:
        """Rows: the local axes (across strike, along strike to the left, up) in (east, north, up)."""
        a = np.deg2rad(self._across)
        return np.array([[np.sin(a), np.cos(a), 0.0], [-np.cos(a), np.sin(a), 0.0], [0.0, 0.0, 1.0]])

    def _local(self, distance, offset) -> tuple[np.ndarray, np.ndarray]:
        """Local (across, along-strike) coordinates of points at ``distance`` along the
        section and ``offset`` to its left."""
        d = np.deg2rad(self._across - self.azimuth)
        c, s = np.cos(d), np.sin(d)
        return distance * c - offset * s, distance * s + offset * c

    # -- forward calculation --------------------------------------------------------------
    def _response(self, body: SectionBody, distance, up, offset) -> tuple[np.ndarray, np.ndarray]:
        """(anomaly per unit susceptibility, anomaly of the remanent part), both in nT."""
        distance, up, offset = np.broadcast_arrays(*(np.asarray(a, float) for a in (distance, up, offset)))
        x, y = self._local(distance, offset)
        v = body.xz
        vx, _ = self._local(v[:, 0], 0.0)
        _, y_c = self._local(body.centroid[0], 0.0)  # the ends are measured from where the profile crosses the body
        y1 = -np.inf if body.right is None else y_c - body.right
        y2 = np.inf if body.left is None else y_c + body.left
        vxx, vyy, vzz, vxy, vxz, vyz = polygon_tensor(x, y, up, np.column_stack([vx, -v[:, 1]]), y1, y2)
        ax = self._axes()
        f = ax @ self.inducing.direction

        def anomaly(m):
            return CM * 1e9 * (f[0] * (vxx * m[0] + vxy * m[1] + vxz * m[2]) + f[1] * (vxy * m[0] + vyy * m[1] + vyz * m[2])
                               + f[2] * (vxz * m[0] + vyz * m[1] + vzz * m[2]))

        g = anomaly(self.inducing.intensity_nt * 1e-9 / MU_0 * f)
        mag = body.magnetization
        if not mag.remanent_intensity:
            return g, np.zeros_like(g)
        rem = mag.remanent_intensity * direction_vector(mag.remanent_inclination, mag.remanent_declination)
        return g, anomaly(ax @ rem)

    def contributions(self, distance, up, offset=0.0) -> list[np.ndarray]:
        """Total-field anomaly of each body (nT) at ``distance`` and height ``up`` above the datum."""
        out = []
        for b in self.bodies:
            g, r = self._response(b, distance, up, offset)
            out.append(b.magnetization.susceptibility * g + r)
        return out

    def regional_values(self, distance) -> np.ndarray:
        return self.regional[0] + self.regional[1] * np.asarray(distance, float)

    def calculate(self, distance, up, offset=0.0) -> np.ndarray:
        """Bodies plus regional (nT)."""
        total = self.regional_values(distance)
        for c in self.contributions(distance, up, offset):
            total = total + c
        return total

    # -- storage --------------------------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"bodies": [b.to_dict() for b in self.bodies],
                             "regional": [self.regional[0], self.regional[1]]}
        if self.strike is not None:
            d["strike"] = self.strike
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any] | list, inducing: InducingField, azimuth: float) -> "SectionModel":
        """The main field and the direction belong to the survey, not to the stored model."""
        if isinstance(d, list):
            d = {"bodies": d}
        if not isinstance(d, dict) or not isinstance(d.get("bodies", []), list):
            raise ParameterError("The model must be a JSON object with a list of 'bodies'.")
        unknown = set(d) - {"bodies", "regional", "strike"}
        if unknown:
            raise ParameterError(f"Unknown entries in the model: {sorted(unknown)} (known: bodies, regional, strike).")
        bodies = tuple(SectionBody.from_dict(b, f"body {i + 1}") for i, b in enumerate(d.get("bodies", [])))
        names = [b.name for b in bodies]
        if len(set(names)) != len(names):
            raise ParameterError("Two bodies have the same name; give each its own.")
        return cls(bodies, inducing, float(azimuth), d.get("strike"), tuple(d.get("regional", (0.0, 0.0))))


# =========================================================================================
# Fitting
# =========================================================================================


@dataclass(frozen=True)
class FitResult:
    model: SectionModel
    mode: str
    rms_before: float
    rms: float
    iterations: int
    converged: bool
    #: One standard deviation of each fitted quantity (as text keys), from the scatter about the fit.
    uncertainty: dict[str, float]
    #: The strongest correlations between fitted quantities (|r| > 0.9), as readable text.
    trade_offs: tuple[str, ...]
    #: Bodies whose susceptibility ended on a limit.
    at_limit: tuple[str, ...]


def rms(v) -> float:
    v = np.asarray(v, float)
    return float(np.sqrt(np.mean(v**2))) if v.size else float("nan")


def starting_body(distance, observed, up, *, name: str = "body 1", inducing: InducingField | None = None,
                  depth: float | None = None) -> SectionBody:
    """A plain rectangular body under the strongest anomaly: something to start from, not a result.

    The depth to its top is about half the width of the anomaly at half its height: a
    rule of thumb (it holds for a thin vertical sheet at the pole).
    """
    d, o = np.asarray(distance, float), np.asarray(observed, float)
    ok = np.isfinite(d) & np.isfinite(o)
    d, o, h = d[ok], o[ok], float(np.median(np.broadcast_to(up, ok.shape)[ok]))
    length = float(np.ptp(d)) if d.size else 100.0
    base = np.median(o) if o.size else 0.0
    i = int(np.argmax(np.abs(o - base))) if o.size else 0
    half = np.abs(o - base) > 0.5 * abs(o[i] - base) if o.size else np.array([], bool)
    lo = hi = i
    while lo > 0 and half[lo - 1]:
        lo -= 1
    while hi < half.size - 1 and half[hi + 1]:
        hi += 1
    width = max(float(d[hi] - d[lo]), length / 50) if d.size else length / 10
    top = depth if depth is not None else max(width / 2 - h, 0.02 * length)
    w = width / 2
    c = float(d[i]) if d.size else 0.0
    return SectionBody(name, ((c - w / 2, top), (c + w / 2, top), (c + w / 2, top + 3 * w), (c - w / 2, top + 3 * w)),
                       Magnetization(0.01))


def fit_model(model: SectionModel, distance, observed, up, *, offset=0.0, mode: str = "susceptibility",
              noise: float | None = None, fit_regional: bool = True, susceptibility_range: tuple[float, float] = (0.0, 1.0),
              min_depth: float = 0.0, max_shift: float | None = None, damping: float = 1.0, max_iterations: int = 50,
              callback=None) -> FitResult:
    """Fit ``model`` to readings (see the module notes for the three modes).

    ``noise``: standard deviation of the readings (nT); it matters only for ``shape``,
    where it decides how far the damping is overruled. ``min_depth``: no vertex may rise
    above it. ``max_shift``: how far a vertex may move (default: a quarter of the profile).
    """
    from scipy.optimize import least_squares, lsq_linear

    if mode not in FIT_MODES[1:]:
        raise ParameterError(f"Unknown fit {mode!r}; choose one of {FIT_MODES[1:]}.")
    d, o, h, y = (np.array(a, float) for a in np.broadcast_arrays(distance, observed, up, offset))
    ok = np.isfinite(d) & np.isfinite(o) & np.isfinite(h) & np.isfinite(y)
    d, o, h, y = d[ok], o[ok], h[ok], y[ok]
    free = [i for i, b in enumerate(model.bodies) if not b.fixed]
    if not free and not fit_regional:
        raise ParameterError("Nothing to fit: every body is held fixed and the regional is not fitted.")
    lo_chi, hi_chi = map(float, susceptibility_range)
    if not hi_chi > lo_chi:
        raise ParameterError("The susceptibility limits must satisfy lower < upper.")
    geom = {"susceptibility": 0, "position": 2 * len(free),
            "shape": 2 * sum(len(model.bodies[i].vertices) for i in free)}[mode]
    n_par = len(free) + (2 if fit_regional else 0) + geom
    if d.size <= (n_par if mode != "shape" else n_par - geom):
        raise ParameterError(f"The profile has {d.size} usable readings, too few to fit {n_par} quantities.")
    span = max(float(np.ptp(d)), 1e-9)
    centre = float(d.mean())
    trend = np.column_stack([np.ones_like(d), (d - centre) / span]) if fit_regional else np.zeros((d.size, 0))
    fixed_part = np.zeros_like(d)
    for i, b in enumerate(model.bodies):
        if b.fixed:
            g, r = model._response(b, d, h, y)
            fixed_part += b.magnetization.susceptibility * g + r
    if not fit_regional:
        fixed_part += model.regional_values(d)
    amplitude = max(float(np.ptp(o)), 1e-9)

    def bodies_at(p) -> list[SectionBody]:
        out, k = list(model.bodies), 0
        for i in free:
            b = model.bodies[i]
            if mode == "position":
                out[i] = b.moved(p[k], p[k + 1])
                k += 2
            elif mode == "shape":
                n = len(b.vertices)
                out[i] = replace(b, vertices=tuple(map(tuple, b.xz + np.reshape(p[k:k + 2 * n], (n, 2)))))
                k += 2 * n
        return out

    def linear(p):
        """Best susceptibilities and regional for the geometry ``p``: (coefficients, residual, matrix)."""
        bodies = bodies_at(p)
        cols, rhs = [], o - fixed_part
        for i in free:
            g, r = model._response(bodies[i], d, h, y)
            cols.append(g)
            rhs = rhs - r
        a = np.column_stack(cols + [trend]) if cols else trend
        scale = np.linalg.norm(a, axis=0)
        scale[scale == 0] = 1.0
        k = len(free)
        lb = np.r_[np.full(k, lo_chi), np.full(a.shape[1] - k, -np.inf)] * scale
        ub = np.r_[np.full(k, hi_chi), np.full(a.shape[1] - k, np.inf)] * scale
        c = lsq_linear(a / scale, rhs, (lb, ub), tol=1e-12).x / scale
        return c, rhs - a @ c, a, bodies

    p = np.zeros(geom)
    iterations, converged = 1, True
    sigma = float(noise) if noise else 0.02 * amplitude
    if mode != "susceptibility" and free:
        limit = float(max_shift) if max_shift else 0.25 * span
        start = np.concatenate([np.array([0.0, model.bodies[i].top_depth]) if mode == "position"
                                else model.bodies[i].xz.ravel() for i in free])
        lower, upper = np.full(geom, -limit), np.full(geom, limit)
        lower[1::2] = np.maximum(lower[1::2], min_depth - start[1::2])
        if (lower[1::2] > 0).any():
            raise ParameterError(f"A body starts above the shallowest depth allowed ({min_depth:g}). Move it down first.")
        upper = np.maximum(upper, lower + 1e-6)
        reach = np.concatenate([np.full(2 if mode == "position" else 2 * len(model.bodies[i].vertices),
                                        0.25 * max(model.bodies[i].centroid[1] + float(h.mean()), 1e-6)) for i in free])
        hold = damping * np.sqrt(d.size / geom) if mode == "shape" else 0.0
        worst = np.full(d.size + (geom if hold else 0), 10 * amplitude / sigma)

        def residual(u):
            q = u * reach
            try:
                r = linear(q)[1] / sigma
            except (ParameterError, ValueError):  # crossed outline, or a body around the sensor: not allowed
                return worst
            if callback is not None and callback(rms(r) * sigma):
                raise Cancelled
            return np.r_[r, hold * u] if hold else r

        x0 = np.clip(np.zeros(geom), lower / reach + 1e-9, upper / reach - 1e-9)
        sol = least_squares(residual, x0, bounds=(lower / reach, upper / reach), method="trf", x_scale=1.0,
                            diff_step=1e-4, max_nfev=max_iterations, xtol=1e-6, ftol=1e-8, gtol=1e-10)
        p, iterations, converged = sol.x * reach, int(sol.nfev), bool(sol.status > 0)

    c, r, a, bodies = linear(p)
    k = len(free)
    for j, i in enumerate(free):
        bodies[i] = bodies[i].with_susceptibility(min(max(c[j], lo_chi), hi_chi))
    regional = model.regional if not fit_regional else (float(c[k] - c[k + 1] * centre / span), float(c[k + 1] / span))
    out = replace(model, bodies=tuple(bodies), regional=regional)
    before = rms(o - model.calculate(d, h, y))
    at_limit = tuple(model.bodies[i].name for j, i in enumerate(free)
                     if c[j] <= lo_chi + 1e-9 * (hi_chi - lo_chi) or c[j] >= hi_chi - 1e-9 * (hi_chi - lo_chi))

    sd, trade = {}, ()
    if mode != "shape" and free:
        # Scatter of the readings about the fit -> covariance of all fitted quantities together.
        labels = [f"susceptibility of {model.bodies[i].name}" for i in free]
        cols = [a[:, j] for j in range(k)]
        if mode == "position":
            step = 1e-3 * span
            for j, i in enumerate(free):
                for axis, what in ((0, "sideways position"), (1, "depth")):
                    def at(s, i=i, axis=axis):
                        b = bodies[i].moved(*(s if q == axis else 0.0 for q in (0, 1)))
                        g, rem = model._response(b, d, h, y)
                        return b.magnetization.susceptibility * g + rem
                    labels.append(f"{what} of {model.bodies[i].name}")
                    room = bodies[i].top_depth + float(h.min())
                    s = min(step, 0.2 * room) if room > 0 else step
                    cols.append((at(s) - at(-s)) / (2 * s))
        jac = np.column_stack(cols + [trend])
        scale = np.linalg.norm(jac, axis=0)
        good = scale > 0
        u, s, vt = np.linalg.svd(jac[:, good] / scale[good], full_matrices=False)
        if s.size and s[-1] > 1e-10 * s[0] and d.size > good.sum():
            s2 = float(r @ r) / (d.size - good.sum())
            cov = (vt.T / s**2) @ vt * s2
            std = np.sqrt(np.diag(cov)) / scale[good]
            names = [n for n, g in zip(labels + ["regional"] * trend.shape[1], good) if g]
            sd = {n: float(v) for n, v in zip(names, std) if n != "regional"}
            corr = cov / np.sqrt(np.outer(np.diag(cov), np.diag(cov)))
            trade = tuple(f"{names[i]} and {names[j]} (correlation {corr[i, j]:+.2f})"
                          for i in range(len(names)) for j in range(i + 1, len(names))
                          if abs(corr[i, j]) > 0.9 and "regional" not in (names[i], names[j]))
    return FitResult(out, mode, before, rms(r), iterations, converged, sd, trade, at_limit)


# =========================================================================================
# A straight profile from a survey line
# =========================================================================================


@dataclass(frozen=True)
class Profile:
    """Readings along one line, placed on the straight line that fits their positions best."""

    distance: np.ndarray
    observed: np.ndarray
    #: Horizontal distance to the left of the straight line.
    offset: np.ndarray
    x: np.ndarray
    y: np.ndarray
    azimuth: float
    #: Row numbers in the dataset.
    rows: np.ndarray

    @property
    def length(self) -> float:
        return float(np.ptp(self.distance))


def straight_profile(x, y, observed, *, rows=None, keep_direction: bool = False) -> Profile:
    """Project positions on their best straight line.

    Distance runs from west to east (south to north for a north–south line), so the
    section is drawn as a map reader expects; ``keep_direction`` keeps the order of the
    readings instead (for a profile drawn from A to B).
    """
    x, y, o = (np.asarray(a, float) for a in (x, y, observed))
    rows = np.arange(x.size) if rows is None else np.asarray(rows)
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(o)
    x, y, o, rows = x[ok], y[ok], o[ok], rows[ok]
    if x.size < 5:
        raise ParameterError("A profile needs at least five readings with a position and a value.")
    xm, ym = x.mean(), y.mean()
    _, s, vt = np.linalg.svd(np.column_stack([x - xm, y - ym]), full_matrices=False)
    if s[0] == 0:
        raise ParameterError("All readings of this line are at the same place.")
    e, n = vt[0]
    az = float(np.degrees(np.arctan2(e, n))) % 360.0
    if keep_direction:
        flip = (x[-1] - x[0]) * e + (y[-1] - y[0]) * n < 0
    else:
        flip = az >= 179.999999
    if flip:
        e, n, az = -e, -n, (az + 180.0) % 360.0
    dist = (x - xm) * e + (y - ym) * n
    off = -(x - xm) * n + (y - ym) * e
    order = np.argsort(dist, kind="stable")
    dist = dist[order]
    return Profile(dist - dist[0], o[order], off[order], x[order], y[order], az, rows[order])
