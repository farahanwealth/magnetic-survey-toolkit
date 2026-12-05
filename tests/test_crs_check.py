"""x/y against longitude/latitude in the same file (io.crs.xy_lonlat_check).

The cases come from real files: two ASEG-GDF2 example sets whose PROJ record names
the wrong CRS (a wrong zone; a wrong zone and datum), and the USGS Santa Fe East
line data, whose x/y are NAD27 and whose longitude/latitude are WGS 84.
"""

import numpy as np
import pandas as pd
import pytest
from pyproj import Transformer

from magsurvey.io.crs import XY_LONLAT_AGREE_M, XY_LONLAT_WRONG_M, parse_crs, xy_lonlat_check
from magsurvey.io.tabular import ImportSpec, read_table


def points(code="EPSG:28356", lon0=153.0, lat0=-29.43, n=200):
    """Random points near (lon0, lat0) and their x/y in ``code`` (lon/lat in its own datum)."""
    rng = np.random.default_rng(0)
    lon = lon0 + rng.uniform(-0.05, 0.05, n)
    lat = lat0 + rng.uniform(-0.05, 0.05, n)
    crs = parse_crs(code)
    x, y = Transformer.from_crs(crs.geodetic_crs, crs, always_xy=True).transform(lon, lat)
    return np.asarray(x), np.asarray(y), lon, lat


def test_matching_columns_agree():
    x, y, lon, lat = points()
    c = xy_lonlat_check(x, y, lon, lat, parse_crs("EPSG:28356"))
    assert c["verdict"] == "agree" and c["median_m"] < 1e-3 and c["candidates"] == []
    assert c["n"] == 200 and "agree" in c["message"]


def test_a_wrong_zone_is_caught_and_the_zone_that_fits_is_named_declared_datum_first():
    x, y, lon, lat = points()  # GDA94 / MGA zone 56, declared as zone 55
    c = xy_lonlat_check(x, y, lon, lat, parse_crs("EPSG:28355"))
    assert c["verdict"] == "wrong" and c["median_m"] > 500_000
    first = c["candidates"][0]
    assert first["crs"] == "EPSG:28356" and first["median_m"] < 1e-3
    assert "do not match" in c["message"] and "They match in EPSG:28356" in c["message"]
    # the same zone on other datums with (nearly) the same ellipsoid fits too, and is listed after it
    assert {"EPSG:7856", "EPSG:32756"} <= {k["crs"] for k in c["candidates"]}


def test_a_wrong_zone_and_datum_is_caught():
    # As in the Gondwana example: x/y in AGD66 / AMG zone 54, the PROJ record says GDA94 / MGA zone 55.
    x, y, lon, lat = points("EPSG:20254", lon0=142.0, lat0=-30.0)
    c = xy_lonlat_check(x, y, lon, lat, parse_crs("EPSG:28355"))
    codes = [k["crs"] for k in c["candidates"]]
    assert c["verdict"] == "wrong" and codes[:2] == ["EPSG:20254", "EPSG:20354"]
    # MGA zone 54 is the right zone on another ellipsoid: about 10 m off, so it is not offered
    assert "EPSG:28354" not in codes


def test_the_wrong_hemisphere_is_caught():
    x, y, lon, lat = points("EPSG:32756")
    c = xy_lonlat_check(x, y, lon, lat, parse_crs("EPSG:32656"))  # WGS 84 / UTM zone 56N
    assert c["verdict"] == "wrong" and c["candidates"][0]["crs"] == "EPSG:32756"


def test_a_datum_difference_is_reported_as_such():
    x, y, lon, lat = points()
    c = xy_lonlat_check(x, y, lon, lat + 0.0005, parse_crs("EPSG:28356"))  # about 55 m north
    assert c["verdict"] == "datum" and 50 < c["median_m"] < 60 < XY_LONLAT_WRONG_M
    assert c["candidates"] == [] and "different datums" in c["message"]


def test_rounded_longitude_latitude_widen_the_tolerance():
    x, y, lon, lat = points()
    c = xy_lonlat_check(x, y, np.round(lon, 3), np.round(lat, 3), parse_crs("EPSG:28356"))
    assert c["lonlat_step_deg"] == pytest.approx(1e-3)
    assert c["tolerance_m"] == pytest.approx(XY_LONLAT_AGREE_M + 111.32)
    assert c["median_m"] > XY_LONLAT_AGREE_M and c["verdict"] == "agree"
    assert "rounded to 0.001°" in c["message"]


def test_when_the_check_is_not_run():
    x, y, lon, lat = points()
    assert xy_lonlat_check(x, y, lon, lat, None) is None
    assert xy_lonlat_check(x, y, lon, lat, parse_crs("EPSG:4326")) is None
    assert xy_lonlat_check(x[:2], y[:2], lon[:2], lat[:2], parse_crs("EPSG:28356")) is None
    lon0, lat0 = lon.copy(), lat.copy()
    lon0[:150], lat0[:150] = 0.0, 0.0  # missing GPS fixes are left out
    c = xy_lonlat_check(x, y, lon0, lat0, parse_crs("EPSG:28356"))
    assert c["n"] == 50 and c["verdict"] == "agree"


def test_the_import_reports_the_check(tmp_path):
    x, y, lon, lat = points()
    path = tmp_path / "s.csv"
    pd.DataFrame({"x": x, "y": y, "lon": lon, "lat": lat, "tmi": 50.0}).to_csv(path, index=False)
    roles = {"x": "x", "y": "y", "lon": "lon", "lat": "lat", "field": "tmi"}

    _, rep = read_table(ImportSpec(path=str(path), roles=roles, crs="EPSG:28355", field_kind="anomaly"))
    assert rep.crs_check["verdict"] == "wrong"
    assert any("do not match" in w and "EPSG:28356" in w for w in rep.warnings)
    assert any("do not match" in c for c in rep.declaration_conflicts)  # the dialog asks before importing

    shifted = tmp_path / "d.csv"
    pd.DataFrame({"x": x, "y": y, "lon": lon, "lat": lat + 0.0005, "tmi": 50.0}).to_csv(shifted, index=False)
    _, rep = read_table(ImportSpec(path=str(shifted), roles=roles, crs="EPSG:28356", field_kind="anomaly"))
    assert rep.crs_check["verdict"] == "datum" and any("different datums" in w for w in rep.warnings)
    assert rep.declaration_conflicts == []  # both pairs may be right, each in its own datum

    _, rep = read_table(ImportSpec(path=str(path), roles=roles, crs="EPSG:28356", field_kind="anomaly"))
    assert rep.crs_check["verdict"] == "agree" and any(n.startswith("x/y agree") for n in rep.notes)
    assert not any("longitude/latitude columns" in w for w in rep.warnings)

    no_lonlat = {"x": "x", "y": "y", "field": "tmi"}
    _, rep = read_table(ImportSpec(path=str(path), roles=no_lonlat, crs="EPSG:28356", field_kind="anomaly"))
    assert rep.crs_check is None


def test_a_steady_offset_within_the_tolerance_is_explained_by_a_datum():
    # As in Geoscience Australia's Yathong survey: x/y in GDA2020 / MGA zone 55, longitude/latitude in GDA94.
    rng = np.random.default_rng(1)
    lon = 145.3 + rng.uniform(-0.3, 0.3, 300)
    lat = -32.4 + rng.uniform(-0.3, 0.3, 300)
    x, y = Transformer.from_crs("EPSG:4283", "EPSG:7855", always_xy=True).transform(lon, lat)
    c = xy_lonlat_check(x, y, lon, lat, parse_crs("EPSG:7855"))
    assert c["verdict"] == "agree" and 1.4 < c["median_m"] < 1.8
    assert "the two pairs are on different datums" in c["message"]
    first = c["datum_candidates"][0]
    assert first["crs"] == "EPSG:4283" and first["median_m"] < 0.05 and "GDA94 to GDA2020" in first["transformation"]
    # declared with GDA94 for the x/y, the x/y CRS that fits is named instead
    c = xy_lonlat_check(x, y, lon, lat, parse_crs("EPSG:28355"))
    assert c["datum_candidates"] == [] and c["xy_crs_candidates"][0]["crs"] == "EPSG:7855"
    assert "if the x/y are in EPSG:7855" in c["message"]
    # the same offset in longitude/latitude rounded to 0.00001° (about 1 m) is not claimed
    c = xy_lonlat_check(x, y, np.round(lon, 5), np.round(lat, 5), parse_crs("EPSG:7855"))
    assert c["verdict"] == "agree" and "different datums" not in c["message"] and c["datum_candidates"] == []
    # consistent pairs get no remark
    x2, y2, lon2, lat2 = points("EPSG:7855", lon0=145.3, lat0=-32.4)
    c = xy_lonlat_check(x2, y2, lon2, lat2, parse_crs("EPSG:7855"))
    assert "different datums" not in c["message"] and c["datum_candidates"] == []


def test_a_datum_verdict_names_the_datum_that_explains_it():
    # As in the USGS Santa Fe East line data: x/y in NAD27 / UTM zone 13N, longitude/latitude in WGS 84.
    rng = np.random.default_rng(2)
    lon = -105.9 + rng.uniform(-0.1, 0.1, 300)
    lat = 35.6 + rng.uniform(-0.1, 0.1, 300)
    x, y = Transformer.from_crs("EPSG:4326", "EPSG:26713", always_xy=True).transform(lon, lat)
    c = xy_lonlat_check(x, y, lon, lat, parse_crs("EPSG:26713"))
    assert c["verdict"] == "datum" and 20 < c["median_m"] < 200
    assert "EPSG:4326" in [d["crs"] for d in c["datum_candidates"]]
    assert "match the x/y" in c["message"] and "unavailable" not in c["message"]
