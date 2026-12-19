"""Map and profile plotting (matplotlib), shared by the GUI and reports.

Display conventions
-------------------
* **Colour stretch**: ``linear`` (min–max after percentile clipping) or
  ``histeq`` (histogram equalisation: each colour covers an equal number of
  grid cells). Histogram equalisation is the usual default for magnetic maps
  because anomaly amplitudes are strongly skewed; the colour bar then has
  non-linear tick spacing.
* **Colour maps**: the default is ``magrainbow``, the conventional colour scale
  of published aeromagnetic maps: blue lows through green and yellow to red and
  magenta highs, shown with histogram equalisation and sun shading. Its
  lightness does not rise steadily: the bright yellow and cyan bands can read as
  boundaries that are not in the data (Crameri et al., 2020), so the perceptually
  uniform ``viridis``, ``cividis`` and ``magma`` are offered for checking
  whether an edge is real. Diverging ``RdBu_r`` is the default for zero-centred
  quantities (derivatives, residuals). ``jet`` is not offered. In the
  interface, the user's last choice becomes their default.
* **Sun shading** (hill-shading) emphasises gradients and lineaments; the
  illumination azimuth biases which strikes are enhanced, so try several.
* Synthetic datasets are watermarked "SYNTHETIC".
"""

from __future__ import annotations

from dataclasses import dataclass, field

import matplotlib
import numpy as np
from matplotlib import colors as mcolors
from matplotlib.axes import Axes
from matplotlib.cm import ScalarMappable
from matplotlib.colors import LightSource
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from matplotlib.text import Text

from magsurvey.core.dataset import GridDataset, SurveyDataset

#: Blue → cyan → green → yellow → red → magenta → pale pink: the conventional look of
#: published aeromagnetic maps (a generic rainbow extended into magenta for the highs).
#: (position, colour) anchors: green/yellow hold the middle, magenta only the top ~10 %.
MAGRAINBOW = [(0.00, "#0000b4"), (0.08, "#0050ff"), (0.16, "#00b4ff"), (0.24, "#00e6b4"), (0.33, "#00d200"),
              (0.42, "#64e600"), (0.50, "#c8f000"), (0.56, "#ffff00"), (0.64, "#ffc000"), (0.72, "#ff7800"),
              (0.80, "#ff2800"), (0.88, "#e6003c"), (0.94, "#ff00c8"), (1.00, "#ffb4ff")]
if "magrainbow" not in matplotlib.colormaps:
    matplotlib.colormaps.register(mcolors.LinearSegmentedColormap.from_list("magrainbow", MAGRAINBOW, N=256))

#: The default colour scale: the conventional colours of published aeromagnetic maps.
DEFAULT_CMAP = "magrainbow"
#: The default for zero-centred quantities (derivatives, residuals): diverging about zero.
DEFAULT_SIGNED_CMAP = "RdBu_r"
#: The standard aeromagnetic colours first, then the perceptually uniform maps, the
#: diverging ones and the other rainbows.
COLORMAPS = ("magrainbow", "viridis", "cividis", "magma", "gray", "RdBu_r", "coolwarm", "turbo", "Spectral_r")
#: Not perceptually uniform: their lightness does not rise steadily.
RAINBOWS = ("magrainbow", "turbo", "Spectral_r")
STRETCHES = ("histeq", "linear", "symmetric")


class HistEqNorm(mcolors.Normalize):
    """Histogram-equalisation normalisation (monotonic, invertible)."""

    def __init__(self, data: np.ndarray, n_quantiles: int = 256):
        d = np.asarray(data, float)
        d = d[np.isfinite(d)]
        if d.size == 0:
            d = np.array([0.0, 1.0])
        q = np.linspace(0, 1, n_quantiles)
        levels = np.quantile(d, q)
        # np.interp needs strictly increasing sample points: add a negligible ramp
        # (1e-9 of the data range) so tied quantiles (flat data) stay ordered.
        span = float(levels[-1] - levels[0]) or 1.0
        self._levels = levels + np.linspace(0.0, 1e-9 * span, n_quantiles)
        self._q = q
        super().__init__(vmin=float(self._levels[0]), vmax=float(self._levels[-1]))

    def __call__(self, value, clip=None):
        v = np.ma.asarray(value, dtype=float)
        out = np.interp(v.filled(np.nan), self._levels, self._q)
        return np.ma.masked_invalid(out)

    def inverse(self, value):
        return np.interp(np.asarray(value, float), self._q, self._levels)


@dataclass
class MapStyle:
    cmap: str = DEFAULT_CMAP
    stretch: str = "histeq"
    clip_percent: tuple[float, float] = (1.0, 99.0)
    contour_interval: float | None = None
    contour_color: str = "k"
    contour_width: float = 0.4
    contour_labels: bool = False
    shade: bool = False
    sun_azimuth: float = 45.0
    sun_elevation: float = 45.0
    vertical_exaggeration: float = 1.0
    colorbar: bool = True
    title: str | None = None
    scale_bar: bool = True
    north_arrow: bool = True
    show_points: bool = False
    grid_lines: bool = False
    #: Draw a longitude/latitude graticule (needs a declared projected CRS).
    graticule: bool = False
    #: Fixed colour limits (a linear scale), e.g. to compare the layers of a 3-D model.
    limits: tuple[float, float] | None = None
    extra: dict = field(default_factory=dict)


def _norm_for(values: np.ndarray, style: MapStyle):
    if style.limits is not None:
        lo, hi = style.limits
        return mcolors.Normalize(lo, hi if hi > lo else lo + 1.0)
    v = values[np.isfinite(values)]
    if v.size == 0:
        return mcolors.Normalize(0, 1)
    if style.stretch == "histeq":
        # Equalisation is already robust to outliers; use the full range so the
        # colour bar shows the true minimum and maximum.
        return HistEqNorm(v)
    lo, hi = np.percentile(v, style.clip_percent)
    if style.stretch == "symmetric":
        m = max(abs(lo), abs(hi)) or 1.0
        return mcolors.Normalize(-m, m)
    if hi <= lo:
        hi = lo + 1.0
    return mcolors.Normalize(lo, hi)


def _set_aspect(ax: Axes, lat: np.ndarray | None = None) -> None:
    """Equal scale in both directions; for longitude/latitude axes one degree of
    longitude is cos(latitude) times shorter than a degree of latitude."""
    if lat is not None and np.isfinite(lat).any():
        c = float(np.cos(np.deg2rad(np.nanmedian(lat))))
        ax.set_aspect(1.0 / max(c, 0.05))
    else:
        ax.set_aspect("equal")


def short_title(name: str, keep: int = 3, width: int = 60) -> str:
    """Dataset names encode their lineage ("raw | diurnal | grid | RTP"); for figure
    titles keep the source name and the last steps, wrapped to ``width``."""
    import textwrap

    parts = name.split(" | ")
    if len(parts) > keep + 1:
        parts = [parts[0], "…"] + parts[-keep:]
    return "\n".join(textwrap.wrap(" | ".join(parts), width))


def unit_label(meta) -> str:
    u = meta.field_unit or ""
    return f"{meta.quantity or meta.field_kind.value} [{u}]" if u else (meta.quantity or "")


def _axis_labels(ax: Axes, meta, geographic: bool = False) -> None:
    if geographic or meta.xy_unit == "degree":
        ax.set_xlabel("Longitude [°]")
        ax.set_ylabel("Latitude [°]")
    else:
        unit = {"metre": "m", "unknown": "units unknown"}.get(meta.xy_unit, meta.xy_unit)
        ax.set_xlabel(f"Easting [{unit}]")
        ax.set_ylabel(f"Northing [{unit}]")
    # Full coordinates, never an offset such as "+5.207e6" (users read positions off maps)
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.tick_params(labelsize=8)


def style_colorbar(cb, norm, n_ticks: int = 9) -> None:
    """For histogram-equalised maps put ticks at equal-area quantiles (otherwise
    linear ticks bunch at the ends of the non-linear scale)."""
    if isinstance(norm, HistEqNorm):
        ticks = norm.inverse(np.linspace(0, 1, n_ticks))
        cb.set_ticks(ticks)
        cb.set_ticklabels(tick_labels(ticks))
    cb.ax.tick_params(labelsize=7)


def tick_labels(ticks) -> list[str]:
    """Readable labels: whole numbers for large values (48 712, not 4.87e+04)."""
    t = np.asarray(ticks, float)
    big = np.nanmax(np.abs(t)) if t.size else 0.0
    if big >= 1000:
        return [f"{v:.0f}" for v in t]
    return [f"{v:.3g}" for v in t]


def nice_length(span: float) -> float:
    target = span / 5.0
    if target <= 0:
        return 1.0
    p = 10 ** np.floor(np.log10(target))
    for m in (1, 2, 5, 10):
        if m * p >= target:
            return float(m * p)
    return float(10 * p)


def add_scale_bar(ax: Axes, xy_unit: str) -> None:
    """A scale bar in the lower left corner. It follows the view: after a zoom it has a
    new length and stays in its corner."""
    if xy_unit not in ("metre", "m", "foot", "US survey foot"):
        return
    unit = "m" if xy_unit in ("metre", "m") else "ft"
    back = Rectangle((0, 0), 1, 1, facecolor="white", alpha=0.75, edgecolor="none", zorder=9)
    bar = Rectangle((0, 0), 1, 1, facecolor="k", edgecolor="k", zorder=10)
    text = Text(ha="center", va="bottom", fontsize=8, zorder=10,
                bbox=dict(facecolor="white", alpha=0.7, edgecolor="none", pad=1))

    def place(_ax=None) -> None:
        (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
        w, h = x1 - x0, y1 - y0
        length = nice_length(abs(w))
        xs, ys = x0 + 0.05 * w, y0 + 0.05 * h
        back.set_bounds(xs - 0.01 * w, ys - 0.012 * h, length + 0.02 * w, 0.07 * h)
        bar.set_bounds(xs, ys, length, 0.012 * h)
        text.set_position((xs + length / 2, ys + 0.0264 * h))
        text.set_text(f"{length / 1000:g} km" if (unit == "m" and length >= 1000) else f"{length:g} {unit}")

    place()
    for artist in (back, bar):
        ax.add_patch(artist)
    ax.add_artist(text)
    for artist in (back, bar, text):
        artist.set_clip_on(True)
        artist.set_in_layout(False)  # or a bar left outside the view would shrink the map at every redraw
    for limits in ("xlim_changed", "ylim_changed"):
        ax.callbacks.connect(limits, place)


def _nice_degree_step(span: float, max_lines: int = 7) -> float:
    for s in (0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0):
        if span / s <= max_lines:
            return s
    return 30.0


def add_graticule(ax: Axes, crs: str | None, color: str = "0.15") -> bool:
    """Lines of constant longitude and latitude, drawn as true curves in the
    projected map, labelled inside the bottom and left edges. Returns False if the
    CRS is undeclared or geographic (then the axes already are lon/lat)."""
    from pyproj import CRS, Transformer

    if not crs:
        return False
    c = CRS.from_user_input(crs)
    if c.is_geographic:
        return False
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    fwd = Transformer.from_crs(c, 4326, always_xy=True)
    inv = Transformer.from_crs(4326, c, always_xy=True)
    t = np.linspace(0, 1, 60)
    bx = np.r_[x0 + t * (x1 - x0), np.full(60, x1), x1 - t * (x1 - x0), np.full(60, x0)]
    by = np.r_[np.full(60, y0), y0 + t * (y1 - y0), np.full(60, y1), y1 - t * (y1 - y0)]
    lon, lat = fwd.transform(bx, by)
    lon_step = _nice_degree_step(np.ptp(lon))
    lat_step = _nice_degree_step(np.ptp(lat))
    pad = dict(facecolor="white", alpha=0.75, edgecolor="none", pad=0.6)
    lats = np.linspace(lat.min(), lat.max(), 200)
    for lo in np.arange(np.ceil(lon.min() / lon_step) * lon_step, lon.max() + 1e-9, lon_step):
        xs, ys = inv.transform(np.full_like(lats, lo), lats)
        ax.plot(xs, ys, lw=0.5, color=color, alpha=0.7, zorder=8)
        xb = np.interp(y0, ys, xs) if ys[0] < ys[-1] else xs[0]
        if x0 <= xb <= x1:
            near = 0.03 * (x1 - x0)
            ha = "left" if xb - x0 < near else "right" if x1 - xb < near else "center"
            ax.text(xb, y0, f"{round(abs(lo), 6):g}°{'E' if lo >= 0 else 'W'}", fontsize=7, ha=ha, va="bottom",
                    zorder=11, bbox=pad, clip_on=True).set_in_layout(False)
    lons = np.linspace(lon.min(), lon.max(), 200)
    for la in np.arange(np.ceil(lat.min() / lat_step) * lat_step, lat.max() + 1e-9, lat_step):
        xs, ys = inv.transform(lons, np.full_like(lons, la))
        ax.plot(xs, ys, lw=0.5, color=color, alpha=0.7, zorder=8)
        yl = np.interp(x0, xs, ys) if xs[0] < xs[-1] else ys[0]
        # the bottom edge carries the longitude labels; avoid collisions in the corners
        if y0 + 0.05 * (y1 - y0) < yl < y1 - 0.02 * (y1 - y0):
            ax.text(x0, yl, f"{round(abs(la), 6):g}°{'N' if la >= 0 else 'S'}", fontsize=7, ha="left",
                    va="center", zorder=11, bbox=pad, clip_on=True).set_in_layout(False)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    return True


def add_north_arrow(ax: Axes, grid_north: bool = True) -> None:
    ax.annotate("", xy=(0.95, 0.95), xytext=(0.95, 0.85), xycoords="axes fraction",
                arrowprops=dict(facecolor="k", width=3, headwidth=9, headlength=9), zorder=10)
    ax.text(0.95, 0.955, "N" if not grid_north else "GN", transform=ax.transAxes, ha="center",
            va="bottom", fontsize=9, fontweight="bold", zorder=10)


def _watermark(ax: Axes, meta) -> None:
    if meta.is_synthetic:
        ax.text(0.5, 0.5, "SYNTHETIC", transform=ax.transAxes, fontsize=36, color="k", alpha=0.08,
                ha="center", va="center", rotation=30, zorder=20)


def plot_grid(ax: Axes, grid: GridDataset, style: MapStyle | None = None, points: SurveyDataset | None = None):
    """Draw a grid as a colour image (+ optional shading, contours, points).

    Returns the mappable (for colour bars)."""
    style = style or MapStyle()
    v = np.asarray(grid.values, float)
    norm = _norm_for(v, style)
    cmap = matplotlib.colormaps[style.cmap]
    xmin, xmax, ymin, ymax = grid.extent
    ext = (xmin - grid.dx / 2, xmax + grid.dx / 2, ymin - grid.dy / 2, ymax + grid.dy / 2)
    if style.shade:
        ls = LightSource(azdeg=style.sun_azimuth, altdeg=style.sun_elevation)
        filled = np.where(np.isfinite(v), v, np.nanmean(v))
        rgb = ls.shade(filled, cmap=cmap, norm=norm, blend_mode="soft",
                       vert_exag=style.vertical_exaggeration, dx=grid.dx, dy=grid.dy)
        rgb[..., 3] = np.where(np.isfinite(v), 1.0, 0.0)
        ax.imshow(rgb, origin="lower", extent=ext, interpolation="nearest")
        mappable = ScalarMappable(norm=norm, cmap=cmap)
    else:
        mappable = ax.imshow(np.ma.masked_invalid(v), origin="lower", extent=ext, cmap=cmap, norm=norm,
                             interpolation="nearest")
    if style.contour_interval and style.contour_interval > 0 and np.isfinite(v).any():
        lo = np.floor(np.nanmin(v) / style.contour_interval) * style.contour_interval
        hi = np.ceil(np.nanmax(v) / style.contour_interval) * style.contour_interval
        levels = np.arange(lo, hi + style.contour_interval / 2, style.contour_interval)
        if 1 < levels.size <= 500:
            cs = ax.contour(grid.x, grid.y, np.ma.masked_invalid(v), levels=levels, colors=style.contour_color,
                            linewidths=style.contour_width)
            if style.contour_labels:
                ax.clabel(cs, fontsize=6, fmt="%g")
    if points is not None and points.has("x") and points.has("y"):
        px, py = points.xy()
        ax.plot(px, py, ".", ms=1.0, color="k", alpha=0.5)
    ax.set_xlim(ext[0], ext[1])
    ax.set_ylim(ext[2], ext[3])
    _set_aspect(ax, grid.y if grid.meta.xy_unit == "degree" else None)
    _axis_labels(ax, grid.meta)
    ax.set_title(style.title if style.title is not None else short_title(grid.name), fontsize=9)
    if style.grid_lines:
        ax.grid(True, lw=0.3, alpha=0.5)
    if style.graticule:
        add_graticule(ax, grid.meta.crs)
    if style.scale_bar:
        add_scale_bar(ax, grid.meta.xy_unit)
    if style.north_arrow:
        add_north_arrow(ax, grid_north=bool(grid.meta.crs))
    _watermark(ax, grid.meta)
    return mappable


def plot_survey(ax: Axes, ds: SurveyDataset, *, color_by_field: bool = True, cmap: str = DEFAULT_CMAP,
                flag_column: str | None = None, marker_size: float = 4.0, title: str | None = None,
                max_points: int = 150_000, graticule: bool = False):
    """Survey-location map coloured by the field values; flagged records circled.

    Datasets with more than ``max_points`` records are thinned *for display only*
    (every k-th record; the colour scale still uses all values; flagged records are
    always drawn) and the title says so.
    """
    geographic = not (ds.has("x") and ds.has("y"))
    # datasets with only longitude/latitude columns are drawn in degrees (with the
    # 1/cos(latitude) aspect that keeps shapes undistorted near the centre)
    x, y = (ds.values("lon"), ds.values("lat")) if geographic else ds.xy()
    geographic = geographic or ds.meta.xy_unit == "degree"
    n = x.size
    step = int(np.ceil(n / max_points)) if max_points and n > max_points else 1
    sel = slice(None, None, step)
    mappable = None
    if color_by_field and ds.has("field"):
        f = ds.field_values()
        norm = _norm_for(f, MapStyle(stretch="histeq"))
        mappable = ax.scatter(x[sel], y[sel], c=f[sel], s=marker_size if step == 1 else marker_size * 0.5,
                              cmap=cmap, norm=norm, linewidths=0, rasterized=True)
    else:
        ax.plot(x[sel], y[sel], ".", ms=marker_size / 2, color="0.3")
    if step > 1:
        title = (title if title is not None else short_title(ds.name)) + \
            f"\n(display: 1 in {step} of {n:,} points)"
    if flag_column and flag_column in ds.data.columns:
        fl = ds.data[flag_column].to_numpy(bool)
        if fl.any():
            ax.scatter(x[fl], y[fl], s=marker_size * 8, facecolors="none", edgecolors="red", linewidths=0.8,
                       label=f"{flag_column} ({int(fl.sum())})")
            ax.legend(loc="lower right", fontsize=7)
    _set_aspect(ax, y if geographic else None)
    _axis_labels(ax, ds.meta, geographic)
    ax.set_title(title if title is not None else short_title(ds.name), fontsize=9)
    if graticule and not geographic:
        add_graticule(ax, ds.meta.crs)
    add_scale_bar(ax, ds.meta.xy_unit)
    _watermark(ax, ds.meta)
    return mappable


def grid_figure(grid: GridDataset, style: MapStyle | None = None, figsize=(7.5, 6.5), dpi=110,
                points: SurveyDataset | None = None) -> Figure:
    """Standalone figure (used for export and reports)."""
    style = style or MapStyle()
    fig = Figure(figsize=figsize, dpi=dpi, constrained_layout=True)
    ax = fig.add_subplot(111)
    m = plot_grid(ax, grid, style, points)
    if style.colorbar:
        cb = fig.colorbar(m, ax=ax, shrink=0.85)
        cb.set_label(unit_label(grid.meta), fontsize=8)
        style_colorbar(cb, m.norm)
    return fig


def survey_figure(ds: SurveyDataset, figsize=(7.5, 6.5), dpi=110, flag_column: str | None = None) -> Figure:
    fig = Figure(figsize=figsize, dpi=dpi, constrained_layout=True)
    ax = fig.add_subplot(111)
    m = plot_survey(ax, ds, flag_column=flag_column)
    if m is not None:
        cb = fig.colorbar(m, ax=ax, shrink=0.85)
        cb.set_label(unit_label(ds.meta), fontsize=8)
        style_colorbar(cb, m.norm)
    return fig


def profile_figure(distance: np.ndarray, series: dict[str, np.ndarray], *, xlabel="Distance [m]",
                   ylabel="nT", title="Profile", flags: np.ndarray | None = None,
                   figsize=(8, 3.5), dpi=110) -> Figure:
    fig = Figure(figsize=figsize, dpi=dpi, constrained_layout=True)
    ax = fig.add_subplot(111)
    for name, vals in series.items():
        ax.plot(distance, vals, lw=1.0, label=name)
    if flags is not None and len(series):
        first = next(iter(series.values()))
        fl = np.asarray(flags, bool)
        ax.plot(np.asarray(distance)[fl], np.asarray(first)[fl], "o", mfc="none", mec="red", label="flagged")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontsize=10)
    ax.grid(True, lw=0.3, alpha=0.6)
    if len(series) > 1 or flags is not None:
        ax.legend(fontsize=8)
    return fig
