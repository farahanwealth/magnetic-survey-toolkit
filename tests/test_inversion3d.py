"""3-D susceptibility inversion: operator, solver and recovery of known blocks."""

import numpy as np
import pytest
from scipy.optimize import lsq_linear

from magsurvey.core.errors import ParameterError
from magsurvey.core.units import MU_0
from magsurvey.modelling.bodies import InducingField
from magsurvey.modelling.inversion3d import (
    MISFIT_PATTERN, ForwardOperator, depth_weights, edge_level, invert, layer_edges, neighbour_correlation,
)
from magsurvey.modelling.prism import Prism, prism_field

FIELD = InducingField(50000.0, 55.0, -8.0)


def block_anomaly(x, y, height, prism, chi, inducing=FIELD):
    f = inducing.direction
    b = prism_field(x, y, np.full(x.shape, height), prism, chi * inducing.intensity_nt * 1e-9 / MU_0 * f)
    return f[0] * b[0] + f[1] * b[1] + f[2] * b[2]


def small_operator(**kw):
    return ForwardOperator((7, 9), 10.0, 12.0, layer_edges(0.0, 8.0, 40.0), 5.0, FIELD, pad=(2, 1), **kw)


def test_layers_cover_the_depth_and_grow_downwards():
    e = layer_edges(0.0, 15.0, 600.0)
    assert e[0] == 0 and e[-1] == pytest.approx(600)
    assert (np.diff(np.diff(e)) > 0).all()
    with pytest.raises(ParameterError):
        layer_edges(0.0, 50.0, 40.0)
    with pytest.raises(ParameterError, match="layers"):
        layer_edges(0.0, 1.0, 1e5)


def test_the_operator_equals_the_sum_of_its_prisms_and_its_transpose_is_right():
    rng = np.random.default_rng(0)
    op = small_operator()
    m = rng.uniform(0, 0.05, op.model_shape)
    x, y = np.meshgrid(10.0 * np.arange(9), 12.0 * np.arange(7))
    want = np.zeros(op.shape)
    for (k, j, i), chi in np.ndenumerate(m):
        xc, yc = 10.0 * (i - 1), 12.0 * (j - 2)
        want += block_anomaly(x, y, 5.0, Prism(xc - 5, xc + 5, yc - 6, yc + 6, -op.edges[k + 1], -op.edges[k]), chi)
    got = op.forward(m)
    assert np.abs(got - want).max() < 1e-12 * np.abs(want).max()
    r = rng.normal(size=op.shape)
    assert (got * r).sum() == pytest.approx((m * op.adjoint(r)).sum(), rel=1e-12)


def test_depth_weighting_follows_the_decay_of_the_kernel():
    op = ForwardOperator((15, 15), 10.0, 10.0, layer_edges(0.0, 5.0, 200.0), 20.0, FIELD)
    w, z0 = depth_weights(op)
    assert w[0] == 1 and (np.diff(w) < 0).all()
    assert 15 < z0 < 25  # for thin cells the decay is that of a dipole at height + depth


@pytest.mark.parametrize("trend", ["none", "constant"])
def test_the_bounded_solution_equals_scipys_dense_solver(trend):
    """Same objective, set up independently as a dense matrix and solved by another method."""
    rng = np.random.default_rng(1)
    op = ForwardOperator((7, 7), 10.0, 12.0, layer_edges(0.0, 10.0, 33.0), 5.0, FIELD, pad=(1, 1))
    true = np.zeros(op.model_shape)
    true[1, 3:6, 3:6] = 0.05
    noise = 1.0
    d = op.forward(true) + rng.normal(0, noise, op.shape) + (20 if trend == "constant" else 0)
    beta = 2e4
    got = invert(d, op, noise=noise, beta=beta, tol=1e-10, max_iter=5000, trend=trend, upper=0.03)

    n = true.size
    g = np.array([op.forward(np.eye(1, n, i).reshape(op.model_shape)).ravel() for i in range(n)]).T
    nz, ny, nx = op.model_shape
    w = np.repeat(depth_weights(op)[0], ny * nx)
    thick = np.diff(op.edges)
    vol = np.repeat(thick / thick.mean(), ny * nx)
    mid = 0.5 * (op.edges[1:] + op.edges[:-1])
    idx = np.arange(n).reshape(op.model_shape)

    def differences(a, b, c):
        r = np.zeros((a.size, n))
        r[np.arange(a.size), a.ravel()] = -c * w[a.ravel()]
        r[np.arange(a.size), b.ravel()] = c * w[b.ravel()]
        return r

    parts = [np.diag(np.sqrt(vol) * w)]
    a = idx[:, :, :-1]
    parts.append(differences(a, idx[:, :, 1:], 2 * np.sqrt(vol[a.ravel()])))
    a = idx[:, :-1, :]
    parts.append(differences(a, idx[:, 1:, :], 2 * np.sqrt(vol[a.ravel()])))
    parts.append(differences(idx[:-1], idx[1:], np.repeat(2 * thick.mean() / np.diff(mid), ny * nx)))
    g, rhs = g / noise, d.ravel() / noise
    if trend == "constant":
        g, rhs = g - g.mean(0), rhs - rhs.mean()
    big = np.vstack([g] + [np.sqrt(beta) * p for p in parts])
    sol = lsq_linear(big, np.r_[rhs, np.zeros(big.shape[0] - rhs.size)], (0, 0.03), method="bvls", tol=1e-14)
    want = sol.x.reshape(op.model_shape)[:, 1:-1, 1:-1]
    assert ((want <= 1e-9).mean() > 0.05) and (want >= 0.03 - 1e-9).any()  # both bounds are in play
    assert np.abs(got.model - want).max() < 1e-5 * want.max()


@pytest.fixture(scope="module")
def recovered():
    """One block at 80-180 m depth under a 30 x 30 grid, with noise of 1 % of the range."""
    n, h = 30, 5.0
    x, y = np.meshgrid(25.0 * np.arange(n), 25.0 * np.arange(n))
    clean = block_anomaly(x, y, h, Prism(315, 435, 265, 385, -180, -80), 0.05)
    noise = 0.01 * np.ptp(clean)
    d = clean + np.random.default_rng(0).normal(0, noise, clean.shape)
    op = ForwardOperator((n, n), 25.0, 25.0, layer_edges(0.0, 20.0, 400.0), h, FIELD, pad=(4, 4))
    return d, noise, op, invert(d, op, noise=noise)


def test_a_known_block_is_found_at_the_right_place(recovered):
    d, noise, op, res = recovered
    assert res.reached_target and res.chi2 / res.n_data == pytest.approx(1.0, abs=0.06)
    assert np.sqrt(np.mean((d - res.predicted) ** 2)) == pytest.approx(noise, rel=0.05)
    k, j, i = np.unravel_index(res.model.argmax(), res.model.shape)
    assert abs(25.0 * i - 375) <= 25 and abs(25.0 * j - 325) <= 25
    mid = 0.5 * (op.edges[1:] + op.edges[:-1])
    assert 80 < mid[k] < 180
    # The amount of magnetisation is NOT well determined (see the module notes): 1.7 times the truth here.
    moment = (res.model * np.diff(op.edges)[:, None, None]).sum() * 625
    assert 1.0 < moment / (0.05 * 120 * 120 * 100) < 2.2
    assert res.model.min() >= 0


def test_fitting_the_level_with_the_model_inflates_it(recovered):
    """Why the zero level must be settled first; the module notes quote this effect."""
    d, noise, op, res = recovered
    joint = invert(d, op, noise=noise, trend="constant")
    thick = np.diff(op.edges)[:, None, None]
    assert (joint.model * thick).sum() > 1.3 * (res.model * thick).sum()


def test_gaps_in_the_grid_carry_no_weight(recovered):
    d, noise, op, res = recovered
    gap = d.copy()
    gap[2:6, 2:6] = np.nan
    r = invert(gap, op, noise=noise)
    assert r.n_data == d.size - 16 and np.isfinite(r.predicted).all()
    assert np.unravel_index(r.model.argmax(), r.model.shape)[1:] == np.unravel_index(res.model.argmax(), res.model.shape)[1:]


def test_the_misfit_shows_when_the_data_error_is_too_large(recovered):
    """Independent errors leave a misfit without pattern; with five times the error, part of the anomaly is left in it."""
    d, noise, op, res = recovered
    assert abs(neighbour_correlation(d - res.predicted)) < 0.25
    loose = invert(d, op, noise=5 * noise)
    assert loose.reached_target and neighbour_correlation(d - loose.predicted) > MISFIT_PATTERN
    ramp = np.add.outer(np.arange(20.0), np.arange(20.0))
    assert neighbour_correlation(ramp) > 0.8 and neighbour_correlation(np.zeros((5, 5))) == 0
    ramp[3, 4] = np.nan  # a gap in the data is left out
    assert neighbour_correlation(ramp) > 0.8


def test_noise_alone_needs_no_susceptibility():
    op = small_operator()
    d = np.random.default_rng(2).normal(0, 1.0, op.shape)
    r = invert(d, op, noise=1.2)
    assert r.model.max() == 0 and r.reached_target


def test_a_misfit_that_cannot_be_reached_is_reported():
    op = small_operator()
    d = -block_anomaly(*np.meshgrid(10.0 * np.arange(9), 12.0 * np.arange(7)), 5.0, Prism(30, 50, 30, 50, -30, -10), 0.05,
                       InducingField(50000, 90, 0))
    r = invert(d, ForwardOperator((7, 9), 10.0, 12.0, op.edges, 5.0, InducingField(50000, 90, 0)), noise=0.01)
    assert not r.reached_target


def test_edge_level_is_the_median_of_the_outer_nodes():
    g = np.full((8, 8), 100.0)
    g[0], g[-1], g[:, 0], g[:, -1] = 7, 7, 7, 7
    assert edge_level(g) == 7
    g[0] = np.nan
    assert edge_level(np.where(np.arange(8)[:, None] == 0, np.nan, g)) in (7.0, 100.0)
    with pytest.raises(ParameterError):
        edge_level(np.full((3, 3), np.nan))


def test_impossible_settings_are_refused():
    with pytest.raises(ParameterError, match="above the top"):
        ForwardOperator((5, 5), 10.0, 10.0, np.array([0.0, 10.0]), -1.0, FIELD)
    op = small_operator()
    d = np.zeros(op.shape)
    with pytest.raises(ParameterError, match="data error"):
        invert(d, op, noise=0.0)
    with pytest.raises(ParameterError, match="expects"):
        invert(d[1:], op, noise=1.0)
    with pytest.raises(ParameterError, match="limits"):
        invert(d, op, noise=1.0, upper=0.0)
