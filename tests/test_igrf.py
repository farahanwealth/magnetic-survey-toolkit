"""IGRF-14 synthesis: analytical checks and independent-implementation oracle."""

import datetime as dt
import warnings

import numpy as np
import pytest

from conftest import needs_ppigrf
from magsurvey.core.errors import MetadataError, ScientificWarning
from magsurvey.corrections import igrf as ig


def test_schmidt_sum_rule():
    """Schmidt semi-normalised functions satisfy sum_m (P_n^m)^2 = 1 for every theta."""
    th = np.linspace(0.01, np.pi - 0.01, 37)
    P, _ = ig.schmidt_legendre(th, 13)
    for n in range(14):
        np.testing.assert_allclose((P[n, : n + 1] ** 2).sum(axis=0), 1.0, atol=1e-12)


def test_legendre_derivative_matches_finite_difference():
    th = np.linspace(0.2, 2.9, 15)
    h = 1e-6
    P, dP = ig.schmidt_legendre(th, 13)
    Pp, _ = ig.schmidt_legendre(th + h, 13)
    Pm, _ = ig.schmidt_legendre(th - h, 13)
    np.testing.assert_allclose(dP, (Pp - Pm) / (2 * h), atol=1e-7)


def test_axial_dipole_exact():
    """With only g10, the field is an axial dipole: Br = 2 g10 (a/r)^3 cos(th),
    Btheta = g10 (a/r)^3 sin(th)."""
    g = np.zeros((14, 14))
    h = np.zeros((14, 14))
    g[1, 0] = -30000.0
    r = np.array([6371.2, 7000.0])
    th = np.array([0.7, 2.1])
    X, Y, Z = ig.synthesise_geocentric(r, th, np.array([0.3, 1.0]), g, h, 13)
    a = ig.REFERENCE_RADIUS_KM
    br = 2 * g[1, 0] * (a / r) ** 3 * np.cos(th)
    bt = g[1, 0] * (a / r) ** 3 * np.sin(th)
    np.testing.assert_allclose(Z, -br, rtol=1e-12)
    np.testing.assert_allclose(X, -bt, rtol=1e-12)
    np.testing.assert_allclose(Y, 0, atol=1e-9)


def test_geodetic_to_geocentric_equator_and_pole():
    r, colat, delta = ig.geodetic_to_geocentric([0.0, 90.0], [0.0, 0.0])
    assert r[0] == pytest.approx(ig.WGS84_A_KM)
    assert r[1] == pytest.approx(ig.WGS84_A_KM * (1 - ig.WGS84_F), rel=1e-9)
    np.testing.assert_allclose(delta, 0, atol=1e-12)


def test_coefficients_interpolation_and_validity():
    g2020, _ = ig.coefficients_at(2020.0)
    assert g2020[1, 0] == pytest.approx(-29403.41)
    g2025, _ = ig.coefficients_at(2025.0)
    assert g2025[1, 0] == pytest.approx(-29350.0)
    g_mid, _ = ig.coefficients_at(2022.5)
    assert g_mid[1, 0] == pytest.approx((-29403.41 - 29350.0) / 2)
    g2027, _ = ig.coefficients_at(2027.0)
    assert g2027[1, 0] == pytest.approx(-29350.0 + 2 * 12.6)
    with pytest.raises(MetadataError):
        ig.coefficients_at(2031.0)
    with pytest.raises(MetadataError):
        ig.coefficients_at(1899.0)


def test_predictive_segment_warns():
    with pytest.warns(ScientificWarning):
        ig.igrf(0.0, 45.0, 0.0, 2026.5)


def test_plausible_global_values():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out = ig.igrf(np.array([0, 90, -60, 150]), np.array([0, 60, -30, -80]), 0.0, 2024.0)
    assert np.all((out["F"] > 22000) & (out["F"] < 67000))


def test_decimal_year():
    assert ig.decimal_year(["2024-01-01"])[0] == pytest.approx(2024.0)
    assert ig.decimal_year(["2023-07-02 12:00"])[0] == pytest.approx(2023.5, abs=1e-6)


POINTS = [(3.4, 6.5, 0), (-0.1, 51.5, 100), (150, -35, 2000), (-70, -15, 4000), (20, 80, 0), (100, -89, 0),
          (-120, 40, 10000)]


@needs_ppigrf
@pytest.mark.parametrize("year", [1950, 2000, 2020, 2025])
def test_matches_ppigrf_at_model_epochs(year):
    """At exact model epochs both codes use identical coefficients; residual
    differences (< 1e-3 nT) come only from WGS84 constant precision."""
    import ppigrf

    for lon, lat, h in POINTS:
        r = ig.igrf(lon, lat, h, float(year))
        be, bn, bu = ppigrf.igrf(lon, lat, h / 1000, dt.datetime(year, 1, 1))
        assert abs(r["X"] - bn.item()) < 1e-3
        assert abs(r["Y"] - be.item()) < 1e-3
        assert abs(r["Z"] + bu.item()) < 1e-3


@needs_ppigrf
@pytest.mark.parametrize("date", [dt.datetime(1965, 3, 1), dt.datetime(2010, 6, 15), dt.datetime(2024, 1, 1),
                                  dt.datetime(2027, 7, 1)])
def test_matches_ppigrf_between_epochs(date):
    """Between epochs we interpolate in decimal years (as the IAGA reference code);
    ppigrf interpolates in calendar time. With secular variation < 150 nT/yr the
    difference is < 0.5 nT — far below the IGRF's own uncertainty."""
    import ppigrf

    ty = ig.decimal_year([date])[0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for lon, lat, h in POINTS:
            r = ig.igrf(lon, lat, h, ty)
            be, bn, bu = ppigrf.igrf(lon, lat, h / 1000, date)
            d = max(abs(r["X"] - bn.item()), abs(r["Y"] - be.item()), abs(r["Z"] + bu.item()))
            assert d < 0.5
