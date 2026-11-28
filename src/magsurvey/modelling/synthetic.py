"""Synthetic survey and grid generation.

Every dataset produced here is flagged ``is_synthetic=True`` and its name and
description say so. Synthetic data are used for teaching (what does a dyke look
like at inclination 10° vs 60°?), for demonstrating processing artefacts, and as
**test oracles**: because the true field is known exactly, the error of every
processing step can be measured.

Also provided: simplified synthetic *raw* acquisition (absolute total field
with an IGRF main field, a synthetic diurnal variation and noise) to exercise the
full correction chain end to end. The diurnal model is a sum of sinusoids, which
is a teaching simplification, **not** a physical model of the solar-quiet (Sq)
variation.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from magsurvey.core.dataset import (
    ColumnRoles,
    DatasetMeta,
    FieldKind,
    GridDataset,
    Provenance,
    SurveyDataset,
)
from magsurvey.modelling.bodies import InducingField, Source, total_field
from magsurvey.modelling.dipole import exact_total_field_anomaly, total_field_anomaly


@dataclass(frozen=True)
class SurveyLayout:
    """Regular line survey geometry in local or projected metric coordinates."""

    x_min: float = 0.0
    x_max: float = 2000.0
    y_min: float = 0.0
    y_max: float = 2000.0
    line_spacing: float = 100.0
    station_spacing: float = 10.0
    #: "NS" lines run north–south (constant x); "EW" lines run east–west.
    line_direction: str = "NS"
    #: Spacing of perpendicular tie lines; ``None`` for no ties.
    tie_spacing: float | None = None
    #: Sensor height above datum (m, z up).
    height: float = 1.0

    def __post_init__(self) -> None:
        if self.line_direction not in ("NS", "EW"):
            raise ValueError("line_direction must be 'NS' or 'EW'")
        if self.line_spacing <= 0 or self.station_spacing <= 0:
            raise ValueError("Line and station spacing must be positive")
        if not (self.x_max > self.x_min and self.y_max > self.y_min):
            raise ValueError("Survey extent must have x_max > x_min and y_max > y_min")


def layout_points(layout: SurveyLayout) -> pd.DataFrame:
    """Station positions along traverse (and optional tie) lines.

    Line numbering follows a common convention: traverse lines 1000, 1010, ...
    and tie lines 5000, 5010, ... (``line_type`` column = "line" / "tie").
    """
    frames = []

    def add_lines(fixed_min, fixed_max, spacing, along_min, along_max, step, ns, kind, base):
        fixed = np.arange(fixed_min, fixed_max + 1e-9 * spacing, spacing)
        along = np.arange(along_min, along_max + 1e-9 * step, step)
        for k, f in enumerate(fixed):
            # Alternate flight direction (bidirectional flying/walking).
            a = along if k % 2 == 0 else along[::-1]
            x = np.full(a.size, f) if ns else a
            y = a if ns else np.full(a.size, f)
            frames.append(
                pd.DataFrame(
                    {
                        "line": base + 10 * k,
                        "line_type": kind,
                        "station": np.arange(a.size),
                        "x": x,
                        "y": y,
                    }
                )
            )

    L = layout
    ns = L.line_direction == "NS"
    if ns:
        add_lines(L.x_min, L.x_max, L.line_spacing, L.y_min, L.y_max, L.station_spacing, True, "line", 1000)
        if L.tie_spacing:
            add_lines(L.y_min, L.y_max, L.tie_spacing, L.x_min, L.x_max, L.station_spacing, False, "tie", 5000)
    else:
        add_lines(L.y_min, L.y_max, L.line_spacing, L.x_min, L.x_max, L.station_spacing, False, "line", 1000)
        if L.tie_spacing:
            add_lines(L.x_min, L.x_max, L.tie_spacing, L.y_min, L.y_max, L.station_spacing, True, "tie", 5000)
    df = pd.concat(frames, ignore_index=True)
    df["z"] = L.height
    return df


def forward_tmi(
    sources: list[Source],
    east: np.ndarray,
    north: np.ndarray,
    up: np.ndarray,
    inducing: InducingField,
    exact: bool = False,
) -> np.ndarray:
    """Total-field anomaly (nT) of a set of sources.

    ``exact=False`` returns the projection f̂·ΔB (standard approximation);
    ``exact=True`` returns |F + ΔB| − |F|.
    """
    be, bn, bu = total_field(sources, east, north, up, inducing)
    if exact:
        return exact_total_field_anomaly(be, bn, bu, inducing.intensity_nt, inducing.direction)
    return total_field_anomaly(be, bn, bu, inducing.direction)


def _synthetic_meta(name: str, kind: FieldKind, description: str, crs, xy_unit, provenance, extra):
    if not name.lower().startswith("synthetic"):
        name = f"SYNTHETIC {name}"
    return DatasetMeta(
        name=name,
        field_kind=kind,
        field_unit="nT",
        quantity="synthetic total-field anomaly" if kind == FieldKind.ANOMALY else "synthetic total field",
        crs=crs,
        xy_unit=xy_unit,
        is_synthetic=True,
        description="SYNTHETIC DATA - computed from a forward model, not observed. " + description,
        provenance=provenance,
        extra=extra,
    )


def synthetic_survey(
    sources: list[Source],
    layout: SurveyLayout,
    inducing: InducingField,
    *,
    noise_std: float = 0.0,
    seed: int | None = 0,
    exact: bool = False,
    crs: str | None = None,
    origin: tuple[float, float] = (0.0, 0.0),
    name: str = "SYNTHETIC survey",
    provenance: Provenance | None = None,
) -> SurveyDataset:
    """Synthetic total-field-anomaly line survey (``FieldKind.ANOMALY``).

    Coordinates are ``origin + local`` coordinates. With ``crs=None`` they are
    local Cartesian metres.
    """
    df = layout_points(layout)
    tmi = forward_tmi(sources, df["x"].to_numpy(), df["y"].to_numpy(), df["z"].to_numpy(), inducing, exact)
    df["tmi_true"] = tmi
    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, noise_std, tmi.shape) if noise_std > 0 else np.zeros_like(tmi)
    df["tmi"] = tmi + noise
    df["x"] = df["x"] + origin[0]
    df["y"] = df["y"] + origin[1]
    roles = ColumnRoles(x="x", y="y", field="tmi", elevation="z", line="line", line_type="line_type",
                        station="station")
    prov = provenance or Provenance(operation="modelling.synthetic_survey", parameters={})
    meta = _synthetic_meta(
        name, FieldKind.ANOMALY,
        f"{len(sources)} source(s); inducing field F={inducing.intensity_nt} nT, "
        f"I={inducing.inclination}°, D={inducing.declination}°; noise σ={noise_std} nT.",
        crs, "metre", prov,
        {"sources": [s.to_dict() for s in sources],
         "inducing_field": {"intensity_nt": inducing.intensity_nt, "inclination": inducing.inclination,
                            "declination": inducing.declination},
         "noise_std": noise_std, "seed": seed, "exact_tmi": exact},
    )
    meta = replace(meta, survey={
        "survey_type": "synthetic", "line_spacing": layout.line_spacing,
        "station_spacing": layout.station_spacing, "sensor_height_m": layout.height,
        "line_direction": layout.line_direction})
    return SurveyDataset(data=df, roles=roles, meta=meta)


def synthetic_grid(
    sources: list[Source],
    inducing: InducingField,
    *,
    x0: float,
    y0: float,
    nx: int,
    ny: int,
    dx: float,
    dy: float | None = None,
    height: float = 1.0,
    exact: bool = False,
    name: str = "SYNTHETIC grid",
    provenance: Provenance | None = None,
) -> GridDataset:
    """Synthetic total-field anomaly evaluated on a regular grid at ``height``."""
    dy = dx if dy is None else dy
    x = x0 + dx * np.arange(nx)
    y = y0 + dy * np.arange(ny)
    E, N = np.meshgrid(x, y)
    U = np.full_like(E, height)
    tmi = forward_tmi(sources, E, N, U, inducing, exact)
    prov = provenance or Provenance(operation="modelling.synthetic_grid", parameters={})
    meta = _synthetic_meta(
        name, FieldKind.ANOMALY,
        f"{len(sources)} source(s) evaluated at height {height} m.", None, "metre", prov,
        {"sources": [s.to_dict() for s in sources], "height": height},
    )
    return GridDataset(values=tmi, x0=x0, y0=y0, dx=dx, dy=dy, meta=meta)


def synthetic_diurnal(
    t_seconds: np.ndarray,
    *,
    amplitude_nt: float = 30.0,
    period_hours: float = 24.0,
    phase_hours: float = 12.0,
    micropulsation_nt: float = 2.0,
    seed: int | None = 1,
) -> np.ndarray:
    """Simplified synthetic external-field variation (nT) at times ``t_seconds``.

    A daily sinusoid plus smaller 40-min and 7-min components and a set of weak
    sinusoids with seeded random periods (10–120 min) and phases. It is a
    deterministic function of time, so a base station and a rover sampling at
    different instants see the *same* variation. A teaching/testing signal only;
    not a physical model of Sq variation.
    """
    t = np.asarray(t_seconds, float)
    w = 2 * np.pi / (period_hours * 3600.0)
    v = amplitude_nt * np.sin(w * (t - phase_hours * 3600.0))
    v += micropulsation_nt * np.sin(2 * np.pi * t / 2400.0)
    v += 0.5 * micropulsation_nt * np.sin(2 * np.pi * t / 420.0 + 1.0)
    rng = np.random.default_rng(seed)
    periods = rng.uniform(600.0, 7200.0, 8)
    phases = rng.uniform(0, 2 * np.pi, 8)
    amps = rng.uniform(0.1, 0.4, 8) * micropulsation_nt
    for a, p, ph in zip(amps, periods, phases):
        v += a * np.sin(2 * np.pi * t / p + ph)
    return v
