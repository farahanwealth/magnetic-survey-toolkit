"""Import/export: sniffing, malformed records, units, times, CRS, round trips."""

import json

import numpy as np
import pandas as pd
import pytest

from conftest import needs_pyogrio, needs_rasterio
from magsurvey.core.dataset import DatasetMeta, FieldKind, GridDataset
from magsurvey.core.errors import ImportFormatError, MetadataError
from magsurvey.io import ImportSpec, parse_times, read_table, sniff_text, write_csv, write_xyz
from magsurvey.io.grids import load_grid_npz, read_raster, save_grid_npz, write_raster


@pytest.mark.parametrize("delim,name", [(",", "comma"), (";", "semicolon"), ("\t", "tab"), ("whitespace", "whitespace")])
def test_sniff_delimiters_and_header(delim, name):
    sep = "   " if delim == "whitespace" else delim
    rows = ["X" + sep + "Y" + sep + "MAG"] + [f"{i}{sep}{2 * i}{sep}{50000 + i}.5" for i in range(20)]
    s = sniff_text("\n".join(rows))
    assert s.delimiter_name == name
    assert s.columns == ["X", "Y", "MAG"]
    assert s.header_line == 1
    assert s.suggested_roles == {"x": "X", "y": "Y", "field": "MAG"}


def test_sniff_xyz_header_on_comment_line_and_tags():
    text = "/ survey\n/ X Y Z MAG\nLine 10\n1 2 3 4\n5 6 7 8\nTie 900\n1 1 1 1\n"
    s = sniff_text(text)
    assert s.columns == ["X", "Y", "Z", "MAG"]
    assert s.has_line_tags


def test_sniff_no_header():
    s = sniff_text("\n".join(f"{i},{i * 2},{i * 3}" for i in range(10)))
    assert s.header_line is None and s.columns == ["col1", "col2", "col3"]


def test_a_first_record_with_missing_values_is_not_taken_for_a_header(tmp_path):
    """As in the USGS Santa Fe East line data: the first record has '*' for the
    magnetometer channels, so it has fewer numbers than the next record, but it
    is mostly numbers and is data."""
    rows = ["1.00   90.00   413574.21   3986796.39   15:16:58.94   *          *",
            "1.00   90.00   413576.78   3986796.31   15:16:59.00   51057.07   51052.50",
            "1.00   90.00   413580.88   3986796.13   15:16:59.10   51057.08   51052.50"]
    s = sniff_text("\n".join(rows))
    assert s.header_line is None and s.columns == [f"col{j}" for j in range(1, 8)]
    assert s.first_data_line == 1
    # a real header is still found
    assert sniff_text("LINE DIR X Y TIME MAG1 MAG2\n" + "\n".join(rows)).header_line == 1


def test_import_report_leaves_out_sniffer_advice_the_spec_overrode(tmp_path):
    """With the column names and roles given, the sniffer's guesses about the
    header and the roles do not belong in the import report."""
    text = "# survey\n" + "\n".join(f"{i}.0 {2 * i}.0 {50000 + i}.5" for i in range(10))
    path = write(tmp_path, text, "d.xyz")
    assert any("No header row detected" in n for n in sniff_text(text).notes)
    assert any("Suggested roles" in n for n in sniff_text(text).notes)
    roles = {"x": "E", "y": "N", "field": "MAG"}
    _, rep = read_table(ImportSpec(path=path, header_line=None, column_names=["E", "N", "MAG"], roles=roles,
                                   field_kind="total_field", crs="EPSG:32633"))
    assert not any("No header row detected" in n or "Suggested roles" in n for n in rep.notes)
    # without names the generic ones are used, and the report says so
    _, rep = read_table(ImportSpec(path=path, roles={"x": "col1", "y": "col2", "field": "col3"},
                                   field_kind="total_field", crs="EPSG:32633"))
    assert any("No header row detected" in n for n in rep.notes)
    assert not any("Suggested roles" in n for n in rep.notes)


def write(tmp_path, text, name="d.csv"):
    p = tmp_path / name
    p.write_text(text)
    return str(p)


def test_malformed_missing_nonnumeric_sentinel_and_duplicates(tmp_path):
    text = "\n".join([
        "# comment", "E,N,TMI",
        "0,0,100.0", "1,0,101.0", "2,0", "3,0,*", "4,0,abc", "5,0,-9999", "5,0,-9999", "6,0,106.0",
    ])
    ds, rep = read_table(ImportSpec(path=write(tmp_path, text), roles={"x": "E", "y": "N", "field": "TMI"},
                                    field_kind="anomaly"))
    assert rep.n_malformed == 1 and rep.malformed[0]["line"] == 5
    assert rep.missing_by_column["TMI"] == 1  # '*'
    assert rep.non_numeric["TMI"]["count"] == 1 and rep.non_numeric["TMI"]["first_lines"] == [7]
    assert rep.possible_sentinels["TMI"] == {"-9999.0": 2}
    assert rep.duplicate_rows == 1
    f = ds.field_values()
    assert np.isnan(f[2]) and np.isnan(f[3]) and f[4] == -9999  # sentinel reported, NOT converted
    assert list(ds.data["_source_line"]) == [3, 4, 6, 7, 8, 9, 10]
    assert any("coordinate reference" in w for w in rep.warnings)


def test_declared_nodata_values_are_converted(tmp_path):
    text = "E,N,TMI\n0,0,1\n1,0,-9999\n"
    ds, _ = read_table(ImportSpec(path=write(tmp_path, text), roles={"x": "E", "y": "N", "field": "TMI"},
                                  nodata_values=["-9999"], field_kind="anomaly"))
    assert np.isnan(ds.field_values()[1])


def test_unit_conversion_creates_new_column(tmp_path):
    text = "E,N,F\n0,0,48.5\n1,0,48.6\n"
    ds, rep = read_table(ImportSpec(path=write(tmp_path, text), roles={"x": "E", "y": "N", "field": "F"},
                                    field_unit="uT", field_kind="total_field"))
    assert ds.roles.field == "F_nT"
    np.testing.assert_allclose(ds.field_values(), [48500.0, 48600.0])
    np.testing.assert_allclose(ds.data["F"], [48.5, 48.6])  # original kept
    assert "unit_conversion" in ds.meta.corrections


def test_geosoft_xyz_tags_become_lines(tmp_path):
    text = "/ X Y MAG\nLine 10\n0 0 1\n0 1 2\nTie 900\n0 0 5\n1 0 6\n"
    ds, rep = read_table(ImportSpec(path=write(tmp_path, text, "a.xyz"), roles={"x": "X", "y": "Y", "field": "MAG"},
                                    field_kind="anomaly"))
    assert list(ds.line_ids()) == [10, 10, 900, 900]
    assert list(ds.column("line_type")) == ["line", "line", "tie", "tie"]


def test_time_zone_conversion_and_rollover():
    t, notes = parse_times(pd.Series(["23:59:50", "23:59:55", "00:00:00", "00:00:05"]), kind="time_of_day",
                           survey_date="2024-07-10", time_zone="Europe/Vienna")
    assert str(t.iloc[0]) == "2024-07-10 21:59:50+00:00"  # CEST = UTC+2
    assert str(t.iloc[2]) == "2024-07-10 22:00:00+00:00"  # next local day
    assert any("rollover" in n for n in notes)


def test_numeric_time_requires_explicit_kind():
    with pytest.raises(MetadataError):
        parse_times(pd.Series(["3600", "3605"]), kind="auto", survey_date="2024-01-01")
    t, _ = parse_times(pd.Series(["3600", "3605"]), kind="seconds_of_day", survey_date="2024-01-01")
    assert str(t.iloc[1]) == "2024-01-01 01:00:05"


def test_time_of_day_without_date_is_refused():
    with pytest.raises(MetadataError):
        parse_times(pd.Series(["10:00:00"]), kind="time_of_day")


def test_offset_aware_strings_are_kept():
    t, notes = parse_times(pd.Series(["2024-01-01T10:00:00+01:00"]), kind="datetime", time_zone="UTC")
    assert str(t.iloc[0]) == "2024-01-01 09:00:00+00:00"


def test_geographic_looking_xy_warns(tmp_path):
    text = "x,y,f\n7.1,9.2,1\n7.2,9.3,2\n"
    _, rep = read_table(ImportSpec(path=write(tmp_path, text), roles={"x": "x", "y": "y", "field": "f"},
                                   crs="EPSG:32632", field_kind="anomaly"))
    assert any("geographic degrees" in w for w in rep.warnings)


def test_bad_crs_and_missing_file(tmp_path):
    with pytest.raises(ImportFormatError):
        read_table(ImportSpec(path=str(tmp_path / "nope.csv")))
    with pytest.raises(MetadataError):
        read_table(ImportSpec(path=write(tmp_path, "x,y\n1,2\n"), roles={"x": "x", "y": "y"}, crs="EPSG:999999"))


def test_example_ground_file_imports(example_dir):
    ds, rep = read_table(ImportSpec(
        path=str(example_dir / "ground_survey_raw.csv"),
        roles=dict(x="Easting", y="Northing", field="TMI_nT", time="Time", elevation="Elev_m", line="Line"),
        crs="EPSG:32633", field_kind="total_field", time_zone="Europe/Vienna", date_column="Date",
        time_kind="time_of_day"))
    params = json.loads((example_dir / "ground_example_parameters.json").read_text())
    assert rep.n_malformed == 3
    assert rep.missing_by_column["TMI_nT"] == len(params["missing_rows"])
    assert str(ds.column("time")[0]) == "2024-07-10 06:30:00+00:00"
    assert ds.meta.xy_unit == "metre"


def test_csv_and_xyz_roundtrip(tmp_path, example_dir):
    ds, _ = read_table(ImportSpec(path=str(example_dir / "airborne_lines.xyz"),
                                  roles={"x": "X", "y": "Y", "field": "MAG", "elevation": "Z"},
                                  crs="EPSG:32633", field_kind="anomaly"))
    p = write_csv(ds, tmp_path / "out.csv")
    assert json.loads((tmp_path / "out.csv.json").read_text())["field_kind"] == "anomaly"
    back = pd.read_csv(p)
    np.testing.assert_allclose(back["MAG"], ds.field_values())
    px = write_xyz(ds, tmp_path / "out.xyz", columns=["X", "Y", "MAG"])
    ds2, rep2 = read_table(ImportSpec(path=str(px), roles={"x": "X", "y": "Y", "field": "MAG"}, field_kind="anomaly"))
    np.testing.assert_allclose(ds2.field_values(), ds.field_values(), atol=1e-6)
    assert list(map(str, ds2.line_ids()[:1])) == list(map(str, ds.line_ids()[:1]))


def make_grid(crs="EPSG:32633"):
    v = np.arange(20.0).reshape(4, 5)
    v[1, 2] = np.nan
    return GridDataset(v, 500000.0, 5200000.0, 10.0, 10.0,
                       DatasetMeta(name="g", crs=crs, field_kind=FieldKind.ANOMALY, xy_unit="metre", quantity="test"))


def test_npz_roundtrip(tmp_path):
    g = make_grid()
    save_grid_npz(g, tmp_path / "g.npz")
    g2 = load_grid_npz(tmp_path / "g.npz")
    np.testing.assert_array_equal(np.isnan(g.values), np.isnan(g2.values))
    np.testing.assert_allclose(g.values[np.isfinite(g.values)], g2.values[np.isfinite(g2.values)])
    assert g2.meta.id == g.meta.id and (g2.x0, g2.y0, g2.dx) == (g.x0, g.y0, g.dx)


@needs_rasterio
@pytest.mark.parametrize("ext", [".tif", ".asc", ".grd"])
def test_raster_roundtrip_preserves_registration(tmp_path, ext):
    g = make_grid()
    write_raster(g, tmp_path / f"g{ext}")
    g2, notes = read_raster(tmp_path / f"g{ext}", field_kind="anomaly")
    assert (g2.nx, g2.ny) == (g.nx, g.ny)
    assert g2.x0 == pytest.approx(g.x0) and g2.y0 == pytest.approx(g.y0)
    assert g2.dx == pytest.approx(g.dx) and g2.dy == pytest.approx(g.dy)
    np.testing.assert_array_equal(np.isnan(g2.values), np.isnan(g.values))
    np.testing.assert_allclose(g2.values[np.isfinite(g2.values)], g.values[np.isfinite(g.values)])
    # a known node value at a known coordinate
    assert g2.sample([g.x0 + 40.0], [g.y0 + 30.0])[0] == pytest.approx(19.0)
    if ext == ".tif":
        assert g2.meta.field_kind == FieldKind.ANOMALY and g2.meta.crs == "EPSG:32633"


SURFER_BLANK = 1.70141e38


def _surfer6(path, z, x0, y0, dx, dy):
    """Surfer 6 binary grid, written from Golden Software's format description:
    'DSBB', nx, ny (int16), x/y/z limits (float64), then float32 rows from the south."""
    import struct

    ny, nx = z.shape
    head = b"DSBB" + struct.pack("<hh6d", nx, ny, x0, x0 + dx * (nx - 1), y0, y0 + dy * (ny - 1),
                                 np.nanmin(z), np.nanmax(z))
    path.write_bytes(head + np.where(np.isfinite(z), z, SURFER_BLANK).astype("<f4").tobytes())


def _surfer7(path, z, x0, y0, dx, dy):
    """Surfer 7 binary grid: tagged sections 'DSRB' (version), 'GRID' (rows, columns, lower-left node,
    spacing, z limits, rotation, blank value) and 'DATA' (float64 rows from the south)."""
    import struct

    ny, nx = z.shape
    data = np.where(np.isfinite(z), z, SURFER_BLANK).astype("<f8")
    b = struct.pack("<4sii", b"DSRB", 4, 2)
    b += struct.pack("<4sii", b"GRID", 72, ny) + struct.pack("<i8d", nx, x0, y0, dx, dy,
                                                              np.nanmin(z), np.nanmax(z), 0.0, SURFER_BLANK)
    b += struct.pack("<4si", b"DATA", data.nbytes) + data.tobytes()
    path.write_bytes(b)


@needs_rasterio
@pytest.mark.parametrize("writer", [_surfer6, _surfer7], ids=["surfer6", "surfer7"])
def test_surfer_binary_grids_are_read(tmp_path, writer):
    z = np.arange(20, dtype=float).reshape(4, 5) * 1.5 + 100.0  # row 0 = south
    z[1, 2] = np.nan
    writer(tmp_path / "g.grd", z, 1000.0, 2000.0, 25.0, 50.0)
    g, notes = read_raster(tmp_path / "g.grd", field_kind="anomaly")
    assert (g.x0, g.y0, g.dx, g.dy) == (1000.0, 2000.0, 25.0, 50.0)
    np.testing.assert_allclose(g.values, z, rtol=1e-6)  # also: the blank node is NaN, in the same place
    assert g.sample([1000.0 + 4 * 25.0], [2000.0 + 3 * 50.0])[0] == pytest.approx(z[3, 4])  # north-east corner


@needs_rasterio
def test_an_unknown_grd_is_refused_with_advice(tmp_path):
    p = tmp_path / "other.grd"
    p.write_bytes(b"\x00" * 800)
    with pytest.raises(ImportFormatError, match="neither a Surfer grid"):
        read_raster(p, field_kind="anomaly")


def test_gxf_blank_nodes_and_undeclared_markers():
    from magsurvey.io.grids import GDAL_GXF_DUMMY, _mask_nodata

    a = np.array([[GDAL_GXF_DUMMY, 1.0], [2.0, -9999.0]], dtype=np.float32).astype(float)  # as GDAL returns it
    notes = _mask_nodata(a, "GXF", None)
    assert np.isnan(a[0, 0]) and a[1, 1] == -9999.0 and "1 blank node(s) of the GXF grid" in notes[0]
    b = np.array([[GDAL_GXF_DUMMY, 1.0]])
    assert _mask_nodata(b, "GTiff", None)[0].startswith("WARNING: 1 node(s)") and b[0, 0] == GDAL_GXF_DUMMY
    c = np.array([[-9999.0, 1.0]])
    assert _mask_nodata(c, "GTiff", -9999.0) == [] and np.isnan(c[0, 0])


@needs_rasterio
def test_undeclared_no_data_marker_is_reported_not_changed(tmp_path):
    import rasterio
    from rasterio.transform import from_origin

    v = np.array([[1.0, 2.0], [1e30, 4.0]])
    with rasterio.open(tmp_path / "m.tif", "w", driver="GTiff", width=2, height=2, count=1, dtype="float64",
                       crs="EPSG:32633", transform=from_origin(0, 20, 10, 10)) as dst:
        dst.write(v, 1)
    g, notes = read_raster(tmp_path / "m.tif", field_kind="anomaly")
    assert np.nanmax(g.values) == 1e30
    assert any("1 node(s) have values of magnitude 1e10 or more (1e+30)" in n for n in notes)


@needs_pyogrio
def test_geopackage_export(tmp_path, example_dir):
    import pyogrio

    ds, _ = read_table(ImportSpec(path=str(example_dir / "airborne_lines.xyz"),
                                  roles={"x": "X", "y": "Y", "field": "MAG"}, crs="EPSG:32633",
                                  field_kind="anomaly"))
    from magsurvey.io import write_geopackage

    p = write_geopackage(ds, tmp_path / "pts.gpkg", layer="mag")
    info = pyogrio.read_info(p, layer="mag")
    assert info["features"] == ds.n_records
    assert "32633" in info["crs"]
