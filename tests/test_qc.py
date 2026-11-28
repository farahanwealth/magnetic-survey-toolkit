"""Quality-control checks and line geometry."""

import numpy as np
import pandas as pd
import pytest

from magsurvey.qc import checks, lines


def test_median3_finds_spikes_but_not_steep_flanks():
    x = np.arange(400) * 1.0
    signal = 200 * (1 + np.tanh((x - 200) / 3.0))  # steep step of 400 nT
    rng = np.random.default_rng(0)
    v = signal + rng.normal(0, 0.2, x.size)
    spikes = [50, 120, 300]
    v[spikes] += [30, -25, 40]
    fl, _, sig = checks.median3_spike_flags(v)
    assert set(np.nonzero(fl)[0]) == set(spikes)
    assert sig["0"] == pytest.approx(0.2, rel=0.25)
    hf, _ = checks.hampel_flags(v, window=11, n_sigma=4)
    assert hf.sum() > fl.sum()  # Hampel also flags the steep flank


def test_fourth_difference_noise_estimate():
    rng = np.random.default_rng(1)
    v = 50 * np.sin(np.arange(5000) / 200.0) + rng.normal(0, 0.5, 5000)
    est = checks.fourth_difference_noise(v)
    assert est["all"] == pytest.approx(0.5, rel=0.05)


def test_duplicates_spacing_sampling_speed():
    x = np.array([0, 1, 2, 2, 3, 10, 11.0])
    y = np.zeros(7)
    assert list(checks.duplicate_position_flags(x, y)) == [0, 0, 0, 1, 0, 0, 0]
    gap, zero, _ = checks.spacing_flags(x, y, None, gap_factor=3)
    assert gap[5] and zero[3]
    t = pd.to_datetime(["2024-01-01 00:00:00", "2024-01-01 00:00:01", "2024-01-01 00:00:02",
                        "2024-01-01 00:00:02", "2024-01-01 00:00:05", "2024-01-01 00:00:06",
                        "2024-01-01 00:00:07"])
    rev, irr, _ = checks.sampling_flags(t)
    assert rev[3] and irr[4]
    sp, speed = checks.speed_flags(x, y, t, None, max_speed=2.0)
    assert sp[5] and speed[5] == pytest.approx(7.0)


def test_identify_and_classify_lines():
    seg = []
    for k in range(4):
        yy = np.arange(0, 500, 5.0)
        if k % 2:
            yy = yy[::-1]
        seg.append(np.column_stack([np.full(yy.size, 100.0 * k), yy]))
        if k < 3:  # turn
            seg.append(np.column_stack([np.linspace(100 * k + 10, 100 * k + 90, 4),
                                        np.full(4, 505.0 if k % 2 == 0 else -5.0)]))
    pts = np.vstack(seg)
    lab = lines.identify_lines(pts[:, 0], pts[:, 1], min_points=10)
    assert len(set(lab) - {-1}) == 4
    on_line = lab >= 0  # -1 = turns (unassigned)
    px, py, pl = pts[on_line, 0], pts[on_line, 1], lab[on_line]
    types = lines.classify_lines(px, py, pl)
    assert all(v == "line" for v in types.values())
    assert lines.estimate_line_spacing(px, py, pl, types) == pytest.approx(100.0, rel=0.01)


def test_run_qc_on_example(example_dir):
    import json
    from magsurvey.io import ImportSpec, read_table

    ds, _ = read_table(ImportSpec(
        path=str(example_dir / "ground_survey_raw.csv"),
        roles=dict(x="Easting", y="Northing", field="TMI_nT", time="Time", line="Line", station="Station"),
        crs="EPSG:32633", field_kind="total_field", time_zone="Europe/Vienna", date_column="Date",
        time_kind="time_of_day"))
    res = checks.run_qc(ds, checks.QCParameters(max_speed=3.0))
    params = json.loads((example_dir / "ground_example_parameters.json").read_text())
    # map spike rows (row order of the generated layout) to (line, station)
    truth = pd.read_csv(example_dir / "ground_survey_truth.csv")
    spike_keys = {(int(truth.Line[i]), int(truth.Station[i])) for i in params["spike_rows"]}
    flagged = ds.data.loc[res.flags["qc_spike"].to_numpy(), ["Line", "Station"]]
    flagged_keys = set(map(tuple, flagged.to_numpy().tolist()))
    assert spike_keys <= flagged_keys  # every planted spike found
    assert len(flagged_keys - spike_keys) <= 15  # few false alarms (16 flags in development)
    assert res.summary["flag_counts"]["qc_irregular_sampling"] == 3  # the 3 removed records
    assert "outlier" in res.summary["checks_skipped"]
