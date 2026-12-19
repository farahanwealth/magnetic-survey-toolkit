"""Drawing of profile models: readings and calculated anomaly above, the section below."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from matplotlib.figure import Figure
from matplotlib.patches import Polygon

from magsurvey.core.dataset import SurveyDataset
from magsurvey.modelling.bodies import InducingField
from magsurvey.modelling.profile_model import SectionModel, rms

#: Colours of the bodies, in order (light background, dark background). Each body also
#: carries its name in the section, so that nothing depends on colour alone.
BODY_COLOURS = (("#2a78d6", "#3987e5"), ("#eb6834", "#d95926"), ("#1baf7a", "#199e70"), ("#eda100", "#c98500"),
                ("#e87ba4", "#d55181"), ("#008300", "#008300"), ("#4a3aa7", "#9085e9"), ("#e34948", "#e66767"))


@dataclass(frozen=True)
class SectionLook:
    """Colours of the parts that are not bodies (defaults: print style)."""

    text: str = "#1B232C"
    muted: str = "#5A6573"
    faint: str = "#8A939E"
    line: str = "#111111"
    border: str = "#C9C5BB"
    surface: str = "#FFFFFF"
    dark: bool = False


def body_colour(i: int, dark: bool = False) -> str:
    return BODY_COLOURS[i % len(BODY_COLOURS)][1 if dark else 0]


def compass(azimuth: float) -> str:
    return ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[int(round((azimuth % 360) / 45)) % 8]


def draw_section(fig, model: SectionModel, distance, observed, up, parts, *, title: str = "", length_unit: str = "m",
                 depth: float | None = None, view: tuple[float, float] | None = None, selected: int | None = None,
                 sketch=None, look: SectionLook | None = None):
    """Two linked axes: the profile and the section. ``parts``: each body's anomaly.
    ``selected``: the body whose corners are shown as handles. Returns (profile axes, section axes)."""
    look = look or SectionLook()
    top, sec = fig.subplots(2, 1, sharex=True, height_ratios=(1, 1.15))
    reg = model.regional_values(distance)
    calc = reg + sum(parts, np.zeros_like(reg))
    top.plot(distance, observed, ".", ms=2.5 if distance.size > 400 else 5, color=look.muted, label="readings", zorder=2)
    top.plot(distance, calc, "-", lw=2, color=look.line, label="calculated", zorder=4)
    top.plot(distance, reg, "--", lw=1.1, color=look.faint, label="regional", zorder=1)
    if len(model.bodies) > 1:
        for i, c in enumerate(parts):
            top.plot(distance, reg + c, "-", lw=1.2, color=body_colour(i, look.dark), zorder=3)
    top.set_ylabel("Anomaly [nT]")
    top.set_title((f"{title}: " if title else "") + f"misfit {rms(observed - calc):.3g} nT (RMS)", loc="left")
    lo, hi = top.get_ylim()
    top.set_ylim(lo, hi + 0.2 * (hi - lo))  # room for the legend above the curves
    top.legend(fontsize=8, ncols=3, loc="upper left", frameon=False, borderaxespad=0.2, columnspacing=1.2,
               handlelength=1.6)
    top.grid(True, lw=0.4)
    d0, d1 = view or (float(distance[0]), float(distance[-1]))
    if depth is None:
        depth = default_depth(model, float(np.ptp(distance)))
    sec.axhline(0, color=look.border, lw=1.0, zorder=1)
    sec.plot(distance, -up, "-", lw=1.2, color=look.faint, zorder=1)
    for i, b in enumerate(model.bodies):
        col = body_colour(i, look.dark)
        sec.add_patch(Polygon(b.xz, closed=True, fc=col, ec=col, alpha=0.75 if i == selected else 0.5, lw=2, zorder=3))
        cx, cz = b.centroid
        sec.text(cx, cz, f"{b.name}\n{b.magnetization.susceptibility:.3g} SI", ha="center", va="center", fontsize=8,
                 color=look.text, zorder=6, clip_on=True,
                 bbox=dict(boxstyle="round,pad=0.2", fc=look.surface, ec="none", alpha=0.8))
        if i == selected:
            sec.plot(b.xz[:, 0], b.xz[:, 1], "o", ms=8, mfc=look.surface, mec=col, mew=2, zorder=5)
    if sketch:
        v = np.array(sketch)
        sec.plot(v[:, 0], v[:, 1], "o-", color=look.text, lw=1.5, ms=6, zorder=6)
    sec.set_xlim(d0, d1)
    sec.set_ylim(depth, -max(0.04 * depth, 1.25 * float(np.max(up))))
    sec.set_xlabel(f"Distance [{length_unit}]   ({compass(model.azimuth + 180)} → {compass(model.azimuth)})")
    sec.set_ylabel(f"Depth [{length_unit}]")
    sec.grid(True, lw=0.3)
    return top, sec


def default_depth(model: SectionModel, length: float) -> float:
    """Depth shown: a fifth more than the deepest body, at least a third of the profile."""
    return max(1.2 * max((b.bottom_depth for b in model.bodies), default=0.0), length / 3)


def stored_section(ds: SurveyDataset) -> tuple[SectionModel, np.ndarray, np.ndarray, np.ndarray, list[np.ndarray]]:
    """(model, distance, readings, sensor height, each body's anomaly) of a saved profile model."""
    s = ds.meta.extra["section_model"]
    model = SectionModel.from_dict({k: s[k] for k in ("bodies", "regional", "strike") if k in s},
                                   InducingField(*s["field"]), s["azimuth"])
    df = ds.data
    parts = [df[f"from {b.name}"].to_numpy(float) for b in model.bodies]
    return model, df["distance"].to_numpy(float), df["observed"].to_numpy(float), df["sensor_height"].to_numpy(float), parts


def section_figure(ds: SurveyDataset, figsize=(7.5, 6.5), dpi: int = 110) -> Figure:
    """Figure of a dataset made by ``modelling.profile_model`` (export and reports)."""
    from magsurvey.viz.maps import _watermark, short_title

    model, d, o, up, parts = stored_section(ds)
    fig = Figure(figsize=figsize, dpi=dpi, constrained_layout=True)
    unit = {"metre": "m", "unknown": "units"}.get(ds.meta.xy_unit, ds.meta.xy_unit)
    top, _ = draw_section(fig, model, d, o, up, parts, title=short_title(ds.name), length_unit=unit)
    top.title.set_fontsize(9)
    _watermark(top, ds.meta)
    return fig
