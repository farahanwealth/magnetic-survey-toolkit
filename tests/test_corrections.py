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


def test_records_at_lon_lat_zero_are_flagged_and_warned_about():
    """As in the USGS Santa Fe East file: a record with longitude = latitude = 0
    (a missing GPS fix) gets a main field computed at 0°N 0°E. It is not changed,
    but QC flags it and the main-field removal warns."""
    from magsurvey.qc import checks

    df = pd.DataFrame({"lon": [-105.9, -105.9, 0.0], "lat": [36.0, 36.01, 0.0], "mag": [51000.0, 51001.0, 50976.9]})
    ds = SurveyDataset(df, ColumnRoles(lon="lon", lat="lat", field="mag"),
                       DatasetMeta(name="t", field_kind=FieldKind.TOTAL_FIELD, corrections=(Corrections.DIURNAL,)))
    res = run_operation("corrections.igrf_removal", {"survey": ds},
                        {"date_source": "fixed_date", "survey_date": "2005-12-05", "height_source": "constant",
                         "height_m": 2000.0})
    assert any("1 record(s) are at longitude 0, latitude 0" in w for w in res.warnings)
    a = res.output.data["anomaly_nT"].to_numpy()
    assert abs(a[0]) < 1000 and abs(a[2]) > 10000  # wrong by tens of thousands of nT: hence the warning
    assert checks.run_qc(ds, checks.QCParameters()).flags["qc_zero_position"].tolist() == [False, False, True]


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
                                               ("network_least_squares", True), ("network_robust", True)])
def test_levelling_removes_constant_offsets(method, tie_errors):
    """Ties-fixed methods assume accurate ties; the network adjustments also
    correct errors on the ties."""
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
    assert res.report["crossovers_skipped_in_gaps"] == 0
    assert {"median_misfit_before", "median_misfit_after"} <= set(res.tables["line_corrections"].columns)
    assert Corrections.TIE_LINE_LEVELLING in res.output.meta.corrections


def test_crossovers_bridge_short_gaps_in_values_but_not_long_ones():
    """Lines here are E-W at y = 0, 200, ... with stations every 20 m, and ties
    are N-S at x = 0, 1000, 2000, 3000, so line 0 crosses a tie at x = 1000."""
    ds, _ = make_levelling_case()
    x, y = ds.xy()
    types = dict(zip(ds.line_ids(), ds.column("line_type")))
    lines = ds.line_ids()
    on_line = (pd.Series(lines).map(types) == "line").to_numpy() & (y == 0)
    v = ds.field_values().copy()
    at = {xi: v[on_line & (x == xi)][0] for xi in (980.0, 1040.0)}

    short = v.copy()
    short[on_line & ((x == 1000) | (x == 1020))] = np.nan  # the crossing record and the next one
    xo = find_crossovers(x, y, short, lines, types)
    assert len(xo) == 52 and xo.attrs["skipped_in_gaps"] == 0
    row = xo[(xo.line_value.notna()) & np.isclose(xo.x, 1000) & np.isclose(xo.y, 0)]
    assert len(row) == 1
    # linear between the valued records at 980 m and 1040 m, 20 m into the 60 m gap
    assert row.line_value.iloc[0] == pytest.approx(at[980.0] + (20 / 60) * (at[1040.0] - at[980.0]), abs=1e-9)

    long = v.copy()
    long[on_line & (x >= 900) & (x <= 1100)] = np.nan  # 240 m between valued records = 12 steps
    xo = find_crossovers(x, y, long, lines, types)
    assert len(xo) == 51 and xo.attrs["skipped_in_gaps"] == 1
    assert not (np.isclose(xo.x, 1000) & np.isclose(xo.y, 0)).any()
    rep = level_lines(x, y, long, lines, types, "network_least_squares")[3]
    assert rep["crossovers_skipped_in_gaps"] == 1
    res = run_operation("corrections.tie_line_levelling", {"survey": ds.derive(
        data=ds.data.assign(tmi=long), name="gap", provenance=ds.meta.provenance)}, {})
    assert any("1 crossover(s) were not used" in w for w in res.warnings)


def test_one_bad_tie_median_resists_linear_trend_does_not_network_corrects():
    """The tie at x = 1000 m carries a +100 nT level error; the other three
    ties are exact. Every line crosses all four ties.

    * ties_fixed_constant: a line's misfits are three times -offset and once
      100 - offset, so their median is -offset: the lines come out exact and
      the bad tie keeps its +100 nT.
    * ties_fixed_linear: a straight line through misfits 0, 100, 0, 0 at 0,
      1000, 2000, 3000 m leaves residuals -40, +70, -20, -10 nT (worked out
      by hand), on every line: the misfits get worse and the op says so.
    * network_least_squares moves the bad tie and fits every crossover.
    """
    ds, _ = make_levelling_case(tie_errors=False)
    x, _y = ds.xy()
    lid = ds.line_ids()
    tie = np.asarray(ds.column("line_type")) == "tie"
    tie_at = {xi: pd.unique(lid[tie & np.isclose(x, xi)])[0] for xi in (0.0, 1000.0, 2000.0, 3000.0)}
    df = ds.data.copy()
    df.loc[df.line == tie_at[1000.0], "tmi"] += 100.0
    ds = ds.derive(data=df, name="bad tie", provenance=ds.meta.provenance)

    def run(method):
        res = run_operation("corrections.tie_line_levelling", {"survey": ds}, {"method": method})
        worse = [w for w in res.warnings if "made the crossover misfits worse" in w]
        return res, worse, res.tables["line_corrections"].set_index("line")["median_misfit_after"]

    res, worse, med = run("ties_fixed_constant")
    assert not worse
    assert med[tie_at[1000.0]] == pytest.approx(100.0, abs=1e-9)
    assert all(med[tie_at[xi]] == pytest.approx(0.0, abs=1e-9) for xi in (0.0, 2000.0, 3000.0))
    lev = res.output.field_values()
    exact = ~np.isin(lid, [tie_at[1000.0]])
    np.testing.assert_allclose(lev[exact], ds.data["tmi_true"].to_numpy()[exact], atol=1e-9)

    res, worse, med = run("ties_fixed_linear")
    assert res.report["misfit_median_abs_after"] == pytest.approx(30.0, abs=1e-6)  # median of 10, 20, 40, 70 x 13
    assert res.report["misfit_median_abs_after"] > res.report["misfit_median_abs_before"]
    expected = {0.0: -40.0, 1000.0: 70.0, 2000.0: -20.0, 3000.0: -10.0}
    for xi, m in expected.items():
        assert med[tie_at[xi]] == pytest.approx(m, abs=1e-6)
    assert len(worse) == 1 and "network_least_squares" in worse[0]
    assert f"{tie_at[1000.0]} +70.00" in worse[0]  # the worst tie is named first

    for method in ("network_least_squares", "network_robust"):
        res, worse, med = run(method)
        assert not worse
        assert med.notna().all() and med.abs().max() < 1e-6


def test_default_levelling_is_the_robust_network_and_is_recorded():
    """Errors on the ties are the rule in real surveys (Santa Fe East, Yathong:
    docs/theory/02_corrections.md, 2.5). With ±5 nT errors on lines and ties,
    holding the ties fixed leaves them in the lines; the default does not.
    The method is written into the recipe, so a project saved when the default
    was ties_fixed_constant replays with that method."""
    ds, _ = make_levelling_case(tie_errors=True)
    res = run_operation("corrections.tie_line_levelling", {"survey": ds}, {})
    assert res.step.parameters["method"] == "network_robust"
    assert res.report["method"] == "network_robust" and res.report["network_parts"] == 1
    err = res.output.field_values() - ds.data["tmi_true"].to_numpy()
    assert np.std(err) < 0.01
    fixed = run_operation("corrections.tie_line_levelling", {"survey": ds}, {"method": "ties_fixed_constant"})
    assert np.std(fixed.output.field_values() - ds.data["tmi_true"].to_numpy()) > 0.5


def test_separate_networks_are_reported():
    """Two survey blocks 10 km apart with no line or tie joining them: each is
    levelled within itself, and the operation warns that nothing fixes their
    levels relative to each other."""
    ds, _ = make_levelling_case(tie_errors=True)
    second = ds.data.assign(x=ds.data["x"] + 10_000.0, line=ds.data["line"] + 100_000, tmi=ds.data["tmi"] + 50.0)
    both = ds.derive(data=pd.concat([ds.data, second], ignore_index=True), name="two blocks",
                     provenance=ds.meta.provenance)
    res = run_operation("corrections.tie_line_levelling", {"survey": both}, {})
    assert res.report["network_parts"] == 2
    assert sum("2 separate networks" in w for w in res.warnings) == 1
    err = res.output.field_values() - both.data["tmi_true"].to_numpy()
    block = (both.data["line"] >= 100_000).to_numpy()
    assert np.std(err[~block]) < 0.01 and np.std(err[block]) < 0.01
    fixed = run_operation("corrections.tie_line_levelling", {"survey": both}, {"method": "ties_fixed_constant"})
    assert fixed.report["network_parts"] == 2 and not any("separate networks" in w for w in fixed.warnings)


def test_robust_network_resists_a_level_error_that_changes_along_a_tie():
    """As on tie 2712 of the USGS Santa Fe East survey: the tie at x = 1000 m is
    60 nT out over its northern end only (y >= 2100 m), where it crosses the
    lines at y = 2200 and 2400 m. One constant per tie cannot fit that: least
    squares lets those two crossovers pull their lines, Huber weights do not."""
    ds, _ = make_levelling_case(tie_errors=True)
    x, y = ds.xy()
    lid = ds.line_ids()
    tie = np.asarray(ds.column("line_type")) == "tie"
    bad_tie = pd.unique(lid[tie & np.isclose(x, 1000.0)])[0]
    df = ds.data.copy()
    df.loc[(lid == bad_tie) & (y >= 2100), "tmi"] += 60.0
    ds = ds.derive(data=df, name="tie error at one end", provenance=ds.meta.provenance)
    truth = ds.data["tmi_true"].to_numpy()
    types = dict(zip(lid, ds.column("line_type")))
    line_at = {yy: pd.unique(lid[~tie & np.isclose(y, yy)])[0] for yy in (0.0, 1200.0, 2200.0, 2400.0)}

    def line_errors(lev):
        err = lev - truth
        err = err - np.median(err[~tie])  # the absolute level is not recoverable
        return {yy: float(np.median(err[lid == k])) for yy, k in line_at.items()}

    lev, xo, _, rep = level_lines(x, y, ds.field_values(), lid, types, "network_least_squares")
    e = line_errors(lev)
    assert abs(e[2200.0]) > 5 and abs(e[2400.0]) > 5  # pulled by the two bad crossovers

    lev, xo, table, rep = level_lines(x, y, ds.field_values(), lid, types, "network_robust")
    e = line_errors(lev)
    assert all(abs(v) < 0.05 for v in e.values()), e
    bad = ((xo.tie == bad_tie) & (xo.y >= 2100)).to_numpy()
    assert bad.sum() == 2 and (xo.weight[bad] < 0.05).all() and (xo.weight[~bad] == 1.0).all()
    assert rep["crossovers_downweighted"] == 2 and rep["misfit_median_abs_after"] < 1e-3
    after = table.set_index("line")["median_misfit_after"]
    assert abs(after[bad_tie]) < 1e-3  # its other crossovers are fitted

    res = run_operation("corrections.tie_line_levelling", {"survey": ds}, {"method": "network_robust"})
    assert "weight" in res.tables["crossovers"].columns and res.report["crossovers_downweighted"] == 2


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


def test_tie_lines_given_by_a_code_in_the_line_type_column():
    """As in Geoscience Australia's line data, where the line type is a number (2 traverse, 4 tie)."""
    from magsurvey.ops import tie_mask

    ds, _ = make_levelling_case()
    df = ds.data.copy()
    df["line_type"] = np.where(df["line_type"].astype(str) == "tie", 4.0, 2.0)
    coded = ds.derive(data=df, name="coded", provenance=ds.meta.provenance)
    ref = run_operation("corrections.tie_line_levelling", {"survey": ds}, {})
    with pytest.raises(PreconditionError, match=r"holds 2, 4, and none of them is a tie value \('tie'\)"):
        run_operation("corrections.tie_line_levelling", {"survey": coded}, {})
    res = run_operation("corrections.tie_line_levelling", {"survey": coded}, {"tie_values": "4"})
    np.testing.assert_array_equal(res.output.field_values(), ref.output.field_values())
    # text and numbers, with or without decimals, in either kind of column
    assert tie_mask(np.array([4.0, 2.0, 4.0]), "4").tolist() == [True, False, True]
    assert tie_mask(pd.Series(["TIE", " tie", "line", "4", "4.0"], dtype="string"), "tie, 4").tolist() == \
        [True, True, False, True, True]
    assert not tie_mask(np.array([1.0, 2.0]), "tie").any()
    g = run_operation("gridding.grid", {"survey": coded}, {"cell_size": 100.0, "exclude_tie_lines": True,
                                                           "tie_values": "4"})
    assert g.report["tie_records_excluded"] == int((df["line_type"] == 4.0).sum()) > 0
    g0 = run_operation("gridding.grid", {"survey": coded}, {"cell_size": 100.0, "exclude_tie_lines": True})
    assert any("none of them is a tie value" in w for w in g0.warnings)
