"""Diurnal correction, main-field removal guardrails, levelling, microlevelling."""

import numpy as np
import pandas as pd
import pytest

from magsurvey.core.dataset import ColumnRoles, Corrections, DatasetMeta, FieldKind, SurveyDataset
from magsurvey.core.errors import MetadataError, PreconditionError
from magsurvey.core.operations import run_operation
from magsurvey.corrections.diurnal import diurnal_correction
from magsurvey.corrections.levelling import find_crossovers, level_lines
from magsurvey.modelling import InducingField, Magnetization, Sphere, SurveyLayout, synthetic_grid, synthetic_survey
from magsurvey.modelling.synthetic import synthetic_diurnal


def test_diurnal_exact_recovery_and_no_extrapolation():
    tb = np.arange(0, 3600, 10.0)
    base_true = 48000 + synthetic_diurnal(tb)
    ts = np.arange(-100, 3700, 7.0)
    anomaly = 20 * np.sin(ts / 300)
    obs = 48000 + anomaly + synthetic_diurnal(ts)
    r = diurnal_correction(ts, obs, tb, base_true, datum="value", datum_value=48000.0, max_gap_s=60)
    inside = (ts >= 0) & (ts <= tb[-1])
    assert np.all(np.isnan(r.corrected[~inside]))
    assert r.flag_outside_coverage[~inside].all()
    # error only from linear interpolation of the 10 s base series
    assert np.nanmax(np.abs(r.corrected[inside] - 48000 - anomaly[inside])) < 0.05


def test_diurnal_gap_flagged():
    tb = np.r_[np.arange(0, 1000, 10.0), np.arange(1500, 3000, 10.0)]
    ts = np.array([500.0, 1200.0, 2000.0])
    r = diurnal_correction(ts, np.zeros(3), tb, np.zeros(tb.size), max_gap_s=60)
    assert list(r.flag_in_gap) == [False, True, False]


def _ts_dataset(times, values, kind=FieldKind.TOTAL_FIELD, corrections=()):
    df = pd.DataFrame({"t": times, "f": values, "x": np.arange(len(values)) * 1.0, "y": 0.0})
    return SurveyDataset(df, ColumnRoles(time="t", field="f", x="x", y="y"),
                         DatasetMeta(name="d", field_kind=kind, corrections=corrections, xy_unit="metre"))


def test_diurnal_operation_guardrails():
    t_aware = pd.date_range("2024-01-01", periods=10, freq="10s", tz="UTC")
    t_naive = pd.date_range("2024-01-01", periods=10, freq="10s")
    s = _ts_dataset(t_aware, np.zeros(10))
    b_naive = _ts_dataset(t_naive, np.zeros(10))
    with pytest.raises(MetadataError):
        run_operation("corrections.diurnal", {"survey": s, "base": b_naive}, {})
    s_n = _ts_dataset(t_naive, np.zeros(10))
    with pytest.raises(MetadataError):  # both naive: needs explicit confirmation
        run_operation("corrections.diurnal", {"survey": s_n, "base": b_naive}, {})
    res = run_operation("corrections.diurnal", {"survey": s_n, "base": b_naive}, {"confirm_same_clock": True})
    assert Corrections.DIURNAL in res.output.meta.corrections
    with pytest.raises(PreconditionError):  # cannot correct twice
        run_operation("corrections.diurnal", {"survey": res.output, "base": b_naive}, {"confirm_same_clock": True})


def test_igrf_removal_refuses_anomaly_and_double_correction():
    t = pd.date_range("2024-01-01", periods=3, freq="1min", tz="UTC")
    a = _ts_dataset(t, np.zeros(3), kind=FieldKind.ANOMALY)
    with pytest.raises(PreconditionError, match="ABSOLUTE"):
        run_operation("corrections.igrf_removal", {"survey": a}, {})
    done = _ts_dataset(t, np.full(3, 48000.0), corrections=(Corrections.MAIN_FIELD,))
    with pytest.raises(PreconditionError, match="already"):
        run_operation("corrections.igrf_removal", {"survey": done}, {})
    nocrs = _ts_dataset(t, np.full(3, 48000.0))
    with pytest.raises(MetadataError, match="CRS"):
        run_operation("corrections.igrf_removal", {"survey": nocrs}, {"height_source": "constant", "height_m": 0})


def test_full_chain_recovers_true_anomaly(tmp_path, example_dir):
    """Raw absolute field -> diurnal -> IGRF: the recovered anomaly equals the
    forward-modelled truth up to a constant (base datum) with scatter at the noise
    level sqrt(0.3² + 0.1²) = 0.32 nT (survey and base noise)."""
    from magsurvey.io import ImportSpec
    from magsurvey.project import Project

    pr = Project.create(tmp_path / "p", "chain")
    s = pr.import_table(ImportSpec(
        path=str(example_dir / "ground_survey_raw.csv"),
        roles=dict(x="Easting", y="Northing", field="TMI_nT", time="Time", elevation="Elev_m", line="Line",
                   station="Station"),
        crs="EPSG:32633", field_kind="total_field", time_zone="Europe/Vienna", date_column="Date",
        time_kind="time_of_day")).output
    b = pr.import_table(ImportSpec(path=str(example_dir / "base_station.csv"), roles=dict(time="DateTime", field="F_nT"),
                                   field_kind="total_field", time_zone="Europe/Vienna", time_kind="datetime")).output
    q = pr.run("qc.run_checks", {"survey": s.id}, {})
    d = pr.run("corrections.diurnal", {"survey": q.output.id, "base": b.id}, {})
    e = pr.run("qc.apply_flags", {"survey": d.output.id}, {"flag_columns": "qc_spike"})
    a = pr.run("corrections.igrf_removal", {"survey": e.output.id}, {"height_reference": "mean_sea_level"}).output
    assert a.meta.field_kind == FieldKind.ANOMALY
    assert set(a.meta.corrections) >= {Corrections.DIURNAL, Corrections.MAIN_FIELD, Corrections.QC_EDIT}
    truth = pd.read_csv(example_dir / "ground_survey_truth.csv")
    m = a.data.merge(truth, on=["Line", "Station"])
    diff = (m["anomaly_nT"] - m["anomaly_true_nT"]).to_numpy()
    diff = diff[np.isfinite(diff)]
    assert np.std(diff - np.median(diff)) < 0.40
    assert diff.size > 2400


def make_levelling_case(seed=0, tie_errors=True):
    rng = np.random.default_rng(seed)
    src = [Sphere(east=1500, north=1200, depth=400, radius=200, magnetization=Magnetization(0.03))]
    lay = SurveyLayout(0, 3000, 0, 2400, line_spacing=200, station_spacing=20, line_direction="EW",
                       tie_spacing=1000, height=60)
    ds = synthetic_survey(src, lay, InducingField(50000, 60, 0))
    df = ds.data.copy()
    kinds = df.groupby("line")["line_type"].first()
    offs = {lid: (rng.normal(0, 5.0) if (kinds[lid] == "line" or tie_errors) else 0.0) for lid in kinds.index}
    df["tmi"] = df["tmi_true"] + df["line"].map(offs)
    return ds.derive(data=df, name="levelling test", provenance=ds.meta.provenance), offs


def test_crossovers_found():
    ds, _ = make_levelling_case()
    x, y = ds.xy()
    types = dict(zip(ds.line_ids(), ds.column("line_type")))
    xo = find_crossovers(x, y, ds.field_values(), ds.line_ids(), types)
    assert len(xo) == 13 * 4  # 13 lines x 4 ties
    np.testing.assert_allclose(np.sort(xo.x.unique()), [0, 1000, 2000, 3000], atol=1e-6)


@pytest.mark.parametrize("method,tie_errors", [("ties_fixed_constant", False), ("ties_fixed_linear", False),
                                               ("network_least_squares", True)])
def test_levelling_removes_constant_offsets(method, tie_errors):
    """Ties-fixed methods assume accurate ties; the network adjustment also
    corrects errors on the ties."""
    ds, offs = make_levelling_case(tie_errors=tie_errors)
    x, y = ds.xy()
    types = dict(zip(ds.line_ids(), ds.column("line_type")))
    lev, xo, table, rep = level_lines(x, y, ds.field_values(), ds.line_ids(), types, method)
    assert rep["misfit_rms_before"] > 3.0
    assert rep["misfit_rms_after"] < 0.05 * rep["misfit_rms_before"]
    err = lev - ds.data["tmi_true"].to_numpy()
    # after levelling, the residual is a single constant (absolute level is unrecoverable)
    assert np.std(err) < 0.1


def test_levelling_operation_reports_tables():
    ds, _ = make_levelling_case()
    res = run_operation("corrections.tie_line_levelling", {"survey": ds}, {})
    assert "crossovers" in res.tables and len(res.tables["crossovers"]) == 52
    assert Corrections.TIE_LINE_LEVELLING in res.output.meta.corrections


def test_microlevelling_reduces_striping_and_reports_noise():
    src = [Sphere(east=1500, north=1500, depth=300, radius=150, magnetization=Magnetization(0.03))]
    g = synthetic_grid(src, InducingField(50000, 60, 0), x0=0, y0=0, nx=151, ny=151, dx=20, height=50)
    rng = np.random.default_rng(2)
    rows_per_line = 5  # 100 m lines on a 20 m grid, E-W lines
    stripe = np.repeat(rng.normal(0, 2.0, 151 // rows_per_line + 1), rows_per_line)[:151]
    noisy = g.values + stripe[:, None]
    gn = g.derive(noisy, name="striped", provenance=g.meta.provenance)
    res = run_operation("corrections.microlevelling", {"grid": gn}, {"line_azimuth": 90.0, "line_spacing": 100.0})
    corr = res.outputs[0].values
    inner = (slice(20, -20), slice(20, -20))
    # Random line offsets have energy at all across-line wavelengths; only the part
    # shorter than ~4 x line spacing is separable from geology. Measure that part:
    from magsurvey.transforms.fft import apply_filter
    from magsurvey.transforms.filters import butterworth_highpass_response

    def hp_across(v):
        return apply_filter(v, 20, 20, lambda kx, ky, k: butterworth_highpass_response(np.abs(ky), 400.0, 4))[0]

    before = np.std(hp_across(noisy - g.values)[inner])
    after = np.std(hp_across(corr - g.values)[inner])
    assert after < 0.3 * before
    # Low discrimination (Minty 1991): on CLEAN data, a compact anomaly ~4 line
    # spacings wide loses ~6 % of its peak with default parameters (measured during
    # development; documented in docs/VALIDATION.md) ...
    clean = run_operation("corrections.microlevelling", {"grid": g}, {"line_azimuth": 90.0, "line_spacing": 100.0})
    change = np.max(np.abs(clean.outputs[0].values - g.values)[inner]) / np.max(np.abs(g.values))
    assert change < 0.10
    # ... which an amplitude limit on the noise estimate bounds by construction.
    lim = run_operation("corrections.microlevelling", {"grid": g},
                        {"line_azimuth": 90.0, "line_spacing": 100.0, "amplitude_limit": 1.0})
    assert np.nanmax(np.abs(lim.outputs[0].values - g.values)) <= 1.0 + 1e-9
    assert any("removed-noise grid" in w for w in res.warnings)
