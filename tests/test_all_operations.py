"""Every operation, run as the interface and the command line run it (through the
project: parameter checks, units, metadata and history), on the synthetic example.

The numerical methods have their own accuracy tests; this file makes sure that no
operation in the menus fails when used, and that each output says what it is."""

import warnings

import numpy as np
import pytest

from magsurvey.core.dataset import FieldKind, GridDataset, SurveyDataset
from magsurvey.core.operations import list_operations, load_all_operations


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    from magsurvey.modelling.examples import make_example_project

    p = make_example_project(tmp_path_factory.mktemp("allops") / "ex")
    ids = {e["name"]: i for i, e in p.dataset_entries().items()}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        qc = p.run("qc.run_checks", {"survey": ids["ground raw"]}, {"max_speed": 3.0}).output
        dc = p.run("corrections.diurnal", {"survey": qc.id, "base": ids["base station"]}, {}).output
        an = p.run("corrections.igrf_removal", {"survey": dc.id}, {"height_reference": "mean_sea_level"}).output
        g = p.run("gridding.grid", {"survey": an.id}, {"cell_size": 2.5, "blank_distance": 15.0}).output
    return p, ids, an, g


def run(p, op, inputs, params=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return p.run(op, inputs, params or {})


GRID_OPS = [  # operation, parameters, expected field kind of the first output, unit ("same" = the input's)
    ("transforms.derivative_x", {}, FieldKind.DERIVED, "nT/m"),
    ("transforms.derivative_y", {}, FieldKind.DERIVED, "nT/m"),
    ("transforms.total_horizontal_derivative", {}, FieldKind.DERIVED, "nT/m"),
    ("transforms.reduce_to_equator", {"inclination": 63.7, "declination": 5.0, "mag_inclination": 63.7,
                                      "mag_declination": 5.0}, FieldKind.ANOMALY, "same"),
    ("transforms.downward_continuation", {"depth": 1.0, "cutoff_wavelength": 20.0}, FieldKind.ANOMALY, "same"),
    ("filters.lowpass", {"cutoff_wavelength": 30.0}, FieldKind.ANOMALY, "same"),
    ("filters.highpass", {"cutoff_wavelength": 30.0}, FieldKind.RESIDUAL, "same"),
    ("filters.bandpass", {"short_wavelength": 10.0, "long_wavelength": 100.0}, FieldKind.RESIDUAL, "same"),
    ("filters.directional", {"strike": 30.0}, FieldKind.ANOMALY, "same"),
    ("separation.wavelength", {"cutoff_wavelength": 100.0}, FieldKind.RESIDUAL, "same"),
    ("separation.upward_continuation", {"height": 50.0}, FieldKind.RESIDUAL, "same"),
    ("enhancement.tilt_thd", {}, FieldKind.DERIVED, "rad/m"),
    ("enhancement.theta_map", {}, FieldKind.DERIVED, "dimensionless"),
    ("interpretation.edges", {}, None, None),
]


@pytest.mark.parametrize("op,params,kind,unit", GRID_OPS, ids=[o[0] for o in GRID_OPS])
def test_grid_operation_runs_and_labels_its_output(chain, op, params, kind, unit):
    p, _, _, g = chain
    r = run(p, op, {"grid": g.id}, params)
    assert r.outputs, f"{op} produced nothing"
    out = r.outputs[0]
    if kind is not None:
        assert isinstance(out, GridDataset) and out.values.shape == g.values.shape
        assert out.meta.field_kind == kind
        assert out.meta.field_unit == (g.meta.field_unit if unit == "same" else unit)
        assert np.isfinite(out.values).sum() > 0.9 * np.isfinite(g.values).sum()
        assert out.meta.provenance is not None and out.meta.provenance.operation == op
    else:
        assert all(o.meta.provenance.operation == op for o in r.outputs)


def test_separations_add_back_to_the_input(chain):
    p, _, _, g = chain
    for op, prm in (("separation.wavelength", {"cutoff_wavelength": 100.0}),
                    ("separation.upward_continuation", {"height": 50.0}),
                    ("separation.polynomial", {"degree": 1})):
        resid, reg = run(p, op, {"grid": g.id}, prm).outputs
        assert reg.meta.field_kind == FieldKind.REGIONAL
        ok = np.isfinite(g.values)
        assert np.allclose((resid.values + reg.values)[ok], g.values[ok], atol=1e-9)


def test_analysis_operations(chain):
    p, _, an, g = chain
    d = run(p, "analysis.grid_difference", {"a": g.id, "b": g.id}).outputs[0]
    assert np.nanmax(np.abs(d.values)) == 0.0
    spec = run(p, "analysis.power_spectrum", {"grid": g.id}).report
    assert len(spec["wavelength"]) == len(spec["power"]) > 10
    x0, y0 = g.x0 + 20.0, g.y0 + 20.0
    prof = run(p, "analysis.profile", {"grid": g.id}, {"x1": x0, "y1": y0, "x2": x0 + 300.0, "y2": y0 + 200.0})
    assert prof.outputs and isinstance(prof.outputs[0], SurveyDataset) and len(prof.outputs[0].data) > 50
    r = run(p, "analysis.sample_grid", {"survey": an.id, "grid": g.id}, {"column_name": "gv"})
    s = r.outputs[0]
    v = s.data["gv"].to_numpy()
    assert r.report["difference_rms"] == pytest.approx(np.sqrt(np.nanmean((v - an.field_values()) ** 2)))
    assert np.isfinite(v).mean() > 0.8  # stations inside the grid get its value


def test_window_copies_the_nodes_inside_a_rectangle(chain):
    from magsurvey.core.errors import ParameterError, PreconditionError

    p, _, _, g = chain
    x, y = g.x, g.y
    # edges on nodes (kept), and between nodes (the nodes inside are kept)
    r = run(p, "gridding.window", {"grid": g.id}, {"x_min": float(x[10]), "x_max": float(x[30]) + 0.4 * g.dx,
                                                   "y_min": float(y[5]) - 0.4 * g.dy, "y_max": float(y[25])})
    w = r.outputs[0]
    np.testing.assert_array_equal(w.values, g.values[5:26, 10:31])
    np.testing.assert_allclose([w.extent], [(x[10], x[30], y[5], y[25])])
    assert (w.meta.field_kind, w.meta.field_unit, w.meta.crs) == (g.meta.field_kind, g.meta.field_unit, g.meta.crs)
    assert w.meta.corrections == g.meta.corrections
    half = run(p, "gridding.window", {"grid": g.id}, {"x_max": float(x[20])}).outputs[0]  # empty edges stay
    np.testing.assert_array_equal(half.values, g.values[:, :21])
    beyond = run(p, "gridding.window", {"grid": g.id}, {"x_min": float(x[-11]), "x_max": float(x[-1]) + 500.0})
    assert beyond.outputs[0].nx == 11 and any("beyond the grid" in m for m in beyond.warnings)
    with pytest.raises(ParameterError, match="west edge"):
        run(p, "gridding.window", {"grid": g.id}, {"x_min": float(x[20]), "x_max": float(x[10])})
    with pytest.raises(PreconditionError, match="fewer than 2 x 2"):
        run(p, "gridding.window", {"grid": g.id}, {"x_min": float(x[-1]) + 100.0, "x_max": float(x[-1]) + 200.0})


def test_survey_operations(chain):
    p, ids, _, _ = chain
    lines = run(p, "qc.identify_lines", {"survey": ids["ground raw"]}).outputs[0]
    assert lines.roles.line and lines.data[lines.roles.line].nunique() > 5
    proj = run(p, "io.project_coordinates", {"survey": ids["ground raw"]})
    assert proj.outputs or proj.report  # already projected: reported, not changed
    lag = run(p, "corrections.lag", {"survey": ids["airborne lines"]}, {"lag": 2, "lag_unit": "records"}).outputs[0]
    assert len(lag.data) == len(p.get(ids["airborne lines"]).data)
    syn = run(p, "modelling.synthetic_survey", {}, {"tie_spacing": 500.0}).outputs[0]
    assert syn.meta.is_synthetic and len(syn.data) > 1000


def test_grid_export_and_import_round_trip(chain, tmp_path):
    pytest.importorskip("rasterio")
    from magsurvey.io.grids import write_raster

    p, _, _, g = chain
    write_raster(g, tmp_path / "g.tif")
    back = run(p, "io.import_grid", {}, {"path": str(tmp_path / "g.tif"), "field_kind": "anomaly"}).outputs[0]
    assert back.values.shape == g.values.shape
    assert np.allclose(back.values, g.values, equal_nan=True, atol=1e-4)


def test_heights_and_wavelengths_the_grid_cannot_resolve_are_warned_about(chain):
    p, _, _, g = chain  # 602 m x 402 m, 2.5 m cells
    w = run(p, "transforms.upward_continuation", {"grid": g.id}, {"height": 2000.0}).warnings
    assert any("more than half the grid's shorter side" in x for x in w)
    assert not run(p, "transforms.upward_continuation", {"grid": g.id}, {"height": 20.0}).warnings
    w = run(p, "filters.lowpass", {"grid": g.id}, {"cutoff_wavelength": 1000.0}).warnings
    assert any("longer than the grid's shorter side" in x for x in w)
    w = run(p, "filters.highpass", {"grid": g.id}, {"cutoff_wavelength": 3.0}).warnings
    assert any("shorter than two grid cells" in x for x in w)


def test_every_operation_is_exercised_somewhere():
    """A new operation must be added to a test: this lists those run by name in the suite."""
    from pathlib import Path

    load_all_operations()
    text = "".join(f.read_text(encoding="utf-8") for f in Path(__file__).parent.glob("test_*.py"))
    missing = [s.name for s in list_operations() if f'"{s.name}"' not in text]
    assert not missing, f"operations no test runs by name: {missing}"
