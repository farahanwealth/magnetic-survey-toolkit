"""Wavenumber-domain transforms validated against analytical forward models.

Errors are measured as max|computed − true| / max|true| away from the grid edges
(an interior zone of 30 cells = 600 m, about two source depths), because FFT
methods are inherently approximate near edges (see docs/VALIDATION.md)."""

import numpy as np
import pytest

from conftest import interior, needs_harmonica, rel_max_error
from magsurvey.core.dataset import FieldKind
from magsurvey.core.errors import PreconditionError
from magsurvey.core.operations import run_operation
from magsurvey.modelling import InducingField, synthetic_grid
from magsurvey.transforms import continuation, derivatives, enhancement, filters, reduction, regional, spectrum
from magsurvey.transforms.fft import edge_zone, fill_gaps


def grid_at(src, fld, geo, h=0.0):
    return synthetic_grid(src, fld, height=h, **geo).values.copy()  # grids are read-only


def test_vertical_derivative_matches_analytical(sphere_model, field_i60):
    src, geo = sphere_model
    T = grid_at(src, field_i60, geo)
    d = 0.5
    true_vd = (grid_at(src, field_i60, geo, -d) - grid_at(src, field_i60, geo, d)) / (2 * d)  # d/d(depth)
    vd, _ = derivatives.derivative_z(T, 20.0, 20.0)
    assert rel_max_error(vd, true_vd, interior(T.shape, 30)) < 0.005


def test_second_vertical_derivative_equals_minus_horizontal_laplacian(sphere_model, field_i60):
    src, geo = sphere_model
    T = grid_at(src, field_i60, geo, 0.0)
    v2, _ = derivatives.derivative_z(T, 20.0, 20.0, order=2)
    lap = (np.gradient(np.gradient(T, 20.0, axis=1), 20.0, axis=1)
           + np.gradient(np.gradient(T, 20.0, axis=0), 20.0, axis=0))
    assert rel_max_error(v2, -lap, interior(T.shape, 30)) < 0.05  # FD Laplacian is 2nd-order accurate


def test_horizontal_derivative_fft_vs_fd(sphere_model, field_i60):
    src, geo = sphere_model
    T = grid_at(src, field_i60, geo)
    a, _ = derivatives.derivative_x(T, 20.0, 20.0, "fft")
    b, _ = derivatives.derivative_x(T, 20.0, 20.0, "fd")
    # analytical reference: fine central difference of the forward model
    assert rel_max_error(a, b, interior(T.shape, 30)) < 0.02


def test_upward_continuation_matches_analytical(sphere_model, field_i60):
    src, geo = sphere_model
    T = grid_at(src, field_i60, geo)
    for h in (50.0, 200.0):
        uc, diag = continuation.upward_continuation(T, 20.0, 20.0, h)
        assert diag["max_gain"] <= 1.0 + 1e-12  # stable
        assert rel_max_error(uc, grid_at(src, field_i60, geo, h), interior(T.shape, 30)) < 0.01


def test_downward_continuation_recovers_lower_level(sphere_model, field_i60):
    src, geo = sphere_model
    T100 = grid_at(src, field_i60, geo, 100.0)
    dc, diag = continuation.downward_continuation(T100, 20.0, 20.0, 100.0, cutoff_wavelength=80.0, order=8)
    assert diag["max_gain"] > 1.0
    assert rel_max_error(dc, grid_at(src, field_i60, geo, 0.0), interior(T100.shape, 30)) < 0.02


def test_downward_continuation_noise_tradeoff(sphere_model, field_i60):
    """Noise-free synthetics hide the instability: with 0.05 nT noise (0.5 % of the
    signal) a weakly stabilised continuation is destroyed, while a strongly
    stabilised one is robust but biased by smoothing (resolution vs stability)."""
    src, geo = sphere_model
    T0 = grid_at(src, field_i60, geo, 0.0)
    noisy = grid_at(src, field_i60, geo, 100.0) + np.random.default_rng(0).normal(0, 0.05, T0.shape)
    inner = interior(T0.shape, 30)
    weak, d1 = continuation.downward_continuation(noisy, 20, 20, 100.0, cutoff_wavelength=80.0, order=8)
    strong, d2 = continuation.downward_continuation(noisy, 20, 20, 100.0, cutoff_wavelength=400.0, order=8)
    assert d1["max_gain"] > 1e5 and d2["max_gain"] < 10
    assert rel_max_error(weak, T0, inner) > 10.0  # noise amplified beyond the signal
    assert 0.05 < rel_max_error(strong, T0, inner) < 0.2  # stable but smoothed


@pytest.mark.parametrize("inc,dec", [(30.0, 10.0), (60.0, -20.0), (-45.0, 5.0)])
def test_rtp_matches_vertical_field_model(sphere_model, inc, dec):
    src, geo = sphere_model
    T = grid_at(src, InducingField(50000, inc, dec), geo)
    rtp, diag = reduction.reduce_to_pole(T, 20.0, 20.0, inclination=inc, declination=dec)
    pole = grid_at(src, InducingField(50000, 90.0, 0.0), geo)
    assert rel_max_error(rtp, pole, interior(T.shape, 30)) < 0.02
    assert diag["max_gain"] == pytest.approx(diag["theoretical_max_gain"], rel=1e-3)


def test_rte_matches_horizontal_field_model(sphere_model):
    src, geo = sphere_model
    T = grid_at(src, InducingField(50000, 30.0, 10.0), geo)
    rte, _ = reduction.reduce_to_equator(T, 20.0, 20.0, inclination=30.0, declination=10.0)
    eq = grid_at(src, InducingField(50000, 0.0, 10.0), geo)
    assert rel_max_error(rte, eq, interior(T.shape, 30)) < 0.02


def test_rtp_gain_grows_at_low_latitude_and_rte_does_not():
    kx = np.linspace(-1, 1, 101)[None, :]
    ky = np.linspace(-1, 1, 101)[:, None]
    k = np.hypot(kx, ky)
    common = dict(field_dec=0.0, mag_dec=0.0, target_field_dec=0.0, target_mag_dec=0.0)
    for inc in (60.0, 20.0, 5.0):
        rtp = reduction.reduction_response(kx, ky, k, field_inc=inc, mag_inc=inc, target_field_inc=90,
                                           target_mag_inc=90, **common)
        rte = reduction.reduction_response(kx, ky, k, field_inc=inc, mag_inc=inc, target_field_inc=0,
                                           target_mag_inc=0, **common)
        assert np.abs(rtp).max() == pytest.approx(1 / np.sin(np.deg2rad(inc)) ** 2, rel=1e-6)
        assert np.abs(rte).max() <= 1.0 + 1e-9
    # pseudo-inclination caps the gain at about 1/sin^2(Ia)
    rtp_s = reduction.reduction_response(kx, ky, k, field_inc=5.0, mag_inc=5.0, target_field_inc=90,
                                         target_mag_inc=90, pseudo_inclination=30.0, **common)
    assert np.abs(rtp_s).max() < 1 / np.sin(np.deg2rad(30)) ** 2 + 1e-6


def test_butterworth_responses():
    k = np.array([2 * np.pi / 100.0])
    assert filters.butterworth_lowpass_response(k, 100.0, 4)[0] == pytest.approx(2**-0.5)
    assert filters.butterworth_highpass_response(k, 100.0, 4)[0] == pytest.approx(2**-0.5)
    kk = np.linspace(0.001, 1, 50)
    lp = filters.butterworth_lowpass_response(kk, 50.0, 3)
    hp = filters.butterworth_highpass_response(kk, 50.0, 3)
    np.testing.assert_allclose(lp**2 + hp**2, 1.0, atol=1e-12)  # power complementary
    assert filters.gaussian_lowpass_response(k, 100.0)[0] == pytest.approx(0.5)


def test_lowpass_plus_highpass_partition_a_grid(sphere_model, field_i60):
    src, geo = sphere_model
    T = grid_at(src, field_i60, geo)
    lo, _ = filters.lowpass(T, 20, 20, 400.0, kind="gaussian")
    hi, _ = filters.highpass(T, 20, 20, 400.0, kind="gaussian")
    np.testing.assert_allclose(lo + hi, T, atol=1e-8 * np.abs(T).max())


def test_directional_filter_removes_chosen_strike_only():
    """E–W striking stripes (strike 90°) are removed; N–S striking stripes pass.
    (Real features with the rejected strike are removed too — documented.)"""
    n = 128
    wave = 5.0 * np.sin(2 * np.pi * np.arange(n) / 16.0)
    ew = wave[:, None] * np.ones((1, n))  # varies with y only -> strikes E-W
    ns = wave[None, :] * np.ones((n, 1))  # varies with x only -> strikes N-S
    inner = interior((n, n), 20)
    out_ew, _ = filters.directional_filter(ew, 10, 10, strike_deg=90.0, exponent=8.0)
    out_ns, _ = filters.directional_filter(ns, 10, 10, strike_deg=90.0, exponent=8.0)
    # ~6 % remains: the cosine taper of the padded zone makes the stripes vary
    # slightly along x, leaking energy out of the rejected direction.
    assert np.std(out_ew[inner]) < 0.10 * np.std(ew[inner])
    assert np.max(np.abs(out_ns - ns)[inner]) < 0.05 * np.max(np.abs(ns))


def test_analytic_signal_tilt_theta_properties(sphere_model, field_i60):
    src, geo = sphere_model
    T = grid_at(src, field_i60, geo)
    asig, _ = enhancement.analytic_signal(T, 20, 20)
    tilt, _ = enhancement.tilt_derivative(T, 20, 20)
    theta, _ = enhancement.theta_map(T, 20, 20)
    assert np.all(asig >= 0)
    assert np.nanmax(np.abs(tilt)) <= 90.0
    assert np.nanmin(theta) >= 0 and np.nanmax(theta) <= 1.0 + 1e-12
    # Over the source centre of an RTP-like (vertical) field the tilt is ~ +90 deg
    Tp = grid_at(src, InducingField(50000, 90, 0), geo)
    tp, _ = enhancement.tilt_derivative(Tp, 20, 20)
    assert tp[100, 100] > 85.0


def test_gaps_are_masked_and_filled_fraction_reported(sphere_model, field_i60):
    src, geo = sphere_model
    T = grid_at(src, field_i60, geo)
    T[90:110, 20:40] = np.nan
    out, diag = continuation.upward_continuation(T, 20, 20, 100.0)
    assert np.isnan(out[95, 25]) and diag["filled_fraction"] > 0
    filled, gap = fill_gaps(T)
    assert np.isfinite(filled).all() and gap.sum() == 400


def test_edge_zone():
    v = np.ones((10, 10), bool)
    z = edge_zone(v, 2)
    assert z[0, 0] and z[1, 5] and not z[5, 5]


def test_polynomial_regional_recovers_plane_robustly():
    ny, nx = 60, 80
    X, Y = np.meshgrid(np.arange(nx) * 10.0, np.arange(ny) * 10.0)
    plane = 100 + 0.05 * X - 0.02 * Y
    bump = 300 * np.exp(-((X - 400) ** 2 + (Y - 300) ** 2) / 2000.0)
    reg, _ = regional.polynomial_surface(plane + bump, 10, 10, degree=1, robust=True)
    assert np.max(np.abs(reg - plane)) < 0.5
    reg_ols, _ = regional.polynomial_surface(plane + bump, 10, 10, degree=1, robust=False)
    assert np.max(np.abs(reg_ols - plane)) > np.max(np.abs(reg - plane))  # OLS biased by the anomaly


def test_spectral_depth_on_continued_random_field():
    """A white random field continued upward by h has P(k) ∝ exp(-2hk), so the
    RAPS slope must return h (self-consistency of the estimator). Without a taper,
    detrending breaks periodicity and leakage flattens the steep spectrum, biasing
    the depth low — which is why a taper is applied by default."""
    rng = np.random.default_rng(3)
    n, d, h = 256, 10.0, 60.0
    w = rng.normal(size=(n, n))
    kx = 2 * np.pi * np.fft.fftfreq(n, d)
    K = np.hypot(kx[None, :], kx[:, None])
    field = np.real(np.fft.ifft2(np.fft.fft2(w) * np.exp(-K * h)))
    s = spectrum.radial_power_spectrum(field, d, d)  # default 10 % taper
    fit = spectrum.spectral_depth(s["k"], s["log_power"], 0.01, 0.15)
    assert fit["depth"] == pytest.approx(h, rel=0.03)
    s0 = spectrum.radial_power_spectrum(field, d, d, taper_fraction=0.0)
    biased = spectrum.spectral_depth(s0["k"], s0["log_power"], 0.01, 0.15)["depth"]
    assert biased < 0.95 * h


def test_rtp_operation_refuses_total_field(sphere_model, field_i60):

    src, geo = sphere_model
    g = synthetic_grid(src, field_i60, **geo)
    g_tf = g.derive(g.values + 50000, name="tf", provenance=g.meta.provenance, field_kind=FieldKind.TOTAL_FIELD)
    with pytest.raises(PreconditionError):
        run_operation("transforms.reduce_to_pole", {"grid": g_tf}, {"inclination": 60, "declination": 10})
    res = run_operation("transforms.reduce_to_pole", {"grid": g}, {"inclination": 10, "declination": 0})
    assert any("Low inclination" in w for w in res.warnings)
    assert res.output.meta.field_kind == FieldKind.ANOMALY


@needs_harmonica
def test_fft_operators_match_harmonica(sphere_model, field_i60):
    """Same operators on the same NaN-free grid: our padded result vs Harmonica's
    unpadded one, compared in the interior."""
    import harmonica as hm
    import xarray as xr

    src, geo = sphere_model
    T = grid_at(src, field_i60, geo)
    x = geo["x0"] + geo["dx"] * np.arange(geo["nx"])
    da = xr.DataArray(T, coords={"northing": x, "easting": x}, dims=("northing", "easting"))
    pad = dict(pad="none", detrend="none")
    inner = interior(T.shape, 30)
    # Harmonica's derivative_upward uses (-|k|)^n (derivative towards +z up);
    # ours is the derivative with respect to depth (|k|^n): equal and opposite for n odd.
    ours, _ = derivatives.derivative_z(T, 20, 20, **pad)
    assert rel_max_error(ours, -hm.derivative_upward(da).values, inner) < 1e-6
    ours2, _ = derivatives.derivative_z(T, 20, 20, order=2, **pad)
    assert rel_max_error(ours2, hm.derivative_upward(da, order=2).values, inner) < 1e-6
    ours, _ = continuation.upward_continuation(T, 20, 20, 100.0, **pad)
    assert rel_max_error(ours, hm.upward_continuation(da, 100.0).values, inner) < 1e-6
    # RTP differs by ~0.14 % of peak: treatment of the k = 0 and Nyquist terms of
    # the complex operator (rfft vs full FFT). Against the analytical pole field our
    # unpadded error is 0.13 % and Harmonica's 0.27 %.
    ours, _ = reduction.reduce_to_pole(T, 20, 20, inclination=60, declination=10, **pad)
    assert rel_max_error(ours, hm.reduction_to_pole(da, 60, 10).values, inner) < 5e-3
