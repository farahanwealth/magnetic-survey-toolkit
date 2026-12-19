"""Polygon bodies in a section: field, geometry and fitting."""

import numpy as np
import pytest

from magsurvey.core.errors import ParameterError
from magsurvey.modelling.bodies import Block, InducingField, Magnetization
from magsurvey.modelling.polygon import is_simple_polygon, points_in_polygon, polygon_field, polygon_tensor
from magsurvey.modelling.prism import Prism, prism_field
from magsurvey.modelling.profile_model import (
    SectionBody, SectionModel, fit_model, rms, starting_body, straight_profile,
)

M = np.array([0.7, -1.1, 0.4])
TRI = np.array([(-60.0, -200.0), (90.0, -160.0), (10.0, -40.0)])
FIELD = InducingField(50000.0, 60.0, 0.0)


def points(n=200, seed=0):
    r = np.random.default_rng(seed)
    return r.uniform(-300, 300, n), r.uniform(-400, 400, n), r.uniform(0.5, 50, n)


def close(a, b, tol):
    scale = max(np.abs(q).max() for q in b)
    return max(np.abs(np.asarray(p) - q).max() for p, q in zip(a, b)) < tol * scale


# ----------------------------------------------------------------------------- the formulas


def test_a_rectangle_is_a_prism():
    x, y, z = points()
    got = polygon_field(x, y, z, [(-40, -120), (60, -120), (60, -30), (-40, -30)], M, -150, 80)
    assert close(got, prism_field(x, y, z, Prism(-40, 60, -150, 80, -120, -30), M), 1e-13)


def test_a_triangle_is_a_sum_of_dipoles():
    xo, yo, zo = np.array([-100.0, 0, 50, 200]), np.array([0.0, 30, -120, 10]), np.array([5.0, 20, 2, 60])
    n, m = 100, 50
    gx, gz = np.meshgrid(-60 + 150 * (np.arange(n) + 0.5) / n, -200 + 160 * (np.arange(n) + 0.5) / n)
    inside = points_in_polygon(gx, gz, TRI)
    px, pz, py = gx[inside], gz[inside], -70 + 170 * (np.arange(m) + 0.5) / m
    e1, e2 = TRI[1] - TRI[0], TRI[2] - TRI[0]
    dv = 0.5 * abs(e1[0] * e2[1] - e1[1] * e2[0]) * 170 / (inside.sum() * m)
    want = np.zeros((3, 4))
    for i in range(4):
        d = np.broadcast_arrays(xo[i] - px[:, None], yo[i] - py[None, :], zo[i] - pz[:, None])
        r = np.sqrt(sum(q * q for q in d))
        md = sum(a * b for a, b in zip(M, d))
        for k in range(3):
            want[k, i] = 100 * dv * ((3 * md * d[k] / r**2 - M[k]) / r**3).sum()
    assert close(polygon_field(xo, yo, zo, TRI, M, -70, 100), want, 2e-3)


def test_a_polygon_agrees_with_harmonicas_prisms():
    """A staircase of Harmonica prisms tends to the sloping sides of a trapezium."""
    hm = pytest.importorskip("harmonica")
    v = [(-100.0, -150.0), (100.0, -150.0), (50.0, -50.0), (-50.0, -50.0)]
    n = 400
    ze = np.linspace(-150, -50, n + 1)
    half = 100 - 50 * ((ze[:-1] + ze[1:]) / 2 + 150) / 100
    prisms = np.column_stack([-half, half, np.full(n, -200.0), np.full(n, 300.0), ze[:-1], ze[1:]])
    x, y, z = np.linspace(-300, 300, 31), np.linspace(-50, 80, 31), np.full(31, 3.0)
    want = hm.prism_magnetic((x, y, z), prisms, tuple(np.full(n, c) for c in M), field="b")
    assert close(polygon_field(x, y, z, v, M, -200, 300), want, 1e-4)


def test_a_long_body_tends_to_the_two_dimensional_one_and_order_does_not_matter():
    x, y, z = points(50)
    flat = polygon_field(x, y, z, TRI, M)
    assert close(polygon_field(x, y, z, TRI, M, -1e6, 1e6), flat, 1e-6)
    assert close(polygon_field(x, y, z, TRI[::-1], M), flat, 1e-14)
    half = polygon_field(x, 0 * y, z, TRI, [M[0], 0, M[2]], 0.0, np.inf)
    assert close([2 * half[0], 2 * half[2]], [polygon_field(x, 0 * y, z, TRI, M)[i] for i in (0, 2)], 1e-12)


def test_cutting_a_body_in_two_changes_nothing():
    x, y, z = points(50)
    whole = polygon_tensor(x, y, z, [(0, -100), (100, -100), (100, -20), (0, -20)], -50, 70)
    a = polygon_tensor(x, y, z, [(0, -100), (100, -20), (0, -20)], -50, 70)
    b = polygon_tensor(x, y, z, [(0, -100), (100, -100), (100, -20)], -50, 70)
    assert close([p + q for p, q in zip(a, b)], whole, 1e-12)


def test_points_in_line_with_an_edge_are_finite_and_points_inside_are_refused():
    v = [(0, -100), (100, -100), (100, -20), (0, -20)]
    on = polygon_field([0.0, 100.0, 200.0], 0.0, [10.0, 10.0, -20.0], v, M)
    near = polygon_field([1e-5, 100.0 + 1e-5, 200.0], 0.0, [10.0, 10.0, -20.0 + 1e-5], v, M)
    assert np.isfinite(on).all() and close(on, near, 1e-5)
    with pytest.raises(ValueError, match="inside"):
        polygon_field([50.0], 0.0, [-50.0], v, M)
    assert np.isfinite(polygon_field([50.0], 200.0, [-50.0], v, M, -50, 50)).all()  # beyond the body's end


def test_outline_checks():
    assert is_simple_polygon(TRI) and is_simple_polygon([(0, 0), (2, 0), (2, 2), (1, 0.5), (0, 2)])
    assert not is_simple_polygon([(0, 0), (1, 1), (1, 0), (0, 1)])
    assert not is_simple_polygon([(0, 0), (1, 1), (2, 2)])


# ------------------------------------------------------------------------- the section model


def test_an_oblique_finite_body_equals_the_rotated_block():
    """The section crosses a block of strike 30 degrees at 40 degrees."""
    mag = Magnetization(0.03, 0.8, 40, 200)
    main = InducingField(48000, -20, 5)
    block = Block(east=0, north=0, length=300, width=80, depth_top=40, depth_bottom=140, strike=30, magnetization=mag)
    d, az = np.linspace(-400, 400, 81), np.deg2rad(70)
    b = block.field(d * np.sin(az), d * np.cos(az), np.full(d.size, 3.0), main)
    want = sum(f * q for f, q in zip(main.direction, b))
    half = 40 / np.sin(np.deg2rad(40))
    body = SectionBody("b", ((-half, 40), (half, 40), (half, 140), (-half, 140)), mag, 150, 150)
    got = SectionModel((body,), main, 70.0, 30.0).calculate(d, 3.0)
    assert np.abs(got - want).max() < 1e-12 * np.abs(want).max()


def test_left_and_right_are_as_seen_along_the_profile():
    body = SectionBody("b", ((-20, 30), (20, 30), (20, 90), (-20, 90)), Magnetization(0.05), left=500, right=10)
    m = SectionModel((body,), FIELD, 0.0)  # looking north, left is west
    assert abs(m.calculate(0.0, 2.0, offset=200.0)) > 20 * abs(m.calculate(0.0, 2.0, offset=-200.0))


def test_models_survive_storage_and_mistakes_are_explained():
    body = SectionBody("b", ((0, 10), (5, 10), (5, 30)), Magnetization(0.02, 1.5, -30, 120), 40, None, True)
    m = SectionModel((body,), FIELD, 90.0, 10.0, (3.0, -0.01))
    assert SectionModel.from_dict(m.to_dict(), FIELD, 90.0) == m
    with pytest.raises(ParameterError, match="crosses itself"):
        SectionBody("x", ((0, 0), (1, 1), (1, 0), (0, 1)))
    with pytest.raises(ParameterError, match="three vertices"):
        SectionBody("x", ((0, 0), (1, 1)))
    with pytest.raises(ParameterError, match="strike"):
        SectionModel((body,), FIELD, 90.0, 85.0)
    with pytest.raises(ParameterError, match="susceptability"):
        SectionModel.from_dict({"bodies": [{"vertices": [[0, 1], [1, 1], [1, 2]], "susceptability": 1}]}, FIELD, 0.0)
    with pytest.raises(ParameterError, match="same name"):
        SectionModel.from_dict({"bodies": [body.to_dict(), body.to_dict()]}, FIELD, 0.0)


# ------------------------------------------------------------------------------- the fit


@pytest.fixture(scope="module")
def two_bodies():
    dyke = SectionBody("dyke", ((300, 30), (340, 30), (440, 300), (400, 300)), Magnetization(0.04))
    block = SectionBody("block", ((700, 80), (900, 80), (900, 250), (700, 250)), Magnetization(0.015), 200, 400)
    true = SectionModel((dyke, block), FIELD, 90.0, None, (12.0, 0.02))
    d = np.linspace(0, 1200, 241)
    return dyke, block, d, true.calculate(d, 2.0) + np.random.default_rng(1).normal(0, 1, d.size)


def test_susceptibilities_and_regional_are_recovered(two_bodies):
    dyke, block, d, obs = two_bodies
    start = SectionModel((dyke.with_susceptibility(0.5), block.with_susceptibility(0)), FIELD, 90.0)
    r = fit_model(start, d, obs, 2.0)
    assert [b.magnetization.susceptibility for b in r.model.bodies] == pytest.approx([0.04, 0.015], abs=2e-4)
    assert r.model.regional == pytest.approx((12, 0.02), abs=0.5)
    assert r.rms == pytest.approx(1.0, rel=0.15) and r.rms_before > 50
    assert rms(obs - r.model.calculate(d, 2.0)) == pytest.approx(r.rms, rel=1e-9)
    # the linear problem has one best answer: ordinary least squares gives the same numbers
    unit = [SectionModel((b.with_susceptibility(1),), FIELD, 90.0).calculate(d, 2.0) for b in (dyke, block)]
    ref = np.linalg.lstsq(np.column_stack([*unit, np.ones_like(d), d]), obs, rcond=None)[0]
    assert [b.magnetization.susceptibility for b in r.model.bodies] == pytest.approx(ref[:2], rel=1e-6)


def test_positions_are_recovered_within_their_stated_uncertainty(two_bodies):
    dyke, block, d, obs = two_bodies
    start = SectionModel((dyke.moved(25, 15).with_susceptibility(0.01), block.moved(-30, -20)), FIELD, 90.0)
    r = fit_model(start, d, obs, 2.0, mode="position")
    assert r.converged and r.rms == pytest.approx(1.0, rel=0.15)
    for got, want in zip(r.model.bodies, (dyke, block)):
        shift = got.xz[0] - want.xz[0]
        assert abs(shift[0]) < 4 * r.uncertainty[f"sideways position of {want.name}"]
        assert abs(shift[1]) < 4 * r.uncertainty[f"depth of {want.name}"]
    assert any("block" in t for t in r.trade_offs)  # a deeper, stronger block looks nearly the same


def test_the_stated_uncertainty_is_the_scatter_of_repeated_fits(two_bodies):
    dyke, _, d, _ = two_bodies
    true = SectionModel((dyke,), FIELD, 90.0)
    clean, rng = true.calculate(d, 2.0), np.random.default_rng(5)
    fits = [fit_model(true, d, clean + rng.normal(0, 3, d.size), 2.0, mode="position") for _ in range(40)]
    depth = np.std([f.model.bodies[0].top_depth for f in fits], ddof=1)
    assert depth == pytest.approx(np.mean([f.uncertainty["depth of dyke"] for f in fits]), rel=0.35)


def test_a_shape_fit_explains_the_data_and_stays_near_the_start(two_bodies):
    dyke, block, d, obs = two_bodies
    guess = SectionBody("dyke", ((310, 40), (360, 40), (360, 250), (310, 250)), Magnetization(0.01))
    start = SectionModel((guess, block), FIELD, 90.0)
    only_chi = fit_model(start, d, obs, 2.0)
    r = fit_model(start, d, obs, 2.0, mode="shape", noise=1.0)
    assert only_chi.rms > 5 and r.rms < 1.3
    assert r.uncertainty == {}  # held by the damping: no honest standard deviation exists
    tighter = fit_model(start, d, obs, 2.0, mode="shape", noise=1.0, damping=30.0)
    moved = [np.abs(q.model.bodies[0].xz - guess.xz).max() for q in (r, tighter)]
    assert moved[1] < moved[0]


def test_fixed_bodies_limits_and_depth_are_respected(two_bodies):
    dyke, block, d, obs = two_bodies
    held = SectionBody("dyke", dyke.vertices, Magnetization(0.02), fixed=True)
    r = fit_model(SectionModel((held, block), FIELD, 90.0), d, obs, 2.0, susceptibility_range=(0, 0.01))
    assert r.model.bodies[0] == held
    assert r.model.bodies[1].magnetization.susceptibility == pytest.approx(0.01) and r.at_limit == ("block",)
    up = fit_model(SectionModel((dyke.moved(0, 20),), FIELD, 90.0), d, obs, 2.0, mode="position", min_depth=45)
    assert up.model.bodies[0].top_depth >= 45 - 1e-6
    with pytest.raises(ParameterError, match="shallowest"):
        fit_model(SectionModel((dyke,), FIELD, 90.0), d, obs, 2.0, mode="position", min_depth=45)
    with pytest.raises(ParameterError, match="too few"):
        fit_model(SectionModel((dyke, block), FIELD, 90.0), d[:4], obs[:4], 2.0)


def test_the_starting_body_lies_under_the_anomaly(two_bodies):
    _, _, d, obs = two_bodies
    b = starting_body(d, obs, 2.0)
    assert 280 < b.centroid[0] < 400 and 10 < b.top_depth < 100


# ------------------------------------------------------------------------ the profile


def test_a_crooked_line_is_put_on_its_best_straight_line():
    t = np.linspace(0, 500, 101)
    wiggle = 3 * np.sin(t / 20)
    az = np.deg2rad(60)
    x = 1000 + t * np.sin(az) - wiggle * np.cos(az)
    y = 2000 + t * np.cos(az) + wiggle * np.sin(az)
    p = straight_profile(x[::-1], y[::-1], t[::-1])  # read from east to west
    assert p.azimuth == pytest.approx(60, abs=0.5) and p.length == pytest.approx(500, abs=2)
    assert (np.diff(p.distance) >= 0).all() and p.observed[0] == pytest.approx(0, abs=1)
    assert np.abs(p.offset).max() == pytest.approx(3, abs=0.7)
    assert np.corrcoef(p.offset, np.interp(p.distance, t, wiggle))[0, 1] > 0.95  # left is positive
    assert straight_profile(x[::-1], y[::-1], t, keep_direction=True).azimuth == pytest.approx(240, abs=0.5)
    s = straight_profile(np.zeros(9), np.arange(9.0)[::-1], np.arange(9.0))
    assert s.azimuth % 360 == pytest.approx(0, abs=1e-6)  # a north-south line runs from south to north
    with pytest.raises(ParameterError, match="same place"):
        straight_profile(np.zeros(9), np.zeros(9), np.zeros(9))
