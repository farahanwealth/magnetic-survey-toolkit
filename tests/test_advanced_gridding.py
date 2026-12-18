"""Kriging and equivalent-source gridding: oracles (PyKrige, Harmonica),
analytical fields, and the statistical calibration of the kriging variance."""

import numpy as np
import pytest
from scipy.spatial.distance import cdist

from magsurvey.core.dataset import FieldKind
from magsurvey.core.errors import ParameterError, PreconditionError
from magsurvey.core.operations import run_operation
from magsurvey.gridding import eqsources as eq
from magsurvey.gridding.core import GridSpec, grid_data
from magsurvey.gridding.kriging import (
    GAUSSIAN_MIN_NUGGET, MODELS, Variogram, choose_variogram, experimental_variogram, fit_variogram,
    ordinary_kriging,
)
from magsurvey.modelling.bodies import InducingField, Magnetization, Sphere
from magsurvey.modelling.synthetic import forward_tmi
from test_corrections import make_levelling_case

F = InducingField(50000, 60, 5)
SOURCES = [Sphere(east=1500, north=2200, depth=400, radius=150, magnetization=Magnetization(0.05)),
           Sphere(east=2900, north=1200, depth=600, radius=250, magnetization=Magnetization(0.03))]


def scattered(n, seed=1):
    rng = np.random.default_rng(seed)
    x, y = rng.uniform(0, 1000, n), rng.uniform(0, 1000, n)
    v = 50 * np.sin(x / 150) + 30 * np.cos(y / 90) + rng.normal(0, 2, n)
    return x, y, v


# ---------------------------------------------------------------------------
# Kriging
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("model", MODELS)
def test_variogram_models_follow_pykrige_conventions(model):
    vm = pytest.importorskip("pykrige.variogram_models")
    vg = Variogram(model, nugget=3.0, sill=120.0, range=400.0)
    h = np.linspace(1.0, 1500.0, 50)
    ref = getattr(vm, f"{model}_variogram_model")([vg.partial_sill, vg.range, vg.nugget], h)
    np.testing.assert_allclose(vg(h), ref, rtol=1e-12)
    assert vg(np.array([5000.0]))[0] == pytest.approx(vg.sill, rel=1e-6)


@pytest.mark.parametrize("model", MODELS)
def test_kriging_matches_pykrige(model):
    """The same variogram and neighbourhood give the same estimates and variances
    as PyKrige, globally and with the 20 nearest points."""
    ok_mod = pytest.importorskip("pykrige.ok")
    x, y, v = scattered(200)
    rng = np.random.default_rng(5)
    qx, qy = rng.uniform(0, 1000, 120), rng.uniform(0, 1000, 120)
    vg = Variogram(model, nugget=4.0, sill=1500.0, range=400.0)
    ok = ok_mod.OrdinaryKriging(x, y, v, variogram_model=model, variogram_parameters={
        "psill": vg.partial_sill, "range": vg.range, "nugget": vg.nugget})
    for kw, nn in (({}, 200), ({"n_closest_points": 20, "backend": "loop"}, 20)):
        zp, sp = ok.execute("points", qx, qy, **kw)
        zm, sm = ordinary_kriging(qx, qy, x, y, v, vg, neighbours=nn, per_quadrant=None)
        np.testing.assert_allclose(zm, zp, atol=1e-5 * np.ptp(v))
        np.testing.assert_allclose(sm, sp, atol=1e-6 * vg.sill)


def test_kriging_honours_the_data_and_a_constant_field():
    x, y, v = scattered(150)
    vg = Variogram("spherical", nugget=2.0, sill=800.0, range=300.0)
    est, var = ordinary_kriging(x[:20], y[:20], x, y, v, vg)
    np.testing.assert_allclose(est, v[:20], atol=1e-6)
    np.testing.assert_allclose(var, 0.0, atol=1e-6)
    rng = np.random.default_rng(2)
    qx, qy = rng.uniform(0, 1000, 100), rng.uniform(0, 1000, 100)
    est, var = ordinary_kriging(qx, qy, x, y, np.full_like(v, 42.0), vg)
    np.testing.assert_allclose(est, 42.0, atol=1e-6)  # the weights sum to one
    assert (var >= vg.nugget * (1 - 1e-6)).all()  # off the data, at least the nugget


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_kriging_variance_is_calibrated_on_a_random_field(seed):
    """A Gaussian random field with an exponential variogram (sill 100, range
    600 m) plus noise of variance 1. Predicting 500 held-out points from 1100:
    the standardised errors have mean ~0 and standard deviation ~1 with the true
    variogram AND with the one fitted by 'auto', which picks the exponential model."""
    rng = np.random.default_rng(seed)
    n = 1600
    p = rng.uniform(0, 2000, (n, 2))
    true = Variogram("exponential", nugget=0.0, sill=100.0, range=600.0)
    C = true.sill - true(cdist(p, p))
    np.fill_diagonal(C, true.sill)
    z = 500 + np.linalg.cholesky(C + 1e-9 * np.eye(n)) @ rng.standard_normal(n) + rng.normal(0, 1.0, n)
    d, t = np.arange(1100), np.arange(1100, n)
    fitted, info, _, models = choose_variogram(p[d, 0], p[d, 1], z[d], "auto")
    assert fitted.model == "exponential" and set(models.model) == set(MODELS)
    for vg in (Variogram("exponential", 1.0, 101.0, 600.0), fitted):
        e, var = ordinary_kriging(p[t, 0], p[t, 1], p[d, 0], p[d, 1], z[d], vg)
        zz = (e - z[t]) / np.sqrt(var)
        assert abs(zz.mean()) < 0.1
        assert 0.9 < zz.std() < 1.1
        assert 0.02 < np.mean(np.abs(zz) > 2) < 0.08


def test_quadrant_search_draws_on_neighbouring_lines():
    """Lines 100 m apart, readings every 2 m, and a field equal to y. At a node 40 m
    from one line, the 32 nearest readings all lie on that line, so plain kriging
    returns about 0; with the quadrant search the next line contributes too."""
    xs = np.arange(0, 1000, 2.0)
    x = np.tile(xs, 5)
    y = np.repeat(np.arange(5) * 100.0, xs.size)
    vg = Variogram("spherical", 0.0, 2000.0, 400.0)
    plain, _ = ordinary_kriging([500.0], [240.0], x, y, y, vg, neighbours=32, per_quadrant=None)
    quad, _ = ordinary_kriging([500.0], [240.0], x, y, y, vg, neighbours=32, per_quadrant=8)
    assert plain[0] == pytest.approx(200.0, abs=1e-6)
    assert 225.0 < quad[0] < 255.0


def test_gaussian_model_keeps_a_minimum_nugget():
    x, y, _ = scattered(400)
    v = 50 * np.sin(x / 150) + 30 * np.cos(y / 90)  # smooth, no noise: the hard case
    exp = experimental_variogram(x, y, v)
    vg, _ = fit_variogram(exp, "gaussian")
    assert vg.nugget >= GAUSSIAN_MIN_NUGGET * exp.gamma.max() * (1 - 1e-9)
    rng = np.random.default_rng(4)
    e, var = ordinary_kriging(rng.uniform(100, 900, 200), rng.uniform(100, 900, 200), x, y, v, vg)
    assert np.isfinite(e).all() and (var >= 0).all() and np.abs(e).max() < 2 * np.abs(v).max()


def test_fixed_variogram_parameters_are_kept():
    x, y, v = scattered(300)
    exp = experimental_variogram(x, y, v)
    vg, info = fit_variogram(exp, "spherical", nugget=5.0, range_=250.0)
    assert vg.nugget == 5.0 and vg.range == 250.0 and info["fitted"] == ["sill"]


def test_kriging_operation(tmp_path):
    ds, _ = make_levelling_case(tie_errors=False)
    res = run_operation("gridding.kriging", {"survey": ds}, {"cell_size": 50.0, "variogram_model": "spherical"})
    est, sd = res.outputs
    assert est.meta.field_kind == ds.meta.field_kind
    assert sd.meta.field_kind == FieldKind.DERIVED and "kriging standard deviation" in sd.meta.quantity
    ref = run_operation("gridding.grid", {"survey": ds}, {"cell_size": 50.0})
    np.testing.assert_array_equal(np.isfinite(est.values), np.isfinite(ref.output.values))  # same blanking
    # the uncertainty is lowest on the lines and rises between them
    on_line = np.isclose((est.y0 + est.dy * np.arange(est.ny)) % 200, 0)
    assert np.nanmedian(sd.values[on_line]) < 0.5 * np.nanmedian(sd.values[~on_line])
    assert res.report["variogram_model"] == "spherical"
    assert {"lag", "gamma", "pairs", "model_gamma"} <= set(res.tables["variogram"].columns)
    assert len(res.tables["variogram_models"]) == 1
    assert res.step.parameters["variogram_model"] == "spherical"
    fixed = run_operation("gridding.kriging", {"survey": ds}, {"cell_size": 50.0, "variogram_model": "exponential",
                                                               "nugget": 0.5, "variogram_range": 700.0})
    assert fixed.report["variogram_nugget"] == 0.5 and fixed.report["variogram_range"] == 700.0


# ---------------------------------------------------------------------------
# Equivalent sources
# ---------------------------------------------------------------------------


def drape_survey(n=1500, seed=3, noise=0.3):
    rng = np.random.default_rng(seed)
    x, y = rng.uniform(0, 4000, n), rng.uniform(0, 4000, n)
    z = 80 + 40 * np.sin(x / 700) * np.cos(y / 900)  # 40–120 m
    return x, y, z, forward_tmi(SOURCES, x, y, z, F) + rng.normal(0, noise, n)


def test_equivalent_sources_match_harmonica():
    hm = pytest.importorskip("harmonica")
    x, y, z, v = drape_survey(800)
    sx, sy, sz = eq.block_positions(x, y, z, 150.0)
    src = (sx, sy, sz - eq.default_depth(sx, sy))
    coefs, info, _ = eq.fit(x, y, z, v, src, 0.05)
    ref = hm.EquivalentSources(damping=0.05, points=src).fit((x, y, z), v)
    gx, gy = np.meshgrid(np.linspace(200, 3800, 40), np.linspace(200, 3800, 40))
    mine = eq.predict(gx, gy, np.full(gx.size, 150.0), src, coefs)
    theirs = ref.predict((gx.ravel(), gy.ravel(), np.full(gx.size, 150.0)))
    np.testing.assert_allclose(mine, theirs, atol=1e-6)
    np.testing.assert_allclose(coefs, ref.coefs_, rtol=1e-6, atol=1e-9 * np.abs(coefs).max())


def test_equivalent_sources_put_drape_readings_on_one_level():
    """Readings at 40–120 m; the true field on a grid at 100 m. Equivalent sources
    use the heights; minimum curvature cannot, and is several times worse."""
    x, y, z, v = drape_survey()
    spec = GridSpec.from_extent(200, 3800, 200, 3800, 50.0)
    X, Y = spec.mesh()
    truth = forward_tmi(SOURCES, X, Y, np.full_like(X, 100.0), F)
    sx, sy, sz = eq.block_positions(x, y, z, 100.0)
    src = (sx, sy, sz - eq.default_depth(sx, sy))
    coefs, info, table = eq.fit(x, y, z, v, src, None, cv_block=400.0)
    pred = eq.predict(X, Y, np.full(X.size, 100.0), src, coefs).reshape(X.shape)
    err = pred - truth
    assert np.sqrt(np.mean(err**2)) < 0.25
    assert np.abs(err).max() < 0.03 * np.abs(truth).max()
    mc, _ = grid_data(x, y, v, spec, method="minimum_curvature", blank_distance=1e9)
    assert np.sqrt(np.mean((mc - truth) ** 2)) > 4 * np.sqrt(np.mean(err**2))
    # cross-validation chose a damping that fits the data to about the noise (0.3 nT)
    assert info["damping_chosen_by"] == "cross-validation" and len(table) == len(eq.DAMPINGS)
    assert 0.15 < info["data_rms_misfit"] < 0.45


def test_equivalent_sources_continue_upward():
    """Flat readings at 50 m predict the field at 300 m (upward continuation)."""
    rng = np.random.default_rng(8)
    x, y = rng.uniform(0, 4000, 1500), rng.uniform(0, 4000, 1500)
    z = np.full_like(x, 50.0)
    v = forward_tmi(SOURCES, x, y, z, F)
    sx, sy, sz = eq.block_positions(x, y, z, 100.0)
    src = (sx, sy, sz - eq.default_depth(sx, sy))
    coefs, _, _ = eq.fit(x, y, z, v, src, 1e-3)
    gx, gy = np.meshgrid(np.linspace(500, 3500, 31), np.linspace(500, 3500, 31))
    truth = forward_tmi(SOURCES, gx, gy, np.full_like(gx, 300.0), F)
    pred = eq.predict(gx, gy, np.full(gx.size, 300.0), src, coefs).reshape(gx.shape)
    assert np.abs(pred - truth).max() < 0.03 * np.abs(truth).max()


def eqs_dataset(kind=FieldKind.ANOMALY, with_z=True):
    ds, _ = make_levelling_case(tie_errors=False)
    df = ds.data.copy()
    df["z"] = 60.0 + 0.01 * df["x"]  # a gentle slope in flying height
    roles = ds.roles if with_z else ds.roles.with_(elevation=None)
    return ds.derive(data=df, roles=roles, name="eqs test", provenance=ds.meta.provenance, field_kind=kind)


def test_equivalent_sources_operation():
    ds = eqs_dataset()
    res = run_operation("gridding.equivalent_sources", {"survey": ds}, {"cell_size": 50.0, "height": 120.0})
    g = res.output
    assert g.meta.field_kind == FieldKind.ANOMALY and "at height 120 m (equivalent sources)" in g.meta.quantity
    ref = run_operation("gridding.grid", {"survey": ds}, {"cell_size": 50.0})
    np.testing.assert_array_equal(np.isfinite(g.values), np.isfinite(ref.output.values))
    assert res.report["grid_height"] == 120.0 and res.report["damping_chosen_by"] == "cross-validation"
    assert "damping_cross_validation" in res.tables
    # 60 m above the highest reading, so the grid is smoother than the data
    assert np.nanmax(np.abs(g.values)) < np.nanmax(np.abs(ds.field_values()))


def test_equivalent_sources_refusals_and_warnings(monkeypatch):
    with pytest.raises(PreconditionError, match="absolute total field"):
        run_operation("gridding.equivalent_sources", {"survey": eqs_dataset(FieldKind.TOTAL_FIELD)},
                      {"cell_size": 50.0})
    res = run_operation("gridding.equivalent_sources", {"survey": eqs_dataset(with_z=False)},
                        {"cell_size": 100.0, "damping": 0.1})
    assert any("No elevation column" in w for w in res.warnings)
    assert res.report["damping_chosen_by"] == "user"
    with pytest.raises(ParameterError, match="at or below"):
        run_operation("gridding.equivalent_sources", {"survey": eqs_dataset()},
                      {"cell_size": 100.0, "height": -500.0, "damping": 0.1})
    res = run_operation("gridding.equivalent_sources", {"survey": eqs_dataset()},
                        {"cell_size": 100.0, "height": 40.0, "damping": 0.1})
    assert any("downward continuation" in w for w in res.warnings)
    monkeypatch.setattr(eq, "MAX_SOURCES", 100)
    res = run_operation("gridding.equivalent_sources", {"survey": eqs_dataset()}, {"cell_size": 50.0,
                                                                                   "damping": 0.1})
    assert res.report["sources"] <= 100 and any("Source spacing increased" in w for w in res.warnings)
    assert "damping_cross_validation" not in res.tables  # the damping was given
