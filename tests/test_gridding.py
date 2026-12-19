"""Gridding: exactness on simple surfaces, honesty about extrapolation, accuracy
against a synthetic truth."""

import numpy as np
import pytest

from magsurvey.gridding.core import GridSpec, grid_data, suggest_cell_size
from magsurvey.modelling import Dyke, InducingField, Magnetization, Sphere, SurveyLayout, synthetic_grid, synthetic_survey


def scattered(n=400, seed=0):
    rng = np.random.default_rng(seed)
    return rng.uniform(0, 1000, n), rng.uniform(0, 800, n)


@pytest.mark.parametrize("method", ["linear", "cubic", "minimum_curvature"])
def test_plane_is_reproduced(method):
    """Planes lie in the null space of the thin-plate functional (tension = 0)
    and are reproduced exactly by triangulation methods."""
    x, y = scattered()
    v = 5.0 + 0.02 * x - 0.03 * y
    spec = GridSpec.from_extent(0, 1000, 0, 800, 20.0)
    g, info = grid_data(x, y, v, spec, method=method, blank_distance=1e9, tension=0.0)
    X, Y = spec.mesh()
    ok = np.isfinite(g)
    assert ok.mean() > 0.8
    assert np.max(np.abs(g - (5.0 + 0.02 * X - 0.03 * Y))[ok]) < 1e-6 * 30


def test_tension_flattens_surface_away_from_data():
    """With tension the gradient is penalised, so far from the data the surface
    relaxes towards flat instead of extrapolating the trend (Smith & Wessel 1990)."""
    x, y = np.meshgrid(np.linspace(400, 600, 11), np.linspace(300, 500, 11))
    x, y = x.ravel(), y.ravel()
    v = 0.1 * x
    spec = GridSpec.from_extent(0, 1000, 0, 800, 20.0)
    g0, _ = grid_data(x, y, v, spec, method="minimum_curvature", blank_distance=1e9, tension=0.0)
    g5, _ = grid_data(x, y, v, spec, method="minimum_curvature", blank_distance=1e9, tension=0.5)
    edge_slope = lambda g: abs(g[20, -1] - g[20, -2]) / 20.0  # noqa: E731
    assert edge_slope(g0) == pytest.approx(0.1, rel=1e-3)
    assert edge_slope(g5) < 0.5 * edge_slope(g0)


def test_idw_and_nearest_are_exact_at_nodes():
    spec = GridSpec(0, 0, 11, 11, 10.0, 10.0)
    X, Y = spec.mesh()
    x, y = X.ravel()[::7], Y.ravel()[::7]
    v = np.sin(x / 30) + y / 100
    for m in ("idw", "nearest"):
        g, _ = grid_data(x, y, v, spec, method=m, blank_distance=1e9)
        sampled = g[np.rint(y / 10).astype(int), np.rint(x / 10).astype(int)]
        np.testing.assert_allclose(sampled, v, atol=1e-9)


def test_blanking_far_from_data():
    x = np.r_[np.linspace(0, 100, 50), np.linspace(0, 100, 50)]
    y = np.r_[np.zeros(50), np.full(50, 10.0)]
    spec = GridSpec.from_extent(0, 100, 0, 200, 5.0)
    g, info = grid_data(x, y, x * 0.1, spec, method="minimum_curvature", blank_distance=20.0)
    assert np.isnan(g[-1, :]).all()  # y = 200 is 190 from data
    assert info["blanked_fraction"] > 0.5
    assert np.isfinite(g[0, :]).all()


def test_minimum_curvature_honours_data():
    x, y = scattered(300, 1)
    v = 100 * np.exp(-((x - 500) ** 2 + (y - 400) ** 2) / 4e4)
    spec = GridSpec.from_extent(0, 1000, 0, 800, 10.0)
    g, info = grid_data(x, y, v, spec, method="minimum_curvature", smoothing=1e-3, tension=0.0)
    assert info["data_rms_misfit"] < 0.01 * np.ptp(v)
    assert info["solver"].startswith("direct")


def test_coarse_to_fine_solver_agrees_with_direct():
    from magsurvey.gridding.core import grid_minimum_curvature

    x, y = scattered(800, 2)
    v = np.sin(x / 150) * np.cos(y / 120) * 50
    spec = GridSpec.from_extent(0, 1000, 0, 800, 10.0)
    a, _ = grid_minimum_curvature(spec, x, y, v)
    b, info = grid_minimum_curvature(spec, x, y, v, direct_limit=2000)
    assert info["solver"].startswith("coarse-to-fine")
    assert np.sqrt(np.mean((a - b) ** 2)) < 0.01 * np.std(a)


def test_suggest_cell_size_line_rule():
    lay = SurveyLayout(0, 1000, 0, 1000, line_spacing=100, station_spacing=10)
    ds = synthetic_survey([Sphere()], lay, InducingField())
    x, y = ds.xy()
    cell, why = suggest_cell_size(x, y, ds.line_ids())
    assert cell == pytest.approx(25.0)
    assert "line spacing" in why


def test_accuracy_against_truth():
    """Line data (100 m lines, 10 m stations, 30 m sensor height): interpolation error
    is dominated by across-line undersampling. Thresholds are ~1.5x the values
    measured during development (see docs/VALIDATION.md)."""
    src = [Sphere(east=1000, north=1100, depth=150, radius=50, magnetization=Magnetization(0.05)),
           Dyke(east=600, north=1000, strike=30, length=1500, thickness=30, depth_top=40, depth_extent=400, dip=60,
                magnetization=Magnetization(0.02))]
    fld = InducingField(50000, 55, 5)
    lay = SurveyLayout(0, 2000, 0, 2000, line_spacing=100, station_spacing=10, height=30)
    ds = synthetic_survey(src, lay, fld)
    x, y = ds.xy()
    spec = GridSpec.from_extent(0, 2000, 0, 2000, 25.0)
    truth = synthetic_grid(src, fld, x0=spec.x0, y0=spec.y0, nx=spec.nx, ny=spec.ny, dx=spec.dx, height=30).values
    inner = np.zeros(truth.shape, bool)
    inner[8:-8, 8:-8] = True
    limits = {"minimum_curvature": 1.9, "cubic": 1.8, "linear": 2.5, "idw": 3.2, "nearest": 4.8}
    for m, lim in limits.items():
        g, _ = grid_data(x, y, ds.field_values(), spec, method=m, blank_distance=100)
        ok = inner & np.isfinite(g)
        rms = np.sqrt(np.mean((g - truth)[ok] ** 2))
        assert rms < lim, f"{m}: rms {rms:.2f} nT"
    # kriging (1.22 nT measured) and equivalent sources (1.12 nT) on the same grid
    from magsurvey.core.operations import run_operation

    for op, extra, lim in (("gridding.kriging", {}, 1.9), ("gridding.equivalent_sources", {"source_spacing": 50.0}, 1.7)):
        g = run_operation(op, {"survey": ds}, {"cell_size": 25.0, "blank_distance": 100.0, **extra}).outputs[0].values
        ok = inner & np.isfinite(g)
        rms = np.sqrt(np.mean((g - truth)[ok] ** 2))
        assert rms < lim, f"{op}: rms {rms:.2f} nT"


def test_grid_traverse_lines_only():
    """The tie lines carry a +100 nT level error. Left out, the grid equals the
    grid of the traverse lines alone; left in, they show along the ties."""
    from magsurvey.core.dataset import ColumnRoles, SurveyDataset
    from magsurvey.core.errors import MetadataError
    from magsurvey.core.operations import run_operation

    src = [Sphere(east=1500, north=1200, depth=400, radius=200, magnetization=Magnetization(0.03))]
    lay = SurveyLayout(0, 3000, 0, 2400, line_spacing=200, station_spacing=20, line_direction="EW",
                       tie_spacing=1000, height=60)
    ds = synthetic_survey(src, lay, InducingField(50000, 60, 0))
    fcol = ds.column_name("field")
    df = ds.data.copy()
    tie = (df["line_type"].astype(str).str.lower() == "tie").to_numpy()
    df.loc[tie, fcol] += 100.0
    with_ties = ds.derive(data=df, name="tie error", provenance=ds.meta.provenance)
    lines_only = ds.derive(data=df.loc[~tie].reset_index(drop=True), name="lines only", provenance=ds.meta.provenance)
    p = {"cell_size": 50.0, "blank_distance": 300.0}
    a = run_operation("gridding.grid", {"survey": with_ties}, {**p, "exclude_tie_lines": True})
    b = run_operation("gridding.grid", {"survey": lines_only}, p)
    assert a.report["tie_records_excluded"] == int(tie.sum()) > 0
    np.testing.assert_array_equal(a.output.values, b.output.values)
    c = run_operation("gridding.grid", {"survey": with_ties}, p)
    assert "tie_records_excluded" not in c.report
    assert np.nanmax(np.abs(c.output.values - b.output.values)) > 20
    # Without a line-type column the ties are recognised by direction, and named.
    names_only = SurveyDataset(df, ColumnRoles(x=ds.roles.x, y=ds.roles.y, field=fcol, line=ds.roles.line), ds.meta)
    d = run_operation("gridding.grid", {"survey": names_only}, {**p, "exclude_tie_lines": True})
    np.testing.assert_array_equal(d.output.values, b.output.values)
    first_tie = str(df.loc[tie, ds.roles.line].iloc[0])
    assert any("by direction" in w and first_tie in w for w in d.warnings)
    # A survey of traverse lines only: nothing is left out, and it says so.
    no_ties = names_only.derive(data=df.loc[~tie].reset_index(drop=True), name="x", provenance=ds.meta.provenance)
    e = run_operation("gridding.grid", {"survey": no_ties}, {**p, "exclude_tie_lines": True})
    np.testing.assert_array_equal(e.output.values, b.output.values)
    assert any("no tie lines were found" in w for w in e.warnings)
    plain = SurveyDataset(df, ColumnRoles(x=ds.roles.x, y=ds.roles.y, field=fcol), ds.meta)
    with pytest.raises(MetadataError, match="line-type"):
        run_operation("gridding.grid", {"survey": plain}, {**p, "exclude_tie_lines": True})
