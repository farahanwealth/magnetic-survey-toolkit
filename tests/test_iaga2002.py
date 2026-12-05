"""IAGA-2002 observatory import and its use as a diurnal base station.

The files are synthetic, laid out exactly like the USGS/INTERMAGNET files the
reader was developed against (labels from column 2, values from column 25, '|'
in column 70, comment records, a seven-column data header).
"""

import numpy as np
import pandas as pd
import pytest
from scipy.integrate import quad

from magsurvey.core.dataset import ColumnRoles, Corrections, DatasetMeta, FieldKind, SurveyDataset
from magsurvey.core.errors import ImportFormatError, MetadataError
from magsurvey.core.operations import run_operation
from magsurvey.io.iaga2002 import looks_like_iaga2002, parse_iaga2002, read_iaga2002, vector_total_field
from magsurvey.project import Project

START = pd.Timestamp("2024-03-01 00:00")


def hdr(label: str, value: str) -> str:
    return (" " + label.ljust(23) + value).ljust(69) + "|"


def iaga_text(values: dict[str, np.ndarray], *, start=START, code="TST", data_type="variation",
              lat="40.137", lon="254.763", step_min=1, times: list[str] | None = None) -> str:
    """An IAGA-2002 file with the given element columns (4 of them), one record per minute."""
    elements = "".join(values)
    assert len(elements) == 4
    n = len(next(iter(values.values())))
    lines = [hdr("Format", "IAGA-2002"), hdr("Source of Data", "Synthetic test data"),
             hdr("Station Name", "Test Station"), hdr("IAGA CODE", code), hdr("Geodetic Latitude", lat),
             hdr("Geodetic Longitude", lon), hdr("Elevation", "1682"), hdr("Reported", elements),
             hdr("Sensor Orientation", "HDZF"), hdr("Digital Sampling", "0.01 second"),
             hdr("Data Interval Type", "1-minute"), hdr("Data Type", data_type),
             " # Synthetic values for the test suite.".ljust(69) + "|",
             ("DATE       TIME         DOY  " + "".join(f"   {code}{e}   " for e in elements)).ljust(69) + "|"]
    for i in range(n):
        t = start + pd.Timedelta(minutes=i * step_min)
        tt = times[i] if times else f"{t:%H:%M:%S}.000"
        lines.append(f"{t:%Y-%m-%d} {tt} {t.day_of_year:03d}   "
                     + "".join(f"{values[e][i]:10.2f}" for e in elements))
    return "\n".join(lines) + "\n"


def xyz(n):
    i = np.arange(n, dtype=float)
    x = 20000.0 + 3.0 * np.sin(i / 7.0)
    y = 4000.0 + 0.5 * i
    z = 46000.0 - 2.0 * np.cos(i / 5.0)
    return x, y, z


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="latin-1")
    return p


def test_layout_and_scalar_f(tmp_path):
    x, y, z = xyz(30)
    f = 50000.0 + 0.1 * np.arange(30)
    p = write(tmp_path, "tst20240301vmin.min", iaga_text({"X": x, "Y": y, "Z": z, "F": f}))
    assert looks_like_iaga2002(p)
    parsed = parse_iaga2002(p.read_text())
    assert parsed.header["IAGA CODE"] == "TST" and parsed.header["DATA TYPE"] == "variation"
    assert parsed.columns == ["TSTX", "TSTY", "TSTZ", "TSTF"] and parsed.elements == ["X", "Y", "Z", "F"]
    assert parsed.comments == ["Synthetic values for the test suite."]

    ds, rep = read_iaga2002(p)
    assert ds.roles.time == "time_utc" and ds.roles.field == "F_nT"
    np.testing.assert_allclose(ds.field_values(), f, atol=1e-9)
    np.testing.assert_allclose(ds.data["TSTX"].to_numpy(float), np.round(x, 2), atol=1e-9)  # originals kept
    t = ds.data["time_utc"]
    assert str(t.dt.tz) == "UTC" and t.iloc[0] == pd.Timestamp("2024-03-01 00:00", tz="UTC")
    assert t.iloc[-1] == pd.Timestamp("2024-03-01 00:29", tz="UTC")
    assert ds.meta.field_kind == FieldKind.TOTAL_FIELD and ds.meta.time_zone == "UTC"
    assert rep.data_type == "variation" and rep.f_source.startswith("scalar F") and rep.n_records == 30
    assert any("Times read as UTC" in n and "INTERMAGNET" in n for n in rep.notes)
    assert any("Variation data" in n for n in rep.notes)
    sv = ds.meta.survey
    assert sv["observatory_code"] == "TST" and sv["station_crs"] == "EPSG:4326"
    assert sv["station_longitude"] == pytest.approx(-105.237) and sv["station_longitude_as_given"] == 254.763
    assert sv["station_latitude"] == 40.137 and sv["station_elevation_m"] == 1682.0
    assert ds.meta.extra["iaga_comments"] == ["Synthetic values for the test suite."]
    assert len(ds.meta.extra["source_sha256"]) == 64


def test_missing_and_not_observed_values(tmp_path):
    x, y, z = xyz(10)
    f = np.full(10, 50000.0)
    f[2] = 99999.0
    f[[5, 6]] = 88888.0
    x[0] = 99999.0
    ds, rep = read_iaga2002(write(tmp_path, "a.min", iaga_text({"X": x, "Y": y, "Z": z, "F": f})))
    assert np.isnan(ds.field_values()[[2, 5, 6]]).all() and np.isfinite(ds.field_values()).sum() == 7
    assert np.isnan(ds.data["TSTX"].iloc[0])
    assert rep.missing_by_element == {"X": 1, "Y": 0, "Z": 0, "F": 1}
    assert rep.not_observed_by_element == {"X": 0, "Y": 0, "Z": 0, "F": 2}
    assert any("Element F: 1 missing value(s) (99999)" in n for n in rep.notes)
    assert any("Element F: 2 'not observed' value(s) (88888)" in n for n in rep.notes)


def test_scalar_f_recovered_from_g(tmp_path):
    x, y, z = xyz(10)
    fs = 50000.0 + np.arange(10.0)  # the scalar field
    fv = np.sqrt(x ** 2 + y ** 2 + z ** 2)
    g = np.round(fv, 2) - fs  # G = F(v) - F(s), written with 2 decimals like the components
    ds, rep = read_iaga2002(write(tmp_path, "g.min", iaga_text({"X": x, "Y": y, "Z": z, "G": g},
                                                                 data_type="definitive")))
    np.testing.assert_allclose(ds.field_values(), fs, atol=0.011)  # rounding of X, Y, Z and G to 0.01 nT
    assert rep.f_source == "scalar F recovered from G" and not rep.warnings
    _, rep_v = read_iaga2002(write(tmp_path, "gv.min", iaga_text({"X": x, "Y": y, "Z": z, "G": g})))
    assert any("not absolute" in w for w in rep_v.warnings)


def test_vector_f_rules(tmp_path):
    x, y, z = xyz(10)
    nof = np.full(10, 99999.0)
    var = write(tmp_path, "v.min", iaga_text({"X": x, "Y": y, "Z": z, "F": nof}))
    with pytest.raises(MetadataError, match="VARIATION"):  # never silently from variation components
        read_iaga2002(var)
    with pytest.raises(MetadataError, match="no usable scalar F"):
        read_iaga2002(var, f_source="scalar")
    ds, rep = read_iaga2002(var, f_source="vector")
    assert ds.meta.field_kind == FieldKind.UNKNOWN and any("VARIATION vector" in w for w in rep.warnings)
    np.testing.assert_allclose(ds.field_values(), np.sqrt(np.round(x, 2) ** 2 + np.round(y, 2) ** 2
                                                          + np.round(z, 2) ** 2), atol=1e-9)
    ds, rep = read_iaga2002(write(tmp_path, "q.min", iaga_text({"X": x, "Y": y, "Z": z, "F": nof},
                                                                 data_type="quasi-definitive")))
    assert ds.meta.field_kind == FieldKind.TOTAL_FIELD and rep.f_source == "vector F = sqrt(X^2 + Y^2 + Z^2)"


def test_vector_total_field_formulas():
    h, z = np.array([20000.0]), np.array([46000.0])
    f, formula = vector_total_field({"H": h, "Z": z})
    assert formula == "sqrt(H^2 + Z^2)" and f[0] == pytest.approx(np.hypot(20000.0, 46000.0))
    f, formula = vector_total_field({"H": h, "I": np.array([3600.0])})  # I = 60 degrees, in minutes of arc
    assert formula == "H / cos(I)" and f[0] == pytest.approx(40000.0)
    assert vector_total_field({"D": h, "F": z}) == (None, "")


def test_hour_24_and_time_zone(tmp_path):
    x, y, z = xyz(3)
    f = np.full(3, 50000.0)
    text = iaga_text({"X": x, "Y": y, "Z": z, "F": f}, start=pd.Timestamp("2024-03-01 23:58"),
                     times=["23:58:00.000", "23:59:00.000", "24:00:00.000"])
    text = text.replace("2024-03-02 24:00:00.000 062", "2024-03-01 24:00:00.000 061")  # end of the 1st, as written
    assert "2024-03-01 24:00:00.000" in text
    p = write(tmp_path, "h24.min", text)
    ds, _ = read_iaga2002(p)
    assert ds.data["time_utc"].iloc[-1] == pd.Timestamp("2024-03-02 00:00", tz="UTC")
    ds, rep = read_iaga2002(p, time_zone="Etc/GMT-1")  # a station logging UTC+1
    assert ds.data["time_utc"].iloc[0] == pd.Timestamp("2024-03-01 22:58", tz="UTC")
    assert any("Etc/GMT-1" in n for n in rep.notes)
    with pytest.raises(MetadataError):
        read_iaga2002(p, time_zone="Mars/Olympus_Mons")


def test_several_files_are_sorted_and_checked(tmp_path):
    x, y, z = xyz(5)
    f = 50000.0 + np.arange(5.0)
    day2 = write(tmp_path, "d2.min", iaga_text({"X": x, "Y": y, "Z": z, "F": f}, start=pd.Timestamp("2024-03-02")))
    day1 = write(tmp_path, "d1.min", iaga_text({"X": x, "Y": y, "Z": z, "F": f}, start=pd.Timestamp("2024-03-01")))
    ds, rep = read_iaga2002([day2, day1])
    t = ds.data["time_utc"]
    assert t.is_monotonic_increasing and len(ds.data) == 10
    assert ds.data["_source_file"].tolist() == ["d1.min"] * 5 + ["d2.min"] * 5
    assert any("sorted by time" in n for n in rep.notes) and not rep.warnings
    _, rep = read_iaga2002([day1, day1])
    assert any("repeat a time" in w for w in rep.warnings)
    other = write(tmp_path, "o.min", iaga_text({"X": x, "Y": y, "Z": z, "F": f}, code="ABC"))
    with pytest.raises(ImportFormatError, match="one station at a time"):
        read_iaga2002([day1, other])
    hdzf = write(tmp_path, "e.min", iaga_text({"H": x, "D": y, "Z": z, "F": f}))
    with pytest.raises(ImportFormatError, match="same elements"):
        read_iaga2002([day1, hdzf])


def test_refusals(tmp_path):
    x, y, z = xyz(5)
    empty = np.full(5, 99999.0)
    allmiss = write(tmp_path, "def.min", iaga_text({"X": empty, "Y": empty, "Z": empty, "F": empty},
                                                    data_type="definitive"))
    with pytest.raises(ImportFormatError, match="no valid total-field values"):
        read_iaga2002(allmiss)
    text = iaga_text({"X": x, "Y": y, "Z": z, "F": x}).replace("IAGA-2002", "IAGA-1993", 1)
    wrong = write(tmp_path, "w.min", text)
    assert not looks_like_iaga2002(wrong)
    with pytest.raises(ImportFormatError, match="not IAGA-2002"):
        read_iaga2002(wrong)
    with pytest.raises(ImportFormatError, match="File not found"):
        read_iaga2002(tmp_path / "missing.min")


def meridian_arc_m(lat1, lat2):
    """WGS 84 meridian arc between two latitudes, integrated independently of pyproj."""
    a, f = 6378137.0, 1 / 298.257223563
    e2 = f * (2 - f)
    m = lambda p: a * (1 - e2) / (1 - e2 * np.sin(p) ** 2) ** 1.5  # noqa: E731 - radius of curvature
    return quad(m, np.radians(lat1), np.radians(lat2), epsabs=1e-9)[0]


def test_observatory_base_in_a_project_and_the_reported_distance(tmp_path):
    n = 60
    x, y, z = xyz(n)
    rng = np.random.default_rng(1)
    base_f = 50000.0 + np.cumsum(rng.normal(0, 0.8, n))  # a minute-sampled variation
    p1 = write(tmp_path, "a.min", iaga_text({"X": x[:30], "Y": y[:30], "Z": z[:30], "F": base_f[:30]}))
    p2 = write(tmp_path, "b.min", iaga_text({"X": x[30:], "Y": y[30:], "Z": z[30:], "F": base_f[30:]},
                                            start=START + pd.Timedelta(minutes=30)))
    proj = Project.create(tmp_path / "p", "IAGA")
    base = proj.import_iaga2002([p1, p2]).output
    assert sorted(f.name for f in (proj.root / "raw").iterdir()) == ["a.min", "b.min"]
    assert len(base.data) == n and base.meta.provenance.operation == "io.import_iaga2002"

    # A survey 1 degree of latitude north of the observatory, sampled on the base's minutes.
    t = pd.date_range(START, periods=40, freq="1min", tz="UTC") + pd.Timedelta(minutes=10)
    anomaly = 25.0 * np.sin(np.arange(40) / 6.0)
    obs = 48000.0 + anomaly + (np.round(base_f[10:50], 2) - 50000.0)  # the file holds F to 0.01 nT
    df = pd.DataFrame({"t": t, "f": obs, "lon": -105.237, "lat": 41.137})
    survey = SurveyDataset(df, ColumnRoles(time="t", field="f", lon="lon", lat="lat"),
                           DatasetMeta(name="s", field_kind=FieldKind.TOTAL_FIELD, crs="EPSG:4326", xy_unit="degree",
                                       time_zone="UTC"))
    sid = proj.add_external(survey)
    res = proj.run("corrections.diurnal", {"survey": sid, "base": base.id},
                   {"datum": "value", "datum_value": 50000.0})
    np.testing.assert_allclose(res.output.field_values(), 48000.0 + anomaly, atol=1e-6)
    assert res.report["base_station"] == "TST"
    assert res.report["base_distance_km"] == pytest.approx(meridian_arc_m(40.137, 41.137) / 1000.0, abs=1e-6)
    assert Corrections.DIURNAL in res.output.meta.corrections

    # the import replays from the recipe, with the files supplied again
    recipe = proj.export_recipe([base.id])
    q = Project.create(tmp_path / "q", "replay")
    out = q.replay(recipe, raw_file_map={"raw/a.min": str(p1), "raw/b.min": str(p2)})
    assert out["all_identical"], out["checks"]


def test_import_operation_reads_semicolon_separated_paths(tmp_path):
    x, y, z = xyz(4)
    f = np.full(4, 50000.0)
    write(tmp_path, "a.min", iaga_text({"X": x, "Y": y, "Z": z, "F": f}))
    write(tmp_path, "b.min", iaga_text({"X": x, "Y": y, "Z": z, "F": f}, start=pd.Timestamp("2024-03-02")))
    res = run_operation("io.import_iaga2002", {}, {"path": "a.min; b.min"}, base_dir=str(tmp_path))
    assert len(res.output.data) == 8 and res.report["station"] == "TST"
