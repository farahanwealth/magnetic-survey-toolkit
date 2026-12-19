"""Geosoft databases and grids. The files are built by ``geosoft_files`` from the format descriptions,
without the readers under test; the comparison with real contractor files is in docs/VALIDATION.md."""

import numpy as np
import pytest

from geosoft_files import lzrw1_compress, write_gdb, write_grd
from magsurvey.core.errors import ImportFormatError
from magsurvey.io import ImportSpec, read_table, sniff_file
from magsurvey.io.geosoft_gdb import GeosoftDatabase, is_geosoft_gdb, lzrw1_decompress
from magsurvey.io.geosoft_grd import read_geosoft_grd
from magsurvey.io.grids import read_raster

CHANNELS = [("Easting", "f8", 1, 0), ("Northing", "f8", 1, 0), ("Mag", "f8", 1, 0), ("Alt", "f4", 1, 0),
            ("Count", "i4", 1, 0), ("Date", "S10", 1, 0), ("Gates", "f4", 3, 0), ("Spectrum", "i2", 40, 0),
            ("Time", "f8", 1, 2)]


def survey(n=900):
    """Two lines and a tie, long enough (n * 8 bytes) to be stored compressed, with one dummy value."""
    rng = np.random.default_rng(4)
    out = {}
    for k, (name, kind) in enumerate([("L1000", "line"), ("L1010", "line"), ("T9000", "tie")]):
        e = 400000.0 + 5.0 * np.arange(n)
        mag = 48000 + 50 * np.sin(np.arange(n) / 40) + rng.normal(0, 0.1, n)
        mag[7] = np.nan
        out[name] = dict(kind=kind, flight=3 + k, cols={
            "Easting": e, "Northing": np.full(n, 5.1e6 + 200 * k), "Mag": mag, "Alt": np.full(n, 80.25),
            "Count": np.r_[np.nan, np.arange(1, n)], "Date": ["2020/01/15"] * n,
            "Gates": np.arange(3 * n, dtype=float).reshape(n, 3), "Spectrum": np.ones((n, 40)), "Time": 10 + np.arange(n) / 36000})
    return out


def as_lines(data):
    return [(k, v["kind"], v["flight"], v["cols"]) for k, v in data.items()]


def test_lzrw1_round_trip():
    rng = np.random.default_rng(1)
    for data in (b"", b"a", b"abcabcabcabcabcabcabc" * 50, rng.integers(0, 255, 5000, dtype=np.uint8).tobytes(),
                 np.linspace(0, 1, 2000).astype("<f8").tobytes(), b"\0" * 3000):
        assert lzrw1_decompress(lzrw1_compress(data), len(data)) == data
    with pytest.raises(ImportFormatError, match="damaged"):
        lzrw1_decompress(b"\x01\x00\x05\x09", 10)  # a copy from before the start


@pytest.mark.parametrize("mode", ["none", "size", "speed"])
def test_database_values_lines_and_types(tmp_path, mode):
    data = survey()
    p = tmp_path / "s.gdb"
    write_gdb(p, CHANNELS, as_lines(data), mode=mode, crs=("Easting", "Northing", "WGS 84 / UTM zone 33N", "WGS 84"))
    assert is_geosoft_gdb(p)
    with GeosoftDatabase(p) as db:
        assert [c.name for c in db.channels] == [c[0] for c in CHANNELS]
        assert [(ln.name, ln.line_type, ln.flight) for ln in db.lines] == [("L1000", "line", 3), ("L1010", "line", 4),
                                                                          ("T9000", "tie", 5)]
        for ln in db.lines:
            want = data[ln.name]["cols"]
            for c in db.channels:
                got = db.read(ln, c)
                if c.is_text:
                    assert list(got) == want[c.name]
                else:
                    np.testing.assert_array_equal(got, np.asarray(want[c.name], "f4" if c.type_code == 4 else float))
        cs = db.coordinate_systems()
        assert [(c.x, c.y, c.epsg) for c in cs] == [("Easting", "Northing", "EPSG:32633")]


def test_database_import_as_a_survey(tmp_path):
    data = survey()
    p = tmp_path / "s.gdb"
    write_gdb(p, CHANNELS, as_lines(data), mode="size", crs=("Easting", "Northing", "WGS 84 / UTM zone 33N", "WGS 84"))
    s = sniff_file(p)
    assert s.format == "geosoft_gdb" and s.crs_hint == "EPSG:32633"
    assert (s.suggested_roles["x"], s.suggested_roles["y"], s.suggested_roles["field"]) == ("Easting", "Northing", "Mag")
    assert (s.suggested_roles["line"], s.suggested_roles["line_type"]) == ("line", "line_type")
    assert any("Spectrum" in n for n in s.notes)  # too wide an array to import, and said so
    ds, rep = read_table(ImportSpec(path=str(p), roles={"x": "Easting", "y": "Northing", "field": "Mag"},
                                    crs="EPSG:32633", field_kind="total_field"))
    assert ds.n_records == 2700 and rep.missing_by_column["Mag"] == 3
    assert list(np.unique(ds.column("line").astype(str))) == ["L1000", "L1010", "T9000"]
    assert set(ds.data.loc[ds.data["line"] == "T9000", "line_type"]) == {"tie"}
    np.testing.assert_array_equal(ds.field_values()[:900], data["L1000"]["cols"]["Mag"])
    assert {"Gates_1", "Gates_2", "Gates_3", "flight", "fiducial"} <= set(ds.data.columns)
    assert ds.meta.extra["format"] == "Geosoft GDB" and len(rep.sha256) == 64
    assert any("'Time' (decimal hours)" in n for n in rep.notes)
    # chosen columns only, and a quick check of the head
    ds2, rep2 = read_table(ImportSpec(path=str(p), roles={"x": "Easting", "y": "Northing", "field": "Mag"}, columns=[]),
                           max_bytes=1000)
    assert "Alt" not in ds2.data.columns and rep2.sampled and (ds2.n_records, rep2.total_records) == (1800, 2700)


def test_a_channel_called_line_keeps_its_name_whatever_is_read(tmp_path):
    """Found with a real survey: the reader's own column became 'line' when the channel 'line' was not chosen."""
    data = survey(50)
    for v in data.values():
        v["cols"]["line"] = np.full(50, 7.0)
    p = tmp_path / "s.gdb"
    write_gdb(p, [*CHANNELS, ("line", "i4", 1, 0)], as_lines(data))
    roles = sniff_file(p).suggested_roles
    assert roles["line"] == "gdb_line"
    use = {k: roles[k] for k in ("x", "y", "field", "line")}
    for columns in (None, [], ["line"]):
        ds, _ = read_table(ImportSpec(path=str(p), roles=use, columns=columns))
        assert list(dict.fromkeys(ds.line_ids())) == ["L1000", "L1010", "T9000"]
        assert ("line" in ds.data.columns) is (columns != [])


def test_the_current_copy_of_a_rewritten_channel_is_read(tmp_path):
    data = survey(60)
    old = np.zeros(60)
    lines = as_lines(data)
    write_gdb(tmp_path / "a.gdb", CHANNELS, lines, stale={(0, "Mag"): old})
    with GeosoftDatabase(tmp_path / "a.gdb") as db:
        np.testing.assert_array_equal(db.read(db.lines[0], db.channels[2]), data["L1000"]["cols"]["Mag"])
    write_gdb(tmp_path / "b.gdb", CHANNELS, lines, stale={(0, "Mag"): old}, directory=False)
    with GeosoftDatabase(tmp_path / "b.gdb") as db:  # no directory: the last copy, with a warning
        np.testing.assert_array_equal(db.read(db.lines[0], db.channels[2]), data["L1000"]["cols"]["Mag"])
        assert "stored more than once" in db.warnings[0]


def test_channels_are_lined_up_by_fiducial(tmp_path):
    n = 100
    x = np.arange(n, dtype=float)
    lines = [("L1", "line", 0, {"X": (x, 1000.0, 0.1), "Y": (x * 0, 1000.0, 0.1), "Late": (x[:90], 1001.0, 0.1),
                                "Slow": (np.arange(10.0), 1000.0, 1.0)}),
             ("points", None, 0, {"X": (x, 0.0, 1.0)})]
    write_gdb(tmp_path / "f.gdb", [(c, "f8", 1, 0) for c in ("X", "Y", "Late", "Slow")], lines)
    with GeosoftDatabase(tmp_path / "f.gdb") as db:
        t = db.table(anchor=["X", "Y"])
    assert t.n_lines == 1 and any("group line" in m for m in t.notes)
    assert len(t.frame) == n
    late, slow = t.frame["Late"].to_numpy(), t.frame["Slow"].to_numpy()
    assert np.isnan(late[:10]).all() and late[10] == 0.0 and late[-1] == 89.0
    assert np.flatnonzero(np.isfinite(slow)).tolist() == list(range(0, 100, 10)) and slow[90] == 9.0
    np.testing.assert_allclose(t.frame["fiducial"], 1000 + 0.1 * x)
    assert any("Late (1 line(s))" in w for w in t.warnings) and any("nothing was interpolated" in w for w in t.warnings)


def test_damaged_and_foreign_databases_are_refused(tmp_path):
    p = tmp_path / "s.gdb"
    write_gdb(p, CHANNELS, as_lines(survey()), mode="size")
    raw = p.read_bytes()
    (tmp_path / "cut.gdb").write_bytes(raw[:len(raw) // 2])
    with pytest.raises(ImportFormatError, match="cut short"):
        with GeosoftDatabase(tmp_path / "cut.gdb") as db:
            for ln in db.lines:
                for c in db.channels:
                    db.read(ln, c)
    bad = bytearray(raw)
    bad[24:28] = b"\xff\xff\xff\x7f"
    (tmp_path / "bad.gdb").write_bytes(bytes(bad))
    with pytest.raises(ImportFormatError, match="Geosoft Viewer"):
        GeosoftDatabase(tmp_path / "bad.gdb")
    (tmp_path / "text.gdb").write_text("not a database")
    with pytest.raises(ImportFormatError, match="not a Geosoft database"):
        GeosoftDatabase(tmp_path / "text.gdb")
    (tmp_path / "esri.gdb").mkdir()
    with pytest.raises(ImportFormatError, match="ESRI file geodatabase"):
        GeosoftDatabase(tmp_path / "esri.gdb")


def grid(ny=11, nx=7):
    z = 100 + np.arange(ny * nx, dtype=float).reshape(ny, nx)
    z[2, 3] = np.nan
    return z


@pytest.mark.parametrize("kw", [dict(), dict(kind="f8"), dict(by_column=True), dict(compressed=True),
                                dict(by_column=True, compressed=True), dict(kind="i2", base=50.0, mult=10.0),
                                dict(kind="i4"), dict(kind="u1", base=90.0)], ids=str)
def test_geosoft_grids(tmp_path, kw):
    z = grid()
    write_grd(tmp_path / "g.grd", z, 1000.0, 2000.0, 25.0, 50.0, **kw)
    g = read_geosoft_grd(tmp_path / "g.grd")
    assert (g.x0, g.y0, g.dx, g.dy) == (1000.0, 2000.0, 25.0, 50.0)
    np.testing.assert_allclose(g.values, z, rtol=1e-6)


@pytest.mark.oracle
@pytest.mark.parametrize("kw", [dict(), dict(by_column=True), dict(compressed=True), dict(kind="i2", base=50.0, mult=10.0)],
                         ids=str)
def test_geosoft_grids_match_harmonica(tmp_path, kw):
    hm = pytest.importorskip("harmonica")
    write_grd(tmp_path / "g.grd", grid(), 1000.0, 2000.0, 25.0, 50.0, **kw)
    h = hm.load_oasis_montaj_grid(tmp_path / "g.grd")
    g = read_geosoft_grd(tmp_path / "g.grd")
    np.testing.assert_allclose(np.asarray(h.values, float), g.values)
    np.testing.assert_allclose(h.easting, g.x0 + g.dx * np.arange(7))
    np.testing.assert_allclose(h.northing, g.y0 + g.dy * np.arange(11))


def test_geosoft_grid_import_with_its_coordinate_system(tmp_path):
    from magsurvey.project import Project

    src = tmp_path / "src"
    src.mkdir()
    write_grd(src / "tmi.grd", grid(), 500000.0, 4.4e6, 25.0, 50.0, compressed=True)
    (src / "tmi.grd.xml").write_text('<?xml version="1.0"?><geosoft_crs><gmd:projection name="NAD83 / UTM zone 11N" '
                                     'datum="NAD83"/></geosoft_crs>')
    g, notes = read_raster(src / "tmi.grd", field_kind="anomaly")
    assert g.meta.crs == "EPSG:26911" and g.meta.xy_unit == "metre"
    p = Project.create(tmp_path / "proj", "p")
    out = p.import_grid(src / "tmi.grd", "anomaly").output
    assert out.meta.crs == "EPSG:26911" and all(p.verify_raw_files().values()) and len(p.verify_raw_files()) == 2
    np.testing.assert_allclose(out.values, grid())


def test_rotated_colour_and_short_grids_are_refused(tmp_path):
    write_grd(tmp_path / "r.grd", grid(), 0.0, 0.0, 25.0, 50.0, rot=30.0)
    with pytest.raises(ImportFormatError, match="rotated by 30"):
        read_raster(tmp_path / "r.grd", field_kind="anomaly")
    write_grd(tmp_path / "s.grd", grid(), 0.0, 0.0, 25.0, 50.0)
    raw = (tmp_path / "s.grd").read_bytes()
    (tmp_path / "s.grd").write_bytes(raw[:600])
    with pytest.raises(ImportFormatError, match="cut short"):
        read_raster(tmp_path / "s.grd", field_kind="anomaly")
