"""The GPU 3D scenes (PyVista/VTK): meshes, colours, axes in true units, the
camera framing, picking and the value read-out.

Drawing tests run only where the interface's OpenGL check (a test drawing in a
separate process) succeeds, and each draws in a fresh process of its own: on a
Linux test server VTK could draw from a process with only VTK loaded but quit the
whole test run when drawing next to Qt. A crash now fails one test, with its
output, instead of ending the run."""

import subprocess
import sys

import numpy as np
import pytest

pv = pytest.importorskip("pyvista")

from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, GridDataset, SurveyDataset  # noqa: E402
from magsurvey.viz import vtk3d  # noqa: E402
from magsurvey.viz.maps import HistEqNorm, MapStyle  # noqa: E402


def _can_render() -> bool:
    """The interface's own check: a test drawing in a separate process."""
    return vtk3d.opengl_available()[0]


RENDER = _can_render()
needs_gl = pytest.mark.skipif(not RENDER, reason="no OpenGL 3.2 on this machine")


def run_isolated(name: str, *args: str) -> None:
    """Run the drawing check ``name`` of this file in a fresh Python process."""
    r = subprocess.run([sys.executable, __file__, name, *args], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, f"{name} failed (exit code {r.returncode}):\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}"


def grid(nx=61, ny=41, gap=False) -> GridDataset:
    y, x = np.mgrid[0:ny, 0:nx].astype(float)
    v = 40 * np.exp(-((x - 30) ** 2 + (y - 20) ** 2) / 60.0) - 5
    if gap:
        v[5:9, 10:20] = np.nan
    return GridDataset(v, 1000.0, 2000.0, 10.0, 10.0,
                       DatasetMeta(name="g", field_kind=FieldKind.ANOMALY, field_unit="nT", xy_unit="metre"))


def survey() -> SurveyDataset:
    import pandas as pd

    rows = []
    for k, yy in enumerate((0.0, 100.0, 200.0)):
        for xx in np.arange(0, 500, 10.0):
            rows.append((1000 + k, xx, yy, 80 + 0.02 * xx, np.sin(xx / 60.0) * 10))
    df = pd.DataFrame(rows, columns=["line", "x", "y", "z", "tmi"])
    return SurveyDataset(data=df, roles=ColumnRoles(x="x", y="y", field="tmi", elevation="z", line="line"),
                         meta=DatasetMeta(name="s", field_kind=FieldKind.ANOMALY, field_unit="nT", xy_unit="metre"))


def test_histogram_equalised_colours_are_labelled_with_values():
    g = grid()
    s, clim, ann = vtk3d.colour_scalars(g.values.ravel(), g.values, MapStyle(stretch="histeq"))
    assert clim == (0.0, 1.0) and 0.0 <= s.min() and s.max() <= 1.0
    norm = HistEqNorm(g.values[np.isfinite(g.values)])
    assert len(ann) == 7 and float(ann[0.0]) == pytest.approx(norm.inverse(0.0), rel=1e-3)
    s, clim, ann = vtk3d.colour_scalars(g.values.ravel(), g.values, MapStyle(stretch="linear"))
    assert ann is None and clim[0] < clim[1]


def test_relief_mesh_heights_and_gaps():
    g = grid(gap=True)
    mesh = vtk3d.relief_mesh(g, zscale=2.0)
    np.testing.assert_allclose(mesh.points[:, 2], 2.0 * mesh["value"], rtol=1e-12)
    full = vtk3d.relief_mesh(grid(), zscale=2.0)
    assert mesh.n_cells < full.n_cells  # the cells touching the gap are gone
    assert np.isfinite(mesh["value"]).all()


def test_survey_lines_are_one_polyline_per_line():
    mesh, lines = vtk3d.survey_lines(survey(), zscale=3.0)
    assert lines and mesh.n_lines == 3
    np.testing.assert_allclose(mesh.points[:, 2], 3.0 * (80 + 0.02 * mesh.points[:, 0]), rtol=1e-12)


def test_read_out_of_grid_depths_and_readings():
    g = grid()
    scene = vtk3d.Scene("relief", zscale=2.0, grid=g, unit="nT", side=600.0)
    text = vtk3d.read_out(scene, (1300.0, 2200.0, 0.0))
    assert text.endswith(f"{g.values[20, 30]:,.4g} nT")
    depths = {"Euler SI=3": (np.array([1300.0]), np.array([2200.0]), np.array([45.0]))}
    scene = vtk3d.Scene("depths", zscale=3.0, grid=g, unit="nT", depths=depths, plane_height=2.0, side=600.0)
    assert "Euler SI=3: depth 45.0 m" in vtk3d.read_out(scene, (1301.0, 2199.0, -45.0 * 3.0))
    assert vtk3d.read_out(scene, (1300.0, 2200.0, 2.0 * 3.0)).endswith("nT")  # on the plane: the grid value
    s = survey()
    x, y = s.xy()
    scene = vtk3d.Scene("readings", zscale=1.0, unit="nT", survey_xyzv=(x, y, s.column("elevation"), s.field_values()),
                        side=500.0)
    assert vtk3d.read_out(scene, (100.0, 100.0, 82.0)).startswith("Reading at E 100.0, N 100.0")


def test_ticks_are_round_numbers_inside_the_range():
    t = vtk3d._ticks(601003.0, 601587.0)
    assert len(t) >= 3 and all(v == round(v, -1) for v in t)
    assert t.min() >= 601003.0 and t.max() <= 601587.0


def _plotter():
    return pv.Plotter(off_screen=True, window_size=(800, 500))


@needs_gl
def test_relief_scene_true_units_framing_and_picking():
    run_isolated("check_relief")


def check_relief():
    g = grid()
    pl = _plotter()
    scene = vtk3d.draw_relief(pl, g, MapStyle(), exaggeration=2.0)
    vtk3d.set_camera(pl, "oblique", scene.fit_points)
    pl.render()
    vmax = float(np.nanmax(g.values))
    assert pl.bounds[5] == pytest.approx(vmax * scene.zscale, rel=1e-6)  # drawn heights are scaled ...
    side = max(g.nx * g.dx, g.ny * g.dy)
    assert scene.zscale == pytest.approx(0.35 * 2.0 * side / np.ptp(g.values), rel=1e-6)
    # ... the scene fills the view and stays inside it
    ren = pl.renderer
    w, h = ren.GetSize()
    xs, ys = [], []
    for p in scene.fit_points:
        ren.SetWorldPoint(*p, 1.0)
        ren.WorldToDisplay()
        dx, dy, _ = ren.GetDisplayPoint()
        xs.append(dx)
        ys.append(dy)
    assert min(xs) >= -2 and max(xs) <= w + 2 and min(ys) >= -2 and max(ys) <= h + 2
    assert (max(ys) - min(ys)) > 0.7 * h or (max(xs) - min(xs)) > 0.6 * 0.84 * w
    # picking the peak's position on screen reads out the value there
    peak = (g.x0 + 30 * g.dx, g.y0 + 20 * g.dy, g.values[20, 30] * scene.zscale)
    ren.SetWorldPoint(*peak, 1.0)
    ren.WorldToDisplay()
    dx, dy, _ = ren.GetDisplayPoint()
    world = vtk3d.pick(ren, scene, int(round(dx)), int(round(dy)))
    assert world is not None
    text = vtk3d.read_out(scene, world)
    assert "nT" in text and abs(float(text.split(": ")[1].split()[0].replace(",", "")) - g.values[20, 30]) < 3.0
    pl.close()


@needs_gl
def test_depth_scene_picks_the_sphere_under_the_plane():
    run_isolated("check_depths")


def check_depths():
    g = grid()
    depths = {"Euler SI=3": (np.array([1300.0, 1150.0]), np.array([2200.0, 2100.0]), np.array([60.0, 30.0]))}
    pl = _plotter()
    scene = vtk3d.draw_depths(pl, g, 2.0, depths, MapStyle(), exaggeration=3.0)
    vtk3d.set_camera(pl, "oblique", scene.fit_points)
    pl.render()
    assert pl.bounds[4] == pytest.approx(-60.0 * 3.0 - 0.0055 * 600.0, abs=1.0)  # the deepest sphere's bottom
    ren = pl.renderer
    ren.SetWorldPoint(1300.0, 2200.0, -60.0 * 3.0, 1.0)
    ren.WorldToDisplay()
    dx, dy, _ = ren.GetDisplayPoint()
    world = vtk3d.pick(ren, scene, int(round(dx)), int(round(dy)))
    assert world is not None and "depth 60.0 m" in vtk3d.read_out(scene, world)
    img = pl.screenshot(return_img=True)
    assert img.std() > 5  # something was drawn (depth peeling is avoided: it blanks some drivers)
    pl.close()


@needs_gl
@pytest.mark.parametrize("preset", ["top", "south", "west"])
def test_camera_presets(preset):
    run_isolated("check_camera", preset)


def check_camera(preset):
    pl = _plotter()
    scene = vtk3d.draw_readings(pl, survey(), MapStyle(), exaggeration=5.0)
    vtk3d.set_camera(pl, preset, scene.fit_points)
    direction = np.array(pl.camera.GetDirectionOfProjection())
    if preset == "top":
        assert direction[2] < -0.99 and pl.camera.GetViewUp()[1] > 0.99  # looking down, north up
    elif preset == "south":
        assert direction[1] > 0.9  # looking north
    else:
        assert direction[0] > 0.9  # looking east
    pl.close()


if __name__ == "__main__":  # a drawing check, run by run_isolated in a fresh process
    {"check_relief": check_relief, "check_depths": check_depths, "check_camera": check_camera}[sys.argv[1]](
        *sys.argv[2:])
