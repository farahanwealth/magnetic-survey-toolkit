"""Automatic column-role suggestion, no-data detection and geographic lattices —
including the header and value conventions of real public datasets."""

import numpy as np
import pandas as pd
import pytest

from magsurvey.io import ImportSpec, read_table, sniff_text
from magsurvey.io.sniff import explain_roles
from magsurvey.io.tabular import repeated_extreme

# (header, a typical data row, expected roles)
CASES = [
    # EMAG2v3 extract (Mendeley vyjc972kzb): units in brackets, digits in names, index columns
    ("LAT(DEG) LON(DEG) MAG4(nT) MAG_SEA LON-I LAT-I CODE ERR",
     "2.71667 4.28333 17.423 16.841 82 2572 104 100",
     {"lat": "LAT(DEG)", "lon": "LON(DEG)", "field": "MAG4(nT)"}),
    # grid exported as XYZ (Mendeley g7g6rrjw9j)
    ("X,Y,Z", "260800,774300,-5.6730", {"x": "X", "y": "Y", "field": "Z"}),
    # units in square brackets and spaces
    ("Easting [m],Northing [m],TMI [nT],Elevation [m],Time,Line",
     "500100.5,8000200.1,48231.7,312.0,10:15:02,1010",
     {"x": "Easting [m]", "y": "Northing [m]", "field": "TMI [nT]", "elevation": "Elevation [m]",
      "time": "Time", "line": "Line"}),
    # common ground-survey export with corrected-field naming
    ("Station,UTM_E,UTM_N,Mag_Corr,GPS_Time",
     "12,612000,1050000,33120.4,08:30:00",
     {"station": "Station", "x": "UTM_E", "y": "UTM_N", "field": "Mag_Corr", "time": "GPS_Time"}),
    # lower-case geographic with long names
    ("longitude,latitude,total_field_nT,altitude_m",
     "7.45,9.05,33210.2,512",
     {"lon": "longitude", "lat": "latitude", "field": "total_field_nT", "elevation": "altitude_m"}),
    # no header: roles from values (projected coordinates + absolute total field)
    ("", "612000.0 1050000.0 33120.40", {"x": "col1", "y": "col2", "field": "col3"}),
]


@pytest.mark.parametrize("header,row,expected", CASES)
def test_role_suggestion(header, row, expected):
    text = (header + "\n" if header else "") + "\n".join([row] * 20)
    s = sniff_text(text)
    for role, col in expected.items():
        assert s.suggested_roles.get(role) == col, (role, s.suggested_roles)
    assert any("Suggested roles" in n for n in s.notes)


def test_index_and_error_columns_are_not_coordinates_or_field():
    cols = ["LON-I", "LAT-I", "MAG_ERR", "IGRF", "TMI"]
    sample = pd.DataFrame([["82", "2572", "1.5", "33000", "12.3"]] * 10, columns=cols)
    roles, reasons, alt = explain_roles(cols, sample)
    assert "lon" not in roles and "lat" not in roles  # index values out of range / index words
    assert roles["field"] == "TMI"
    assert "MAG_ERR" not in alt and "IGRF" not in alt


def test_alternative_magnetic_columns_are_listed():
    s = sniff_text("LAT(DEG) LON(DEG) MAG4(nT) MAG_SEA\n" + "\n".join(["2.7 4.3 17.4 16.8"] * 10))
    assert s.suggested_roles["field"] == "MAG4(nT)"
    assert any("'MAG_SEA'" in n and "Other columns" in n for n in s.notes)


def test_repeated_extreme_value_is_detected_as_nodata():
    rng = np.random.default_rng(0)
    v = rng.normal(20, 60, 10000)
    v[rng.choice(10000, 600, replace=False)] = 500.0  # like EMAG2 extracts
    assert repeated_extreme(v) == (500.0, 600)
    assert repeated_extreme(rng.normal(0, 1, 10000)) is None  # continuous data: nothing
    assert repeated_extreme(np.repeat([19, 104, 888, 999], 50)) is None  # codes are ignored
    # coordinates: a straight line at the edge of the survey is not a no-data marker, a far value is
    y = np.concatenate([np.full(500, 5180000.0), rng.uniform(5180000.0, 5188000.0, 20000)])
    assert repeated_extreme(y) == (5180000.0, 500)  # (as a field value it would be suspicious)
    assert repeated_extreme(y, isolated=True) is None
    y[:500] = 0.0
    assert repeated_extreme(y, isolated=True) == (0.0, 500)


def write_emag_like(path, n_lon=60, n_lat=40, n_bad=150):
    lon = np.round(4.28333 + np.arange(n_lon) / 30.0, 5)  # printed with 5 decimals
    lat = np.round(2.71667 + np.arange(n_lat) / 30.0, 5)
    LON, LAT = np.meshgrid(lon, lat)
    mag = 30 * np.sin(LON) * np.cos(LAT)
    mag.ravel()[np.random.default_rng(1).choice(mag.size, n_bad, replace=False)] = 500.0
    df = pd.DataFrame({"LAT(DEG)": LAT.ravel(), "LON(DEG)": LON.ravel(), "MAG4(nT)": np.round(mag.ravel(), 3)})
    path.write_text("  LAT(DEG)  LON(DEG)  MAG4(nT)\n" + df.to_string(header=False, index=False,
                                                                    float_format="%.5f") + "\n")
    return df


def test_numeric_nodata_matches_formatted_values(tmp_path):
    p = tmp_path / "emag.txt"
    write_emag_like(p)
    roles = {"lat": "LAT(DEG)", "lon": "LON(DEG)", "field": "MAG4(nT)"}
    _, rep = read_table(ImportSpec(path=str(p), roles=roles, field_kind="anomaly"))
    assert rep.possible_sentinels["MAG4(nT)"] == {"500.0": 150}  # reported, not converted
    ds, rep = read_table(ImportSpec(path=str(p), roles=roles, field_kind="anomaly", nodata_values=["500"]))
    assert np.isnan(ds.field_values()).sum() == 150  # '500' matches '500.00000'
    assert np.nanmax(ds.field_values()) < 40


def test_geographic_lattice_note_with_rounded_coordinates(tmp_path):
    p = tmp_path / "emag.txt"
    write_emag_like(p)
    _, rep = read_table(ImportSpec(path=str(p), roles={"lat": "LAT(DEG)", "lon": "LON(DEG)", "field": "MAG4(nT)"},
                                   field_kind="anomaly", nodata_values=["500"]))
    note = next(n for n in rep.notes if "longitude/latitude lattice" in n)
    assert "60 x 40 nodes" in note and "3.71 km" in note
    assert not any("No coordinate reference system" in w for w in rep.warnings)


def test_euler_survives_grids_with_gaps():
    from magsurvey.interpretation.euler import euler_deconvolution
    from magsurvey.modelling import InducingField, Magnetization, Sphere, synthetic_grid

    g = synthetic_grid([Sphere(east=1000, north=1000, depth=150, radius=40, magnetization=Magnetization(0.05))],
                       InducingField(50000, 60, 0), x0=0, y0=0, nx=101, ny=101, dx=20).values.copy()
    g[::7, 30] = np.nan  # isolated holes: d/dy is NaN where d/dx is not
    g[40:45, 60:63] = np.nan
    df, info = euler_deconvolution(g, 0, 0, 20, 20, structural_index=3, window=10)
    assert info["windows_solved"] > 0 and len(df) > 0
