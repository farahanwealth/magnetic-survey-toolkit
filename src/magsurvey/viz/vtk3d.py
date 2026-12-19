"""GPU 3D scenes with PyVista (VTK): what the 3D tab draws when the computer has
OpenGL 3.2 or later.

The same three views as :mod:`magsurvey.viz.scene3d` (the matplotlib fallback),
with real lighting, hidden surfaces and smooth interaction:

* **relief**: the grid as a lit surface whose height is the field value;
* **depths**: the grid as a transparent plane at its observation height, with
  Euler depth estimates as spheres at their depths;
* **readings**: a survey's lines at their elevations.

Vertical exaggeration multiplies the heights of the geometry itself, so spheres
stay round; the axes are drawn here, with round tick values labelled in TRUE
units. Colours follow the map: the same colour map and the same stretch; with
histogram equalisation the colour bar is labelled with the values at equal-area
steps, as on the map.

Two things are avoided because they fail on some graphics drivers (found on an
AMD Radeon with OpenGL 4.6): depth peeling (blank images with transparency) and
points drawn as screen-space spheres (nothing drawn). Spheres are real geometry.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from matplotlib.ticker import MaxNLocator

from magsurvey.core.dataset import GridDataset, SurveyDataset
from magsurvey.viz.maps import HistEqNorm, MapStyle, _norm_for, tick_labels
from magsurvey.viz.scene3d import RELIEF_HEIGHT, reduced

#: Most grid nodes per side drawn on the GPU (larger grids are block-averaged).
MAX_SIDE = 800
#: Most survey readings drawn.
MAX_POINTS = 400_000


def probe_command() -> list[str]:
    """The command that checks OpenGL in a separate process: the command-line
    program next to the application when frozen, else this Python."""
    import sys
    from pathlib import Path

    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        cli = exe.with_name("magsurvey.exe") if exe.name.lower() != "magsurvey.exe" else exe
        return [str(cli), "probe-3d"]
    return [sys.executable, "-m", "magsurvey.cli", "probe-3d"]


def _run_probe(extra: list[str], timeout: float):
    import subprocess
    import sys

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    return subprocess.run(probe_command() + extra, capture_output=True, text=True, timeout=timeout,
                          creationflags=flags)


def gpu_views_check(timeout: float = 180.0) -> tuple[bool, bool, str]:
    """(OpenGL usable, all 3D views drawn, reason): draws the views on
    synthetic data in a separate process, where a VTK crash cannot take the caller
    down. Used by the self-test."""
    import subprocess

    try:
        r = _run_probe(["--views"], timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, False, f"the OpenGL check could not run ({type(exc).__name__})"
    lines = {ln.split(" ", 1)[0]: ln for ln in r.stdout.splitlines() if ln.startswith(("opengl ", "views "))}
    gl = lines.get("opengl", "").split(" ", 2)
    if len(gl) < 2 or gl[1] != "1":
        reason = gl[2] if len(gl) > 2 else "the OpenGL check failed (the graphics driver may not offer OpenGL 3.2)"
        return False, False, reason
    v = lines.get("views", "").split(" ", 2)
    if len(v) >= 2 and v[1] == "1":
        return True, True, ""
    return True, False, (v[2] if len(v) > 2 else f"the drawing process stopped (exit code {r.returncode})")


def opengl_available(timeout: float = 90.0) -> tuple[bool, str]:
    """(usable, reason if not): whether VTK can render on this computer, checked
    in a separate process (a driver without OpenGL 3.2 may abort the process
    that tries, instead of raising an error)."""
    import subprocess

    try:
        r = _run_probe([], timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"the OpenGL check could not run ({type(exc).__name__})"
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("opengl ")]
    if r.returncode != 0 or not lines:
        return False, "the OpenGL check failed (the graphics driver may not offer OpenGL 3.2)"
    parts = lines[-1].split(" ", 2)
    return (parts[1] == "1"), (parts[2] if len(parts) > 2 else "")


@dataclass
class Scene:
    """What was drawn: the vertical scale (drawing height = true height × zscale)
    and the data, for the value read-out under the mouse."""

    kind: str  # "relief", "depths", "readings" or "volume"
    zscale: float = 1.0
    grid: GridDataset | None = None
    unit: str = ""
    length_unit: str = "m"
    #: depth sets: label -> (x, y, depth below the datum)
    depths: dict = field(default_factory=dict)
    survey_xyzv: tuple | None = None
    plane_height: float = 0.0
    side: float = 1.0
    #: the 3-D model (a VolumeDataset)
    volume: object | None = None
    #: actors picked first (the depth spheres), then the others (surface, plane, lines)
    pick_first: list = field(default_factory=list)
    pick_main: list = field(default_factory=list)
    #: drawing-coordinate points that the camera should keep in view
    fit_points: np.ndarray | None = None
    #: fraction of the view's height kept free at the bottom (a horizontal colour bar)
    reserve_bottom: float = 0.0


def _length_unit(meta) -> str:
    return {"metre": "m", "degree": "deg", "unknown": "units"}.get(meta.xy_unit, meta.xy_unit)


def colour_scalars(values: np.ndarray, reference: np.ndarray, style: MapStyle, n_labels: int = 7):
    """(scalars to colour by, colour limits, colour-bar annotations or None).

    With histogram equalisation the colours are driven by the equalised value
    (0–1) and the colour bar is labelled with the field values at its quantiles."""
    norm = _norm_for(reference, style)
    if isinstance(norm, HistEqNorm):
        s = np.asarray(norm(np.asarray(values, float)), float)
        q = np.linspace(0.0, 1.0, n_labels)
        labels = tick_labels(norm.inverse(q))
        return s, (0.0, 1.0), {float(a): lab for a, lab in zip(q, labels)}
    return np.asarray(values, float), (float(norm.vmin), float(norm.vmax)), None


def _surface_from(X, Y, Z, values, finite):
    import pyvista as pv

    mesh = pv.StructuredGrid(X, Y, Z)
    mesh["value"] = values.ravel(order="F")
    mesh["valid"] = finite.ravel(order="F").astype(np.uint8)
    if not finite.all():
        mesh = mesh.threshold(0.5, scalars="valid", all_scalars=True)
    return mesh.extract_surface(algorithm="dataset_surface")


def relief_mesh(grid: GridDataset, zscale: float = 1.0, max_side: int = MAX_SIDE):
    """The grid as a surface with height = value × ``zscale``; cells touching
    no-data nodes are removed. Point data: ``value`` (true values)."""
    X, Y, V, _ = reduced(grid, max_side)
    finite = np.isfinite(V)
    filled = np.where(finite, V, np.nanmedian(V) if finite.any() else 0.0)
    mesh = _surface_from(X, Y, filled * zscale, filled, finite)
    return mesh.compute_normals(cell_normals=False, split_vertices=False)


def plane_mesh(grid: GridDataset, height: float, max_side: int = MAX_SIDE):
    """The grid as a flat surface at drawing height ``height``. Point data: ``value``."""
    X, Y, V, _ = reduced(grid, max_side)
    finite = np.isfinite(V)
    return _surface_from(X, Y, np.full_like(X, height), np.where(finite, V, 0.0), finite)


def survey_lines(survey: SurveyDataset, zscale: float = 1.0, max_points: int = MAX_POINTS):
    """Each survey line as a polyline at its elevations × ``zscale`` (points only if
    there is no line column). Point data: ``value``. Returns (mesh, has_lines)."""
    import pyvista as pv

    x, y = survey.xy()
    v = survey.field_values()
    z = np.asarray(survey.column("elevation"), float) if survey.has("elevation") else np.zeros(survey.n_records)
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z) & np.isfinite(v)
    step = max(1, int(np.ceil(ok.sum() / max_points)))
    idx = np.flatnonzero(ok)[::step]
    mesh = pv.PolyData(np.column_stack([x[idx], y[idx], z[idx] * zscale]))
    mesh["value"] = v[idx]
    if not survey.has("line"):
        return mesh, False
    lid = np.asarray(survey.line_ids())[idx]
    cells, start = [], 0
    for end in list(np.flatnonzero(lid[1:] != lid[:-1]) + 1) + [len(idx)]:
        if end - start >= 2:
            cells.append(np.concatenate([[end - start], np.arange(start, end)]))
        start = end
    if cells:
        mesh.lines = np.concatenate(cells)
    return mesh, bool(cells)


# ---------------------------------------------------------------------------
# axes and colour bars
# ---------------------------------------------------------------------------


def _ticks(lo: float, hi: float, n: int = 5) -> np.ndarray:
    t = MaxNLocator(n).tick_values(lo, hi)
    span = hi - lo
    return t[(t >= lo - 1e-9 * abs(span)) & (t <= hi + 1e-9 * abs(span))]


def _fmt_coord(v: float, span: float) -> str:
    return f"{v:.0f}" if span >= 20 else f"{v:.4g}"


def draw_axes(pl, xr, yr, zr_true, zscale: float, *, titles: tuple[str, str, str], colour: str,
              box_colour: str, font_size: int = 11) -> np.ndarray:
    """Axes with round tick values in true units: easting along the south edge,
    northing along the west edge, height up the south-east corner (the corners
    that face the default camera), on a faint outline of the base."""
    import pyvista as pv

    (x0, x1), (y0, y1) = xr, yr
    z0, z1 = (zr_true[0], zr_true[1]) if zr_true[1] > zr_true[0] else (zr_true[0] - 1.0, zr_true[0] + 1.0)
    zs0, zs1 = z0 * zscale, z1 * zscale
    side = max(x1 - x0, y1 - y0) or 1.0
    pad, tick = 0.035 * side, 0.012 * side
    base = np.array([(x0, y0, zs0), (x1, y0, zs0), (x1, y1, zs0), (x0, y1, zs0), (x0, y0, zs0)], float)
    pl.add_mesh(pv.lines_from_points(base), color=box_colour, line_width=1, name="box", pickable=False)
    pl.add_mesh(pv.Line((x1, y0, zs0), (x1, y0, zs1)), color=colour, line_width=1, name="zaxis", pickable=False)
    pts, labels, segs = [], [], []
    for t in _ticks(x0, x1):
        pts.append((t, y0 - pad, zs0))
        labels.append(_fmt_coord(t, x1 - x0))
        segs += [(t, y0, zs0), (t, y0 - tick, zs0)]
    for t in _ticks(y0, y1):
        pts.append((x0 - pad, t, zs0))
        labels.append(_fmt_coord(t, y1 - y0))
        segs += [(x0, t, zs0), (x0 - tick, t, zs0)]
    for t in _ticks(z0, z1, 4):
        pts.append((x1 + pad, y0, t * zscale))
        labels.append(f"{t:.4g}")
        segs += [(x1, y0, t * zscale), (x1 + tick, y0, t * zscale)]
    if segs:
        pl.add_mesh(pv.line_segments_from_points(np.asarray(segs, float)), color=colour, line_width=1,
                    name="ticks", pickable=False)
    pl.add_point_labels(np.asarray(pts, float), labels, font_size=font_size - 1, text_color=colour, shape=None,
                        show_points=False, always_visible=True, justification_horizontal="center",
                        name="ticklabels", pickable=False)
    # titles away from the tick labels: easting below its axis, northing beyond the
    # north end of its axis, height above the top of its axis
    tpts = [((x0 + x1) / 2, y0 - 3.4 * pad, zs0), (x0 - pad, y1 + 2.0 * pad, zs0),
            (x1 + 2.2 * pad, y0, zs1 + 0.14 * (zs1 - zs0 or side))]
    pl.add_point_labels(np.asarray(tpts, float), list(titles), font_size=font_size, text_color=colour, bold=True,
                        shape=None, show_points=False, always_visible=True, justification_horizontal="center",
                        name="titles", pickable=False)
    # where the text sits, widened by about half a title's length, for the framing
    out = [np.asarray(pts, float), np.asarray(tpts, float)]
    for (tx, ty, tz) in tpts:
        out.append(np.array([(tx - 3 * pad, ty, tz), (tx + 3 * pad, ty, tz)], float))
    return np.vstack(out)


def _bar(pl, title: str, colour: str, annotations, position_x: float = 0.9, mapper=None, horizontal=False):
    if horizontal:  # bottom left, for a second colour bar
        return pl.add_scalar_bar(title=title, color=colour, vertical=False, position_x=0.03, position_y=0.06,
                                 width=0.28, height=0.08, title_font_size=12, label_font_size=10,
                                 n_labels=0 if annotations else 4, fmt="%.4g", shadow=False, mapper=mapper)
    return pl.add_scalar_bar(title=title, color=colour, vertical=True, position_x=position_x, position_y=0.2,
                             width=0.05, height=0.6, title_font_size=12, label_font_size=11,
                             n_labels=0 if annotations else 5, fmt="%.4g", shadow=False, mapper=mapper)


# ---------------------------------------------------------------------------
# the three views
# ---------------------------------------------------------------------------


def draw_relief(pl, grid: GridDataset, style: MapStyle, *, exaggeration: float = 1.0, contours: bool = False,
                text_colour: str = "black", line_colour: str = "black", box_colour: str = "#bbbbbb") -> Scene:
    """The grid as a lit surface; height and colour show the value. Exaggeration 1
    makes the field's range 35 % of the larger horizontal side."""
    v_all = grid.values[np.isfinite(grid.values)]
    rng = float(np.ptp(v_all)) if v_all.size else 1.0
    side = max(grid.nx * grid.dx, grid.ny * grid.dy)
    zscale = RELIEF_HEIGHT * exaggeration * side / (rng or 1.0)
    mesh = relief_mesh(grid, zscale)
    s, clim, ann = colour_scalars(mesh["value"], grid.values, style)
    mesh["colour"] = s
    unit = grid.meta.field_unit or ""
    surface = pl.add_mesh(mesh, scalars="colour", cmap=style.cmap, clim=clim, smooth_shading=True, specular=0.3,
                          specular_power=25, ambient=0.18, diffuse=0.85, show_scalar_bar=False, annotations=ann,
                          name="surface")
    _bar(pl, f"{unit}", text_colour, ann, 0.9)
    if contours:
        v = mesh["value"]
        levels = MaxNLocator(14).tick_values(np.nanpercentile(v, 1), np.nanpercentile(v, 99))
        iso = mesh.contour(isosurfaces=levels, scalars="value")
        if iso.n_points:
            iso.points[:, 2] += 0.003 * side  # just above the surface
            pl.add_mesh(iso, color=line_colour, line_width=1.3, name="contours", pickable=False)
    scene = Scene("relief", zscale=zscale, grid=grid, unit=unit, length_unit=_length_unit(grid.meta), side=side,
                  pick_main=[surface])
    b = mesh.bounds
    lu = scene.length_unit
    vv = mesh["value"]
    anchors = draw_axes(pl, (b[0], b[1]), (b[2], b[3]), (float(np.nanmin(vv)), float(np.nanmax(vv))), zscale,
                        titles=(f"Easting [{lu}]", f"Northing [{lu}]", f"[{unit}]"), colour=text_colour,
                        box_colour=box_colour)
    scene.fit_points = _fit_points([mesh], anchors)
    return scene


def draw_depths(pl, grid: GridDataset, height: float, depths: dict, style: MapStyle, *,
                exaggeration: float = 1.0, text_colour: str = "black", box_colour: str = "#bbbbbb") -> Scene:
    """The grid as a transparent plane at ``height``; each depth set (label ->
    (x, y, depth below the datum)) as spheres at height −depth. Exaggeration 1 is
    true scale."""
    import pyvista as pv

    z = float(exaggeration)
    plane = plane_mesh(grid, height * z)
    s, clim, ann = colour_scalars(plane["value"], grid.values, style, n_labels=4)  # a short horizontal bar
    plane["colour"] = s
    plane_actor = pl.add_mesh(plane, scalars="colour", cmap=style.cmap, clim=clim, opacity=0.6,
                              show_scalar_bar=False, lighting=False, name="plane", annotations=ann)
    unit = grid.meta.field_unit or ""
    spheres = []
    side = max(grid.nx * grid.dx, grid.ny * grid.dy)
    lu = _length_unit(grid.meta)
    all_d = np.concatenate([np.asarray(d[2], float) for d in depths.values()]) if depths else np.array([])
    all_d = all_d[np.isfinite(all_d)]
    if all_d.size:
        lo, hi = float(all_d.min()), float(all_d.max())
        ball = pv.Sphere(radius=0.0055 * side, theta_resolution=14, phi_resolution=10)
        mapper = None
        for k, (label, (x, y, d)) in enumerate(depths.items()):
            d = np.asarray(d, float)
            ok = np.isfinite(d)
            if not ok.any():
                continue
            cloud = pv.PolyData(np.column_stack([np.asarray(x, float)[ok], np.asarray(y, float)[ok], -d[ok] * z]))
            cloud["depth"] = d[ok]
            glyphs = cloud.glyph(geom=ball, scale=False, orient=False)
            actor = pl.add_mesh(glyphs, scalars="depth", cmap="magma_r", clim=(lo, hi if hi > lo else lo + 1.0),
                                smooth_shading=True, specular=0.4, show_scalar_bar=False, name=f"depths{k}")
            mapper = actor.mapper
            spheres.append(actor)
        if mapper is not None:
            _bar(pl, f"Depth {lu}", text_colour, None, 0.9, mapper=mapper)
    _bar(pl, f"Grid {unit}", text_colour, ann, mapper=plane_actor.mapper, horizontal=True)
    scene = Scene("depths", zscale=z, grid=grid, unit=unit, length_unit=lu, depths=depths, plane_height=height,
                  side=side, pick_first=spheres, pick_main=[plane_actor])
    b = plane.bounds
    zlo = -float(all_d.max()) if all_d.size else height - 1.0
    shown = [plane] + [pv.PolyData(np.column_stack([np.asarray(x, float), np.asarray(y, float),
                                                     -np.asarray(d, float) * z])) for x, y, d in depths.values()]
    anchors = draw_axes(pl, (b[0], b[1]), (b[2], b[3]), (min(zlo, height), height), z,
                        titles=(f"Easting [{lu}]", f"Northing [{lu}]", f"Height [{lu}]"), colour=text_colour,
                        box_colour=box_colour)
    scene.fit_points = _fit_points([m for m in shown if m.n_points], anchors)
    scene.reserve_bottom = 0.17  # the grid's colour bar lies along the bottom
    return scene


def draw_readings(pl, survey: SurveyDataset, style: MapStyle, *, exaggeration: float = 1.0,
                  text_colour: str = "black", box_colour: str = "#bbbbbb") -> Scene:
    """A survey's lines (or points) at their elevations, coloured by value.
    Exaggeration 1 is true scale."""
    z = float(exaggeration)
    mesh, lines = survey_lines(survey, z)
    s, clim, ann = colour_scalars(mesh["value"], mesh["value"], style)
    mesh["colour"] = s
    if lines:
        actor = pl.add_mesh(mesh, scalars="colour", cmap=style.cmap, clim=clim, line_width=4, show_scalar_bar=False,
                            annotations=ann, name="lines")
    else:
        actor = pl.add_mesh(mesh, scalars="colour", cmap=style.cmap, clim=clim, point_size=5,
                            show_scalar_bar=False, annotations=ann, name="lines")
    unit = survey.meta.field_unit or ""
    _bar(pl, f"{unit}", text_colour, ann, 0.9)
    x, y = survey.xy()
    zz = np.asarray(survey.column("elevation"), float) if survey.has("elevation") else np.zeros(survey.n_records)
    lu = _length_unit(survey.meta)
    b = mesh.bounds
    scene = Scene("readings", zscale=z, unit=unit, length_unit=lu, survey_xyzv=(x, y, zz, survey.field_values()),
                  side=max(b[1] - b[0], b[3] - b[2]), pick_main=[actor])
    anchors = draw_axes(pl, (b[0], b[1]), (b[2], b[3]), (b[4] / z, b[5] / z), z,
                        titles=(f"Easting [{lu}]", f"Northing [{lu}]", f"Elevation [{lu}]"), colour=text_colour,
                        box_colour=box_colour)
    scene.fit_points = _fit_points([mesh], anchors)
    return scene


def draw_volume(pl, vol, style: MapStyle, *, cutoff: float, exaggeration: float = 1.0, text_colour: str = "black",
                box_colour: str = "#bbbbbb") -> Scene:
    """The cells of a 3-D model whose values are at least ``cutoff`` in size, inside the model's
    outline. Exaggeration 1 is true scale."""
    import pyvista as pv

    from magsurvey.viz.volumes import volume_limits

    z = float(exaggeration)
    west, east, south, north = vol.extent
    grid = pv.RectilinearGrid(np.linspace(west, east, vol.nx + 1), np.linspace(south, north, vol.ny + 1),
                              -vol.depth_edges[::-1] * z)
    grid.cell_data["value"] = vol.values[::-1].ravel()
    grid.cell_data["size"] = np.nan_to_num(np.abs(vol.values[::-1]), nan=-np.inf).ravel()
    cells = grid.threshold(cutoff, scalars="size")
    lo, hi = volume_limits(vol)
    unit, lu = vol.meta.field_unit or "", _length_unit(vol.meta)
    actors = []
    if cells.n_cells:
        actors = [pl.add_mesh(cells, scalars="value", cmap=style.cmap, clim=(lo, hi), show_scalar_bar=False,
                              ambient=0.3, diffuse=0.75, name="cells")]
        _bar(pl, unit, text_colour, None, 0.9)
    pl.add_mesh(pv.Box(bounds=grid.bounds).extract_all_edges(), color=box_colour, line_width=1, name="outline",
                pickable=False)
    scene = Scene("volume", zscale=z, unit=unit, length_unit=lu, side=max(east - west, north - south),
                  pick_main=actors, volume=vol)
    anchors = draw_axes(pl, (west, east), (south, north), (-float(vol.depth_edges[-1]), -float(vol.depth_edges[0])), z,
                        titles=(f"Easting [{lu}]", f"Northing [{lu}]", f"Height [{lu}]"), colour=text_colour,
                        box_colour=box_colour)
    scene.fit_points = _fit_points([pv.Box(bounds=grid.bounds)], anchors)
    return scene


def _fit_points(meshes, anchors: np.ndarray, n: int = 3000) -> np.ndarray:
    """A sample of the drawn points plus the axis labels' positions, for framing."""
    parts = [np.asarray(anchors, float)]
    for m in meshes:
        pts = np.asarray(m.points)
        if len(pts):
            parts.append(pts[:: max(1, len(pts) // n)])
    return np.vstack(parts)


def set_camera(pl, preset: str = "oblique", points: np.ndarray | None = None, reserve_bottom: float = 0.0) -> None:
    """Camera presets: 'oblique' (from the south-south-west, about 35° up), 'top'
    (map view, north up), 'south' and 'west' (from those sides, 10° up). The
    scene is then zoomed to fill the view beside the colour bar (VTK's own reset
    fits it to the view's height, which leaves a wide view mostly empty)."""
    pl.view_xy()  # from above, north up
    cam = pl.camera
    if preset != "top":
        cam.Elevation(-55 if preset == "oblique" else -80)  # tip the camera to the south
        cam.OrthogonalizeViewUp()  # so that the next turn is about the vertical
        turn = {"oblique": -25.0, "south": 0.0, "west": -90.0}.get(preset, 0.0)
        if turn:
            cam.Azimuth(turn)
            cam.OrthogonalizeViewUp()
    pl.reset_camera()
    fill_view(pl, points, reserve_bottom=reserve_bottom)


def _project(ren, points):
    px, py = [], []
    for x, y, z in points:
        ren.SetWorldPoint(x, y, z, 1.0)
        ren.WorldToDisplay()
        dx, dy, _ = ren.GetDisplayPoint()
        px.append(dx)
        py.append(dy)
    return np.asarray(px), np.asarray(py)


def fill_view(pl, points: np.ndarray | None = None, fraction: float = 0.88, usable_width: float = 0.8,
              reserve_bottom: float = 0.0) -> None:
    """Zoom and pan so that ``points`` (the drawn geometry and the axis labels; by
    default the corners of the scene's box) fill ``fraction`` of the view's height
    or of its usable width (the colour bar takes the rest), centred there, and
    stay entirely inside it."""
    ren = pl.renderer
    w, h = ren.GetSize()
    if w < 50 or h < 50:
        return
    if points is None:
        b = np.asarray(pl.bounds, float)
        if not np.all(np.isfinite(b)):
            return
        points = np.array([(x, y, z) for x in b[0:2] for y in b[2:4] for z in b[4:6]], float)
    points = np.asarray(points, float)
    cam = pl.camera
    bottom = reserve_bottom * h
    tx, ty = usable_width * w / 2, (bottom + h) / 2
    for _ in range(4):  # perspective: zoom and centre a few times until it settles
        px, py = _project(ren, points)
        bw, bh = np.ptp(px), np.ptp(py)
        if bw <= 0 or bh <= 0:
            return
        zoom = min(fraction * usable_width * w / bw, fraction * (h - bottom) / bh)
        cam.Zoom(float(np.clip(zoom, 0.2, 5.0)))
        px, py = _project(ren, points)
        cx, cy = (px.max() + px.min()) / 2, (py.max() + py.min()) / 2
        # pan in the plane of the focal point, so a display shift maps exactly
        fp = np.array(cam.GetFocalPoint())
        ren.SetWorldPoint(*fp, 1.0)
        ren.WorldToDisplay()
        depth = ren.GetDisplayPoint()[2]
        world = []
        for sx, sy in ((cx, cy), (tx, ty)):
            ren.SetDisplayPoint(sx, sy, depth)
            ren.DisplayToWorld()
            wp = ren.GetWorldPoint()
            world.append(np.array(wp[:3]) / (wp[3] or 1.0))
        shift = world[0] - world[1]
        cam.SetFocalPoint(*(fp + shift))
        cam.SetPosition(*(np.array(cam.GetPosition()) + shift))
        if abs(zoom - 1.0) < 0.01 and abs(cx - tx) < 1 and abs(cy - ty) < 1:
            break
    for _ in range(10):  # never let a label or corner fall outside the view
        px, py = _project(ren, points)
        if px.min() >= 0 and px.max() <= w and py.min() >= bottom and py.max() <= h:
            break
        cam.Zoom(0.95)
    pl.reset_camera_clipping_range()


def read_out(scene: Scene, world: tuple[float, float, float], tolerance: float | None = None) -> str:
    """The text for the point under the mouse. ``world`` is in drawing
    coordinates (heights × zscale)."""
    e, n, zd = world
    z = zd / (scene.zscale or 1.0)
    tol = tolerance if tolerance is not None else 0.012 * scene.side
    lu = scene.length_unit
    where = f"E {e:,.1f}, N {n:,.1f} {lu}"
    if scene.kind == "depths" and z < scene.plane_height - 1e-6:
        best = None
        for label, (x, y, d) in scene.depths.items():
            x, y, d = (np.asarray(a, float) for a in (x, y, d))
            if not x.size:
                continue
            dist = np.hypot(x - e, y - n)
            k = int(np.nanargmin(dist))
            if dist[k] <= tol and (best is None or dist[k] < best[0]):
                best = (float(dist[k]), label, float(x[k]), float(y[k]), float(d[k]))
        if best is not None:
            _, label, x, y, d = best
            return f"{label}: depth {d:,.1f} {lu} below the datum, at E {x:,.1f}, N {y:,.1f}"
    if scene.kind in ("relief", "depths") and scene.grid is not None:
        g = scene.grid
        j = int(round((e - g.x0) / g.dx))
        i = int(round((n - g.y0) / g.dy))
        if 0 <= i < g.ny and 0 <= j < g.nx and np.isfinite(g.values[i, j]):
            return f"{where}: {g.values[i, j]:,.4g} {scene.unit}"
        return where
    if scene.kind == "volume" and scene.volume is not None:
        vol = scene.volume
        depth = -z
        # the point picked lies on a cell's face: step a little into the cell, away from the viewer
        k = vol.layer_at(depth + 1e-6 * vol.depth_edges[-1])
        v = vol.section([e], [n])[k, 0]
        text = f"{where}, depth {max(depth, 0.0):,.0f} {lu}"
        return f"{text}: {v:.4g} {scene.unit}" if np.isfinite(v) else text
    if scene.kind == "readings" and scene.survey_xyzv is not None:
        x, y, zz, v = scene.survey_xyzv
        dist = np.hypot(x - e, y - n)
        if np.isfinite(dist).any():
            k = int(np.nanargmin(dist))
            if dist[k] <= tol:
                return (f"Reading at E {x[k]:,.1f}, N {y[k]:,.1f} {lu}, elevation {zz[k]:,.1f} {lu}: "
                        f"{v[k]:,.4g} {scene.unit}")
    return where


def pick(renderer, scene: Scene, x: int, y: int):
    """The drawing coordinates of the point under display pixel (x, y), by casting
    a ray against the drawn geometry (depth spheres first, then the surface, plane
    or lines), or None."""
    from vtkmodules.vtkRenderingCore import vtkCellPicker

    for actors in (scene.pick_first, scene.pick_main):
        if not actors:
            continue
        picker = vtkCellPicker()
        picker.SetTolerance(0.002)
        picker.PickFromListOn()
        for a in actors:
            picker.AddPickList(a)
        if picker.Pick(x, y, 0, renderer) and picker.GetCellId() >= 0:
            return picker.GetPickPosition()
    return None
