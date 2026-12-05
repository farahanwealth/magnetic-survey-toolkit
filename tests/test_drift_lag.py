"""Loop drift correction, lag correction and diurnal correction from a base column.

Each test builds data whose true answer is known exactly and checks that the
correction recovers it.
"""

import numpy as np
import pandas as pd
import pytest

from magsurvey.core.dataset import ColumnRoles, Corrections, DatasetMeta, FieldKind, SurveyDataset
from magsurvey.core.errors import MetadataError, ParameterError, PreconditionError
from magsurvey.core.operations import run_operation
from magsurvey.corrections.drift import loop_drift_correction, match_base
from magsurvey.corrections.lag import lag_shift

T0 = pd.Timestamp("2024-03-01 08:00", tz="UTC")

# ---------------------------------------------------------------------------
# Loop drift
# ---------------------------------------------------------------------------

# Base visits at 0, 60 and 120 minutes. Between visits the base reading changes
# linearly: +10 nT in the first loop, then -4 nT in the second.
BASE_T = np.array([0.0, 3600.0, 7200.0])
BASE_D = np.array([0.0, 10.0, 6.0])
STN_T = np.array([-100.0, 600.0, 1800.0, 3000.0, 4200.0, 6000.0, 7300.0])
STN_A = np.array([5.0, 12.0, -3.0, 40.0, 7.0, -8.0, 2.0])  # the anomalies to recover


def loop_arrays():
    t = np.concatenate([BASE_T, STN_T])
    v = np.concatenate([50000.0 + BASE_D, 50000.0 + STN_A + np.interp(STN_T, BASE_T, BASE_D)])
    is_base = np.r_[np.ones(3, bool), np.zeros(7, bool)]
    order = np.argsort(t, kind="stable")
    return t[order], v[order], is_base[order], order


def test_loop_drift_recovers_a_piecewise_linear_drift_exactly():
    t, v, is_base, order = loop_arrays()
    r = loop_drift_correction(t, v, is_base)
    stn = ~is_base
    anomaly = np.concatenate([np.full(3, np.nan), STN_A])[order]
    inside = stn & (t >= 0) & (t <= 7200)
    np.testing.assert_allclose(r.corrected[inside], 50000.0 + anomaly[inside], atol=1e-9)
    np.testing.assert_allclose(r.corrected[is_base], 50000.0, atol=1e-9)  # bases return to the datum
    assert np.isnan(r.corrected[stn & ~inside]).all() and r.flag_outside[stn & ~inside].all()
    assert not r.flag_outside[inside].any()
    assert r.datum == 50000.0
    loops = r.loops
    assert loops["duration_min"].tolist() == [60.0, 60.0]
    np.testing.assert_allclose(loops["change_nT"], [10.0, -4.0])
    np.testing.assert_allclose(loops["rate_nT_per_h"], [10.0, -4.0])
    assert loops["readings_in_loop"].tolist() == [3, 2]
    rep = r.report
    assert (rep["base_visits"], rep["loops"], rep["not_corrected_outside_visits"]) == (3, 2, 2)
    assert rep["max_abs_change_nT"] == 10.0 and rep["max_abs_rate_nT_per_h"] == 10.0
    assert rep["longest_loop_min"] == 60.0


def test_loop_drift_datum_value():
    t, v, is_base, order = loop_arrays()
    r = loop_drift_correction(t, v, is_base, datum="value", datum_value=49990.0)
    anomaly = np.concatenate([np.full(3, np.nan), STN_A])[order]
    inside = ~is_base & (t >= 0) & (t <= 7200)
    np.testing.assert_allclose(r.corrected[inside], 49990.0 + anomaly[inside], atol=1e-9)
    with pytest.raises(MetadataError):
        loop_drift_correction(t, v, is_base, datum="median")


def test_loop_drift_needs_two_visits():
    t, v, is_base, _ = loop_arrays()
    one = is_base & (t == 0)
    with pytest.raises(PreconditionError, match="at least two base readings"):
        loop_drift_correction(t, v, one)
    same = np.array([0.0, 0.0, 10.0])
    with pytest.raises(PreconditionError, match="same time"):
        loop_drift_correction(same, np.ones(3), np.array([True, True, False]))


def test_match_base():
    assert match_base(["BASE", " BASE ", "base", "S1", None], "BASE").tolist() == [True, True, False, False, False]
    assert match_base([1, 1.0, "1", "01", 2], "1").tolist() == [True, True, True, True, False]


def loop_dataset(station_role=True):
    t, v, is_base, _ = loop_arrays()
    df = pd.DataFrame({"time": T0 + pd.to_timedelta(t, unit="s"), "stn": np.where(is_base, "BASE", "S"),
                       "tmi": v, "x": np.arange(10.0), "y": 0.0})
    roles = ColumnRoles(time="time", field="tmi", x="x", y="y", station="stn" if station_role else None)
    return SurveyDataset(df, roles, DatasetMeta(name="loops", field_kind=FieldKind.TOTAL_FIELD, xy_unit="metre",
                                                time_zone="UTC"))


def test_loop_drift_operation():
    ds = loop_dataset()
    res = run_operation("corrections.loop_drift", {"survey": ds}, {"base_value": "BASE"})
    out = res.output
    assert out.roles.field == "tmi_ldc" and Corrections.LOOP_DRIFT in out.meta.corrections
    assert out.data["is_base_reading"].sum() == 3 and out.data["qc_drift_uncorrected"].sum() == 2
    np.testing.assert_allclose(out.data.loc[out.data["is_base_reading"], "tmi_ldc"], 50000.0, atol=1e-9)
    assert ds.data["tmi"].equals(out.data["tmi"])  # the input column is untouched
    loops = res.tables["loops"]
    assert loops["start"].tolist() == ["2024-03-01 08:00:00", "2024-03-01 09:00:00"]
    assert res.report["base_column"] == "stn" and res.report["loops"] == 2
    assert any("2 reading(s) lie before the first or after the last base visit" in w for w in res.warnings)
    with pytest.raises(PreconditionError, match="already been loop-corrected"):
        run_operation("corrections.loop_drift", {"survey": out}, {"base_value": "BASE"})
    # time variation is removed once: the other diurnal corrections refuse
    with pytest.raises(PreconditionError, match="already been corrected for time variation"):
        run_operation("corrections.diurnal_column", {"survey": out}, {"base_column": "tmi"})


def test_loop_drift_operation_refusals():
    with pytest.raises(MetadataError, match="map a 'station' column"):
        run_operation("corrections.loop_drift", {"survey": loop_dataset(station_role=False)}, {})
    ds = loop_dataset(station_role=False)
    res = run_operation("corrections.loop_drift", {"survey": ds}, {"base_column": "stn"})
    assert res.report["base_visits"] == 3
    with pytest.raises(ParameterError):
        run_operation("corrections.loop_drift", {"survey": ds}, {"base_column": "nope"})
    with pytest.raises(PreconditionError, match="No reading"):
        run_operation("corrections.loop_drift", {"survey": ds}, {"base_column": "stn", "base_value": "B1"})


# ---------------------------------------------------------------------------
# Diurnal correction from a base column
# ---------------------------------------------------------------------------


def column_dataset(base):
    n = len(base)
    t = T0 + pd.to_timedelta(np.arange(n) * 10.0, unit="s")
    variation = np.asarray(base, float) - 50100.0
    anomaly = 30.0 * np.sin(np.arange(n) / 4.0)
    df = pd.DataFrame({"t": t, "mag": 48000.0 + anomaly + np.nan_to_num(variation), "bmag": base,
                       "x": np.arange(n) * 5.0, "y": 0.0})
    ds = SurveyDataset(df, ColumnRoles(time="t", field="mag", x="x", y="y"),
                       DatasetMeta(name="col", field_kind=FieldKind.TOTAL_FIELD, xy_unit="metre", time_zone="UTC"))
    return ds, anomaly


def test_diurnal_from_column_is_exact():
    base = 50100.0 + 8.0 * np.sin(np.arange(50) / 9.0)
    base[7] = np.nan
    ds, anomaly = column_dataset(base)
    res = run_operation("corrections.diurnal_column", {"survey": ds},
                        {"base_column": "bmag", "datum": "value", "datum_value": 50100.0})
    out = res.output
    ok = np.isfinite(base)
    np.testing.assert_allclose(out.field_values()[ok], 48000.0 + anomaly[ok], atol=1e-9)
    assert np.isnan(out.field_values()[7]) and out.data["qc_diurnal_uncorrected"].tolist().count(True) == 1
    assert any("1 record(s) have no base value" in w for w in res.warnings)
    assert Corrections.DIURNAL in out.meta.corrections and res.report["not_corrected"] == 1
    med = run_operation("corrections.diurnal_column", {"survey": ds}, {"base_column": "bmag"})
    assert med.report["datum_nT"] == pytest.approx(np.median(base[ok]))
    with pytest.raises(PreconditionError):
        run_operation("corrections.diurnal_column", {"survey": out}, {"base_column": "bmag"})


def test_diurnal_from_column_checks():
    ds, _ = column_dataset(50100.0 + np.zeros(10))
    with pytest.raises(ParameterError, match="cannot be the survey's own field column"):
        run_operation("corrections.diurnal_column", {"survey": ds}, {"base_column": "mag"})
    with pytest.raises(ParameterError, match="is not in"):
        run_operation("corrections.diurnal_column", {"survey": ds}, {"base_column": "nope"})
    ds.data["txt"] = "n/a"
    with pytest.raises(PreconditionError, match="no numeric values"):
        run_operation("corrections.diurnal_column", {"survey": ds}, {"base_column": "txt"})
    res = run_operation("corrections.diurnal_column", {"survey": ds}, {"base_column": "x"})  # not a field
    assert any("not in the range of Earth's total field" in w for w in res.warnings)
    stormy, _ = column_dataset(50100.0 + np.linspace(0.0, 300.0, 10))
    res = run_operation("corrections.diurnal_column", {"survey": stormy}, {"base_column": "bmag"})
    assert any("possible magnetic storm" in w for w in res.warnings)


# ---------------------------------------------------------------------------
# Lag
# ---------------------------------------------------------------------------

SPEED, DT, N = 40.0, 0.25, 401  # 40 m/s, 4 Hz: 10 m between readings, 4 km lines


def bump(x):
    return 100.0 * np.exp(-((x - 5000.0) ** 2) / (2 * 200.0 ** 2))


def two_lines(lag_s):
    """Line 1 flown east, line 2 flown west, 100 m apart, over an anomaly centred at x = 5000 m.

    Each reading is time-stamped ``lag_s`` after it was measured, so its value is
    that of the position the aircraft had ``lag_s`` earlier.
    """
    t1 = np.arange(N) * DT
    x1 = 4000.0 + SPEED * t1
    t2 = t1[-1] + 60.0 + np.arange(N) * DT
    x2 = 8000.0 - SPEED * (t2 - t2[0])
    t = np.r_[t1, t2]
    x = np.r_[x1, x2]
    y = np.r_[np.zeros(N), np.full(N, 100.0)]
    line = np.r_[np.full(N, 10), np.full(N, 20)]
    true_x = np.r_[x1 - SPEED * lag_s, x2 + SPEED * lag_s]
    return t, x, y, line, bump(true_x), true_x


@pytest.mark.parametrize("lag_s", [1.25, 0.3])
def test_lag_shift_recovers_the_measurement_positions(lag_s):
    t, x, y, line, val, true_x = two_lines(lag_s)
    results = {
        "seconds": lag_shift({"x": x, "y": y}, line, lag_s, "seconds", times_s=t),
        "records": lag_shift({"x": x, "y": y}, line, lag_s / DT, "records"),
        "metres": lag_shift({"x": x, "y": y}, line, lag_s * SPEED, "metres", x=x, y=y),
    }
    n_flag = int(np.ceil(lag_s / DT - 1e-9))  # readings whose measurement point precedes the line start
    for unit, r in results.items():
        ok = ~r.flag
        assert r.flag.sum() == 2 * n_flag, unit
        assert r.flag[:n_flag].all() and r.flag[N:N + n_flag].all(), unit  # at the start of each line
        np.testing.assert_allclose(r.coords["x"][ok], true_x[ok], atol=1e-6, err_msg=unit)
        np.testing.assert_allclose(r.coords["y"][ok], y[ok], atol=1e-9, err_msg=unit)
        np.testing.assert_allclose(bump(r.coords["x"][ok]), val[ok], atol=1e-6, err_msg=unit)
        assert np.isnan(r.coords["x"][r.flag]).all()
        assert r.report["records_unpositioned"] == 2 * n_flag and r.report["lines"] == 2
    np.testing.assert_allclose(results["seconds"].coords["x"], results["metres"].coords["x"], atol=1e-6)
    np.testing.assert_allclose(results["seconds"].coords["x"], results["records"].coords["x"], atol=1e-6)


def test_lag_removes_the_herringbone_offset():
    t, x, y, line, val, _ = two_lines(1.25)
    peaks = [x[line == k][np.argmax(val[line == k])] for k in (10, 20)]
    assert peaks == [5050.0, 4950.0]  # uncorrected: displaced 50 m along each direction of flight
    r = lag_shift({"x": x, "y": y}, line, 1.25, "seconds", times_s=t)
    xc = r.coords["x"]
    assert [xc[line == k][np.argmax(val[line == k])] for k in (10, 20)] == [5000.0, 5000.0]


def test_lag_shift_checks():
    t, x, y, line, _, _ = two_lines(1.0)
    with pytest.raises(ParameterError):
        lag_shift({"x": x}, line, 1.0, "fiducials")
    with pytest.raises(ParameterError):
        lag_shift({"x": x}, line, np.nan, "records")
    with pytest.raises(PreconditionError, match="needs the time column"):
        lag_shift({"x": x}, line, 1.0, "seconds")
    with pytest.raises(PreconditionError, match="metric x/y"):
        lag_shift({"x": x}, line, 1.0, "metres")
    t_bad = t.copy()
    t_bad[[3, 4]] = t_bad[[4, 3]]
    with pytest.raises(PreconditionError, match="Times go backwards within line 10"):
        lag_shift({"x": x}, line, 1.0, "seconds", times_s=t_bad)
    r = lag_shift({"x": x}, line, -1.0, "seconds", times_s=t)  # negative: moved forward; the line ends flag
    assert r.flag[N - 4:N].all() and not r.flag[:N - 4].any()


def lag_dataset(lag_s=1.25, **meta):
    t, x, y, line, val, _ = two_lines(lag_s)
    df = pd.DataFrame({"time": T0 + pd.to_timedelta(t, unit="s"), "line": line, "x": x, "y": y, "mag": val})
    m = dict(name="air", field_kind=FieldKind.ANOMALY, crs="EPSG:32633", xy_unit="metre", time_zone="UTC")
    m.update(meta)
    return SurveyDataset(df, ColumnRoles(time="time", line="line", x="x", y="y", field="mag"), DatasetMeta(**m))


def test_lag_operation():
    ds = lag_dataset()
    res = run_operation("corrections.lag", {"survey": ds}, {"lag": 1.25})
    out = res.output
    assert (out.roles.x, out.roles.y) == ("x_lag", "y_lag") and Corrections.LAG in out.meta.corrections
    assert out.data["qc_lag_no_position"].sum() == 10
    assert ds.data["x"].equals(out.data["x"])  # the original coordinates are kept
    rep = res.report
    assert rep["median_sample_interval_s"] == 0.25 and rep["median_speed_m_per_s"] == 40.0
    assert rep["equivalent_distance_m"] == 50.0 and rep["new_columns"] == {"x": "x_lag", "y": "y_lag"}
    assert res.tables["lines"]["unpositioned"].tolist() == [5, 5]
    assert any("10 reading(s) at line ends" in w for w in res.warnings)
    m = run_operation("corrections.lag", {"survey": ds}, {"lag": 50.0, "lag_unit": "metres"})
    np.testing.assert_allclose(m.output.data["x_lag"], out.data["x_lag"], atol=1e-6)
    assert m.report["equivalent_time_s"] == 1.25
    with pytest.raises(PreconditionError, match="already recorded"):
        run_operation("corrections.lag", {"survey": out}, {"lag": 1.25})


def test_lag_operation_refusals():
    ds = lag_dataset()
    no_line = SurveyDataset(ds.data, ds.roles.with_(line=None), ds.meta)
    with pytest.raises(MetadataError, match="map a line column"):
        run_operation("corrections.lag", {"survey": no_line}, {"lag": 1.0})
    no_time = SurveyDataset(ds.data, ds.roles.with_(time=None), ds.meta)
    with pytest.raises(MetadataError, match="needs a time column"):
        run_operation("corrections.lag", {"survey": no_time}, {"lag": 1.0})
    assert run_operation("corrections.lag", {"survey": no_time}, {"lag": 5, "lag_unit": "records"}).report["lag"] == 5
    degrees = lag_dataset(crs="EPSG:4326", xy_unit="degree")
    with pytest.raises(PreconditionError, match="metres"):
        run_operation("corrections.lag", {"survey": degrees}, {"lag": 50.0, "lag_unit": "metres"})
    res = run_operation("corrections.lag", {"survey": ds}, {"lag": -1.25})
    assert any("Negative lag" in w for w in res.warnings)
