"""Forward models validated against analytical results and Harmonica."""

import numpy as np
import pytest

from conftest import needs_harmonica
from magsurvey.core.directions import direction_vector, vector_to_direction
from magsurvey.modelling import (
    Block, Dyke, FaultStep, InducingField, Magnetization, Prism, Sill, Sphere, dipole_field,
    exact_total_field_anomaly, prism_field, source_from_dict, total_field_anomaly,
)
from magsurvey.modelling.prism import prism_tensor


def obs_plane(n=15, half=600.0, height=50.0):
    e = np.linspace(-half, half, n)
    E, N = np.meshgrid(e, e * 0.8)
    return E, N, np.full_like(E, height)


def test_direction_roundtrip():
    v = direction_vector(35.0, -12.0)
    assert np.linalg.norm(v) == pytest.approx(1.0)
    f, i, d = vector_to_direction(*v)
    assert (f, i, d) == pytest.approx((1.0, 35.0, -12.0))
    assert direction_vector(90, 0) == pytest.approx([0, 0, -1])  # down = -up


def test_dipole_on_axis_value():
    # On the axis of a vertical dipole, |B| = mu0/(4pi) * 2m / r^3
    m = 1e6
    be, bn, bu = dipole_field(0.0, 0.0, 100.0, 0.0, 0.0, 0.0, [0, 0, m])
    assert bu == pytest.approx(1e-7 * 2 * m / 100.0**3 * 1e9, rel=1e-9)
    assert be == pytest.approx(0) and bn == pytest.approx(0)


def test_prism_far_field_equals_dipole():
    """A small prism seen from far away is a dipole of moment M*V (rel. err ~ (size/r)^2)."""
    p = Prism(-5, 5, -5, 5, -205, -195)
    M = np.array([0.3, 1.2, -2.0])
    E, N, U = obs_plane()
    b1 = prism_field(E, N, U, p, M)
    b2 = dipole_field(E, N, U, 0, 0, -200, M * p.volume)
    for a, b in zip(b1, b2):
        assert np.max(np.abs(a - b)) / np.max(np.abs(b)) < 1e-5


def test_prism_tensor_is_trace_free():
    """Laplace's equation outside the body: Vxx + Vyy + Vzz = 0."""
    p = Prism(-40, 60, -30, 20, -150, -10)
    E, N, U = obs_plane(height=5.0)
    vxx, vyy, vzz, *_ = prism_tensor(E, N, U, p)
    assert np.max(np.abs(vxx + vyy + vzz)) < 1e-10 * np.max(np.abs(vzz))


def test_prism_finite_above_vertical_edges():
    p = Prism(-5, 5, -5, 5, -100, -1)
    E, N = np.meshgrid([-5.0, 0.0, 5.0], [-5.0, 5.0])
    b = prism_field(E, N, np.ones_like(E), p, [0, 0, -3.0])
    assert all(np.isfinite(c).all() for c in b)
    assert b[0][0, 0] == pytest.approx(-b[0][0, 2])  # symmetry


def test_infinite_slab_has_no_external_field():
    """A laterally infinite, uniformly (vertically) magnetised slab produces no
    external field; a 200 km wide slab approximates this near its centre."""
    p = Prism(-1e5, 1e5, -1e5, 1e5, -600, -100)
    E, N, U = obs_plane(n=5, half=500.0, height=0.0)
    M = np.array([0.0, 0.0, -1.0])  # 1 A/m: mu0*M = 1257 nT inside the slab
    be, bn, bu = prism_field(E, N, U, p, M)
    assert np.max(np.abs(bu)) < 5.0  # edge effect ~ mu0 M t / (2 pi R) ~ 1 nT
    assert np.max(np.abs(be)) < 0.1


def test_sphere_equals_dipole():
    s = Sphere(east=10, north=-20, depth=150, radius=30, magnetization=Magnetization(0.02))
    fld = InducingField(45000, 40, -5)
    E, N, U = obs_plane()
    b1 = s.field(E, N, U, fld)
    m = Magnetization(0.02).vector(fld) * (4 / 3 * np.pi * 30**3)
    b2 = dipole_field(E, N, U, 10, -20, -150, m)
    for a, b in zip(b1, b2):
        np.testing.assert_allclose(a, b, rtol=1e-12)


def test_rotated_block_symmetry():
    """A block striking 90 deg equals an unrotated block with swapped dimensions."""
    fld = InducingField(50000, 90, 0)
    E, N, U = obs_plane(height=10)
    a = Block(length=300, width=100, depth_top=20, depth_bottom=80, strike=90).field(E, N, U, fld)
    b = Block(length=100, width=300, depth_top=20, depth_bottom=80, strike=0).field(E, N, U, fld)
    for x, y in zip(a, b):
        np.testing.assert_allclose(x, y, atol=1e-9 * np.max(np.abs(y)))


def test_dipping_dyke_staircase_converges():
    fld = InducingField(50000, 50, 0)
    E, N, U = obs_plane(height=5)
    d20 = Dyke(dip=45, n_steps=20, depth_extent=200).field(E, N, U, fld)[2]
    d80 = Dyke(dip=45, n_steps=80, depth_extent=200).field(E, N, U, fld)[2]
    assert np.max(np.abs(d20 - d80)) / np.max(np.abs(d80)) < 0.02


def test_exact_vs_projected_tmi():
    """f·ΔB approximates |F+ΔB|-|F| to second order in |ΔB|/|F|."""
    fld = InducingField(50000, 60, 0)
    E, N, U = obs_plane(height=20)
    be, bn, bu = Sphere(depth=60, radius=40, magnetization=Magnetization(0.1)).field(E, N, U, fld)
    approx = total_field_anomaly(be, bn, bu, fld.direction)
    exact = exact_total_field_anomaly(be, bn, bu, fld.intensity_nt, fld.direction)
    bmag = np.sqrt(be**2 + bn**2 + bu**2)
    assert np.all(np.abs(exact - approx) <= bmag**2 / (2 * fld.intensity_nt) * 1.0001 + 1e-9)


def test_source_serialisation_roundtrip():
    for s in (Sphere(), Block(), Dyke(), Sill(), FaultStep()):
        s2 = source_from_dict(s.to_dict())
        assert s2 == s


def test_observation_below_source_top_rejected():
    from magsurvey.modelling import total_field
    with pytest.raises(ValueError):
        total_field([Block(depth_top=5, depth_bottom=10)], 0.0, 0.0, -6.0, InducingField())


@needs_harmonica
def test_prism_matches_harmonica():
    import harmonica as hm

    prisms = [(-50, 30, -20, 60, -120, -40), (100, 180, -90, -10, -300, -150)]
    M = np.array([[0.5, -1.0, -2.0], [1.5, 0.3, 0.7]])
    E, N, U = obs_plane(n=21, half=400, height=10.0)
    ours = [np.zeros_like(E) for _ in range(3)]
    for p, m in zip(prisms, M):
        b = prism_field(E, N, U, Prism(*p), m)
        ours = [o + c for o, c in zip(ours, b)]
    theirs = hm.prism_magnetic((E, N, U), prisms, (M[:, 0], M[:, 1], M[:, 2]), field="b", parallel=False)
    for a, b in zip(ours, theirs):
        np.testing.assert_allclose(a, b, rtol=1e-8, atol=1e-9 * np.max(np.abs(b)))


@needs_harmonica
def test_dipole_matches_harmonica():
    import harmonica as hm

    E, N, U = obs_plane(n=11, height=30)
    pos = (np.array([0.0, 120.0]), np.array([0.0, -80.0]), np.array([-100.0, -250.0]))
    mom = np.array([[1e5, 2e5, -3e5], [-4e5, 0.0, 1e5]])
    ours = dipole_field(E, N, U, *pos, mom)
    theirs = hm.dipole_magnetic((E, N, U), pos, (mom[:, 0], mom[:, 1], mom[:, 2]), field="b", parallel=False)
    for a, b in zip(ours, theirs):
        np.testing.assert_allclose(a, b, rtol=1e-10, atol=1e-12)
