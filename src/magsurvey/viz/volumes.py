"""Figures of 3-D models: a depth slice with two vertical sections."""

from __future__ import annotations

import matplotlib
import numpy as np
from matplotlib.axes import Axes
from matplotlib.colors import Normalize
from matplotlib.figure import Figure

from magsurvey.core.dataset import VolumeDataset
from magsurvey.viz.maps import DEFAULT_CMAP, DEFAULT_SIGNED_CMAP, MapStyle, _watermark, plot_grid, short_title


def volume_limits(vol: VolumeDataset) -> tuple[float, float]:
    """One colour scale for the whole model, so that its layers can be compared: from 0, or
    symmetric about 0 if the model has negative values."""
    v = vol.values[np.isfinite(vol.values)]
    if not v.size:
        return 0.0, 1.0
    top = float(np.abs(v).max()) or 1.0
    return (-top if v.min() < 0 else 0.0), top


def default_cmap(vol: VolumeDataset) -> str:
    """A diverging scale if the model has negative values, so that 0 has a neutral colour."""
    return DEFAULT_SIGNED_CMAP if volume_limits(vol)[0] < 0 else DEFAULT_CMAP


def length_unit(vol: VolumeDataset) -> str:
    return {"metre": "m", "unknown": "units"}.get(vol.meta.xy_unit, vol.meta.xy_unit)


def value_label(vol: VolumeDataset) -> str:
    unit = f" [{vol.meta.field_unit}]" if vol.meta.field_unit else ""
    return f"{vol.meta.quantity or 'value'}{unit}"


def plot_volume_section(ax: Axes, vol: VolumeDataset, x1: float, y1: float, x2: float, y2: float, *,
                        cmap: str | None = None, n: int = 600, labels: tuple[str, str] = ("A", "B"),
                        limits: tuple[float, float] | None = None):
    """Vertical section from (x1, y1) to (x2, y2): the cells the line crosses, at their true size."""
    length = float(np.hypot(x2 - x1, y2 - y1))
    t = (np.arange(n) + 0.5) / n
    v = vol.section(x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    m = ax.pcolormesh(np.linspace(0, length, n + 1), vol.depth_edges, np.ma.masked_invalid(v),
                      cmap=matplotlib.colormaps[cmap or default_cmap(vol)], norm=Normalize(*(limits or volume_limits(vol))), shading="flat",
                      rasterized=True)
    ax.set_ylim(vol.depth_edges[-1], vol.depth_edges[0])
    ax.set_xlim(0, length)
    ax.set_xlabel(f"Distance from {labels[0]} [{length_unit(vol)}]")
    ax.set_ylabel(f"Depth [{length_unit(vol)}]")
    for x, s, ha in ((0, labels[0], "left"), (length, labels[1], "right")):
        ax.text(x, 1.01, s, transform=ax.get_xaxis_transform(), ha=ha, va="bottom", fontweight="bold", fontsize=9)
    return m


def volume_figure(vol: VolumeDataset, *, layer: int | None = None, cmap: str | None = None, figsize=(7.5, 8.0),
                  dpi: int = 110) -> Figure:
    """A depth slice (through the strongest cell unless ``layer`` is given) and the
    west–east and south–north sections through the strongest cell."""
    k, i, j = vol.strongest()
    k = k if layer is None else int(layer)
    lim, cmap = volume_limits(vol), cmap or default_cmap(vol)
    west, east, south, north = vol.extent
    fig = Figure(figsize=figsize, dpi=dpi, constrained_layout=True)
    top, a, b = fig.subplots(3, 1, height_ratios=(3.2, 1, 1))
    d0, d1 = vol.depth_edges[k], vol.depth_edges[k + 1]
    title = f"{short_title(vol.name)}\nDepth {d0:.4g}–{d1:.4g} {length_unit(vol)}"
    m = plot_grid(top, vol.layer(k), MapStyle(cmap=cmap, limits=lim, title=title))
    for (x1, y1, x2, y2), ax, names in (((west, vol.y[i], east, vol.y[i]), a, ("W", "E")),
                                        ((vol.x[j], south, vol.x[j], north), b, ("S", "N"))):
        top.plot([x1, x2], [y1, y2], "-", color="k", lw=0.7)
        plot_volume_section(ax, vol, x1, y1, x2, y2, cmap=cmap, labels=names, limits=lim)
    fig.colorbar(m, ax=[top, a, b], shrink=0.6, label=value_label(vol))
    _watermark(a, vol.meta)
    return fig
