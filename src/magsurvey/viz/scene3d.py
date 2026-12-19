"""Three-dimensional views.

Two kinds, with different vertical axes, never mixed in one figure:

* **Relief** (:func:`plot_relief`): a grid drawn as a surface whose height is the
  field value, coloured with the same colour map and stretch as the map. Highs
  and lows, gradients and the symmetry of anomalies are easy to read; the
  vertical axis is in the field's unit, and its exaggeration is arbitrary.
* **Scene** (:func:`plot_scene`): positions in space, all in length units: a grid
  as a coloured plane at its observation height, with the Euler depth estimates
  made from it drawn at their depths below; or a survey's readings at their
  elevations (drape flying, ground surveys over topography).

Both use matplotlib's 3D axes, which draw each object as a whole, back to front:
where a plane and points overlap, the plane is drawn semi-transparent so that
estimates below it stay visible. Large grids are reduced, by averaging blocks of
nodes, to at most ``MAX_SIDE`` nodes a side; this is for display only.
"""

from __future__ import annotations

import matplotlib
import numpy as np
from matplotlib import cm
from matplotlib import colors as mcolors
from matplotlib.colors import LightSource
from matplotlib.ticker import MaxNLocator
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401 - registers the 3D projection

from magsurvey.core.dataset import GridDataset, SurveyDataset
from magsurvey.viz.maps import MapStyle, _norm_for, short_title, style_colorbar, unit_label

#: Most grid nodes per side drawn in 3D (blocks of nodes are averaged).
MAX_SIDE = 160
#: Most survey readings drawn in a scene (a regular subsample).
MAX_POINTS = 40_000
#: Height of the relief at exaggeration 1, as a fraction of the larger horizontal side.
RELIEF_HEIGHT = 0.35
#: Exaggerations offered automatically (the user can type any other value).
NICE_EXAGGERATIONS = (1, 1.5, 2, 3, 4, 5, 7.5, 10, 15, 20, 30, 50)


def _block_mean(values: np.ndarray, s: int) -> np.ndarray:
    if s <= 1:
        return values
    ny, nx = (values.shape[0] // s) * s, (values.shape[1] // s) * s
    v = values[:ny, :nx].reshape(ny // s, s, nx // s, s)
    with np.errstate(invalid="ignore"):
        cnt = np.isfinite(v).sum(axis=(1, 3))
        tot = np.nansum(v, axis=(1, 3))
    return np.where(cnt > 0, tot / np.maximum(cnt, 1), np.nan)


def reduced(grid: GridDataset, max_side: int = MAX_SIDE):
    """(X, Y, V, step): node coordinates and values after block averaging."""
    s = max(1, int(np.ceil(max(grid.ny, grid.nx) / max_side)))
    V = _block_mean(grid.values, s)
    x = grid.x0 + grid.dx * (np.arange(V.shape[1]) * s + (s - 1) / 2)
    y = grid.y0 + grid.dy * (np.arange(V.shape[0]) * s + (s - 1) / 2)
    X, Y = np.meshgrid(x, y)
    return X, Y, V, s


def _vertex_colours(V, cmap, norm, shade: bool, dx: float, dy: float):
    """(filled values, RGBA per node); nodes in gaps are filled for the geometry
    and made fully transparent."""
    finite = np.isfinite(V)
    filled = np.where(finite, V, np.nanmedian(V) if finite.any() else 0.0)
    if shade and min(V.shape) > 2:
        rgba = LightSource(azdeg=315, altdeg=45).shade(filled, cmap=cmap, norm=norm, blend_mode="soft",
                                                       vert_exag=1.0, dx=dx, dy=dy)
    else:
        rgba = cmap(norm(filled))
    rgba = np.array(rgba, dtype=float)
    # a quad takes the colour of its first corner: hide quads that touch a gap
    hide = ~finite
    hide[:-1, :] |= ~finite[1:, :]
    hide[:, :-1] |= ~finite[:, 1:]
    rgba[hide, 3] = 0.0
    return filled, rgba


def _surface(ax, X, Y, Z, rgba):
    """A surface with one colour per quad, given as one array. (Passing a colour
    per quad through ``facecolors`` converts them one by one, which takes about a
    second for a 160 × 160 grid.)"""
    surf = ax.plot_surface(X, Y, Z, rcount=Z.shape[0], ccount=Z.shape[1], cmap="gray", linewidth=0,
                           antialiased=False)
    surf.set_array(None)
    surf.set_facecolor(rgba[:-1, :-1].reshape(-1, 4))
    surf.set_edgecolor("none")
    return surf


def _len(meta) -> str:
    return {"metre": "m", "degree": "deg", "unknown": "units"}.get(meta.xy_unit, meta.xy_unit)


def _axes(ax, xspan: float, yspan: float, zfrac: float) -> None:
    """Box proportions, few ticks, and full coordinates (never an offset such as
    "+5.207e6", as on the maps)."""
    m = max(xspan, yspan) or 1.0
    ax.set_box_aspect((max(xspan, 1e-9) / m, max(yspan, 1e-9) / m, max(zfrac, 1e-3)), zoom=1.1)
    for axis, n in ((ax.xaxis, 4), (ax.yaxis, 4), (ax.zaxis, 4)):
        axis.set_major_locator(MaxNLocator(n))
    ax.ticklabel_format(axis="both", style="plain", useOffset=False)
    ax.tick_params(labelsize=7, pad=1)


def _zlimits(ax, lo: float, hi: float, span_hint: float) -> None:
    if not (np.isfinite(lo) and np.isfinite(hi)):
        return
    if hi - lo <= 1e-9 * max(abs(lo), abs(hi), 1.0):  # everything at one level: one tick, at it
        pad = max(1.0, 0.02 * span_hint)
        ax.set_zlim(lo - pad, hi + pad)
        ax.set_zticks([lo])
    else:
        pad = 0.04 * (hi - lo)
        ax.set_zlim(lo - pad, hi + pad)


def get_cmap(name: str):
    return matplotlib.colormaps[name]


def nice_exaggeration(target: float) -> float:
    """The offered exaggeration nearest to ``target`` (on a log scale), from 1 to 50."""
    t = float(np.clip(target, NICE_EXAGGERATIONS[0], NICE_EXAGGERATIONS[-1]))
    return min(NICE_EXAGGERATIONS, key=lambda e: abs(np.log(e / t)))


def scene_exaggeration(horizontal: float, vertical: float, fraction: float = 0.3) -> float:
    """An exaggeration that makes a vertical extent ``fraction`` of the larger
    horizontal side; 1 (true scale) if the vertical extent is already that large
    or zero."""
    if not (vertical > 0 and horizontal > 0):
        return 1.0
    return nice_exaggeration(fraction * horizontal / vertical)


def plot_relief(ax, grid: GridDataset, style: MapStyle | None = None, *, exaggeration: float = 1.0,
                shade: bool = True):
    """The grid as a surface whose height is the field value. ``exaggeration``
    scales the relief: 1 makes its full range 35 % of the larger horizontal side."""
    style = style or MapStyle()
    X, Y, V, s = reduced(grid)
    cmap = get_cmap(style.cmap)
    norm = _norm_for(grid.values, style)
    Z, rgba = _vertex_colours(V, cmap, norm, shade, grid.dx * s, grid.dy * s)
    _surface(ax, X, Y, Z, rgba)
    lu = _len(grid.meta)
    ax.set_xlabel(f"Easting [{lu}]", labelpad=4, fontsize=8)
    ax.set_ylabel(f"Northing [{lu}]", labelpad=4, fontsize=8)
    ax.set_zlabel(f"[{grid.meta.field_unit}]" if grid.meta.field_unit else "", labelpad=2, fontsize=8)
    _axes(ax, float(np.ptp(X)), float(np.ptp(Y)), RELIEF_HEIGHT * exaggeration)
    if np.isfinite(V).any():
        _zlimits(ax, float(np.nanmin(V)), float(np.nanmax(V)), 1.0)
    ax.set_title(short_title(grid.name), loc="left", fontsize=9)
    sm = cm.ScalarMappable(norm=norm, cmap=cmap)
    sm.set_array([])
    return sm


def plot_scene(ax, *, grid: GridDataset | None = None, grid_height: float = 0.0,
               depths: list[tuple[str, np.ndarray, np.ndarray, np.ndarray]] = (),
               survey: SurveyDataset | None = None, style: MapStyle | None = None, exaggeration: float = 1.0):
    """Objects at their positions in space (all in length units).

    ``grid`` is drawn as a coloured plane at ``grid_height``; ``depths`` are
    (label, x, y, depth below the datum) sets drawn at height −depth; ``survey``
    readings are drawn at their elevations. ``exaggeration`` 1 is true scale.
    Returns the colour mappables (field, depth), either of which may be None."""
    style = style or MapStyle()
    cmap = get_cmap(style.cmap)
    field_sm = depth_sm = None
    zs, xs, ys = [], [], []
    meta = grid.meta if grid is not None else survey.meta if survey is not None else None
    if grid is not None:
        X, Y, V, s = reduced(grid)
        norm = _norm_for(grid.values, style)
        _, rgba = _vertex_colours(V, cmap, norm, False, grid.dx * s, grid.dy * s)
        rgba[..., 3] = np.minimum(rgba[..., 3], 0.4 if len(depths) else 1.0)
        _surface(ax, X, Y, np.full_like(X, grid_height), rgba)
        field_sm = cm.ScalarMappable(norm=norm, cmap=cmap)
        field_sm.set_array([])
        zs.append(grid_height)
        xs += [X.min(), X.max()]
        ys += [Y.min(), Y.max()]
    sets = [(lab, np.asarray(x, float), np.asarray(y, float), np.asarray(d, float)) for lab, x, y, d in depths]
    sets = [t for t in sets if t[3].size]
    if sets:
        all_d = np.concatenate([t[3] for t in sets])
        lo, hi = float(np.nanmin(all_d)), float(np.nanmax(all_d))
        dnorm = mcolors.Normalize(lo, hi if hi > lo else lo + 1.0)
        dcmap = get_cmap("magma_r")
        markers = "o^sDv<>"
        for k, (label, x, y, d) in enumerate(sets):
            ax.scatter(x, y, -d, c=d, cmap=dcmap, norm=dnorm, s=16, marker=markers[k % len(markers)],
                       edgecolors="0.15", linewidths=0.3, depthshade=False, label=label)
            xs += [float(np.min(x)), float(np.max(x))]
            ys += [float(np.min(y)), float(np.max(y))]
        zs += [-hi, -lo]
        depth_sm = cm.ScalarMappable(norm=dnorm, cmap=dcmap)
        depth_sm.set_array([])
        if len(sets) > 1:
            ax.legend(loc="upper left", fontsize=7, framealpha=0.8)
    if survey is not None:
        sx, sy = survey.xy()
        v = survey.field_values()
        z = (np.asarray(survey.column("elevation"), float) if survey.has("elevation")
             else np.zeros(survey.n_records))
        ok = np.isfinite(sx) & np.isfinite(sy) & np.isfinite(z) & np.isfinite(v)
        idx = np.flatnonzero(ok)[:: max(1, int(np.ceil(ok.sum() / MAX_POINTS)))]
        if idx.size:
            norm = _norm_for(v[ok], style)
            ax.scatter(sx[idx], sy[idx], z[idx], c=v[idx], cmap=cmap, norm=norm, s=2, depthshade=False,
                       linewidths=0)
            field_sm = cm.ScalarMappable(norm=norm, cmap=cmap)
            field_sm.set_array([])
            zs += [float(z[idx].min()), float(z[idx].max())]
            xs += [float(sx[idx].min()), float(sx[idx].max())]
            ys += [float(sy[idx].min()), float(sy[idx].max())]
    lu = _len(meta) if meta is not None else "m"
    ax.set_xlabel(f"Easting [{lu}]", labelpad=4, fontsize=8)
    ax.set_ylabel(f"Northing [{lu}]", labelpad=4, fontsize=8)
    ax.set_zlabel(f"Height [{lu}]" if survey is None else f"Elevation [{lu}]", labelpad=2, fontsize=8)
    xspan = (max(xs) - min(xs)) if xs else 1.0
    yspan = (max(ys) - min(ys)) if ys else 1.0
    zspan = (max(zs) - min(zs)) if len(zs) > 1 else 0.0
    m = max(xspan, yspan) or 1.0
    # true scale × exaggeration, but never flatter than 4 % or taller than 1.5 × the larger side
    _axes(ax, xspan, yspan, min(max(zspan * exaggeration / m, 0.04), 1.5))
    if zs:
        _zlimits(ax, min(zs), max(zs), m)
    title = grid.name if grid is not None else survey.name if survey is not None else ""
    ax.set_title(short_title(title), loc="left", fontsize=9)
    return field_sm, depth_sm


def style_axes(ax, *, pane: str, grid: str, text: str) -> None:
    """Pane, grid-line and label colours (e.g. for a dark interface theme)."""
    for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
        axis.set_pane_color(mcolors.to_rgba(pane, 0.55))
        axis._axinfo["grid"]["color"] = mcolors.to_rgba(grid, 0.6)  # no public setter in matplotlib
        axis._axinfo["grid"]["linewidth"] = 0.4
        axis.line.set_color(grid)
        axis.label.set_color(text)
    ax.tick_params(colors=text)
    ax.title.set_color(text)


def colorbar(fig, ax, mappable, label: str = ""):
    """A colour bar beside a 3D axes, with equal-area ticks for histogram-equalised maps."""
    cb = fig.colorbar(mappable, ax=ax, shrink=0.6, pad=0.12, fraction=0.04)  # room for the z label
    style_colorbar(cb, mappable.norm)
    if label:
        cb.set_label(label, fontsize=8)
    return cb


def field_label(meta) -> str:
    return unit_label(meta)


def plot_volume(ax, vol, style: MapStyle | None = None, *, cutoff: float, exaggeration: float = 1.0):
    """The outer faces of the cells of a 3-D model whose values are at least ``cutoff`` in size.
    Returns the mappable for a colour bar. Exaggeration 1 is true scale."""
    from matplotlib.cm import ScalarMappable
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    from magsurvey.viz.volumes import volume_limits

    style = style or MapStyle()
    norm = mcolors.Normalize(*volume_limits(vol))
    cmap = matplotlib.colormaps[style.cmap]
    west, east, south, north = vol.extent
    edges = (-vol.depth_edges, np.linspace(south, north, vol.ny + 1), np.linspace(west, east, vol.nx + 1))
    mask = np.pad(np.nan_to_num(np.abs(vol.values), nan=-np.inf) >= cutoff, 1)
    inner = (slice(1, -1),) * 3
    faces, values, shade = [], [], []
    for axis, (light_lo, light_hi) in enumerate(((1.0, 0.6), (0.75, 0.85), (0.8, 0.9))):  # top brightest
        others = [a for a in range(3) if a != axis]
        for side, light in ((0, light_lo), (1, light_hi)):
            shown = mask[inner] & ~np.roll(mask, 1 if side == 0 else -1, axis)[inner]
            idx = np.argwhere(shown)
            if not len(idx):
                continue
            quad = np.empty((len(idx), 4, 3))
            for c, (a, b) in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
                corner = {axis: side, others[0]: a, others[1]: b}
                for d, column in ((0, 2), (1, 1), (2, 0)):
                    quad[:, c, column] = edges[d][idx[:, d] + corner[d]]
            faces.append(quad)
            values.append(vol.values[tuple(idx.T)])
            shade.append(np.full(len(idx), light))
    if faces:
        rgba = cmap(norm(np.concatenate(values)))
        rgba[:, :3] *= np.concatenate(shade)[:, None]
        ax.add_collection3d(Poly3DCollection(np.concatenate(faces), facecolors=rgba, edgecolors=rgba, linewidths=0.2))
    lu = {"metre": "m", "degree": "deg", "unknown": "units"}.get(vol.meta.xy_unit, vol.meta.xy_unit)
    ax.set_xlim(west, east)
    ax.set_ylim(south, north)
    ax.set_zlim(-vol.depth_edges[-1], -vol.depth_edges[0])
    ax.set_box_aspect((east - west, north - south, exaggeration * float(np.ptp(vol.depth_edges))))
    ax.set_xlabel(f"Easting [{lu}]")
    ax.set_ylabel(f"Northing [{lu}]")
    ax.set_zlabel(f"Height [{lu}]")
    return ScalarMappable(norm=norm, cmap=cmap)
