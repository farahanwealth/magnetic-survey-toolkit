"""ASEG-GDF2 import: definition parsing, record reading, the PROJ hint, import and sniffing.

Every file here is synthetic. The layouts and the departures from the standard
are the ones found in the ASEG's published example file set, which is not
copied into the repository.
"""

import numpy as np
import pytest

from magsurvey.core.errors import ImportFormatError, ParameterError
from magsurvey.io import ImportSpec, aseg_gdf, read_table, sniff_file
from magsurvey.io.aseg_gdf import describe_proj, epsg_for_name, parse_dfn, parse_format, read_dat_text
from magsurvey.io.tabular import resolve_format
from magsurvey.project import Project

# A definition that follows the standard: a COMM record type, then the data fields.
STANDARD_DFN = """\
DEFN   ST=RECD,RT=COMM;RT:A4;COMMENTS:A76
DEFN 1 ST=RECD,RT=;LINE:I6:NAME=Line number
DEFN 2 ST=RECD,RT=;FID:F8.1
DEFN 3 ST=RECD,RT=;EASTING:F10.1:UNIT=m
DEFN 4 ST=RECD,RT=;NORTHING:F11.1:UNIT=m
DEFN 5 ST=RECD,RT=;MAG:F10.2:UNIT=nT,NULL=-99999.00,NAME=Total magnetic intensity
DEFN 6 ST=RECD,RT=;CH:3F6.1:UNIT=cps
DEFN 7 ST=RECD,RT=;TAG:A4:NULL=NONE
DEFN 8 ST=RECD,RT=;DX:D11.4
DEFN 9 ST=RECD,RT=;END DEFN
"""
STANDARD_WIDTH = 6 + 8 + 10 + 11 + 10 + 3 * 6 + 4 + 11

# line, fid, easting, northing, mag, (3 channels), tag, D-format value
ROWS = [
    (1010, 1.0, 500000.0, 6100000.0, 51234.56, (10.0, 20.0, 30.0), "LINE", "0.1234D+03"),
    (1010, 2.0, 500010.0, 6100000.0, -99999.00, (11.0, 21.0, 31.0), "LINE", "0.2500D+01"),
    (1010, 3.0, 500020.0, 6100000.0, 51236.10, (12.0, 22.0, 32.0), "NONE", "-.1000D-01"),
    (1020, 4.0, 500000.0, 6100100.0, 51230.00, (13.0, 23.0, 33.0), "TIE", "0.1000D+01"),
]
PROJ_RECORD = ("PROJGDA94 / Map Grid of Australia zone 55     GDA94      6378137 0.0818191910428158 "
               "0Transverse Mercator      0 147 0.9996 500000 10000000")


def fixed_record(line, fid, e, n, mag, ch, tag, dx):
    return (f"{line:6d}{fid:8.1f}{e:10.1f}{n:11.1f}{mag:10.2f}" + "".join(f"{c:6.1f}" for c in ch)
            + f"{tag:>4s}{dx:>11s}")


def standard_dat() -> str:
    """COMM and PROJ records, four data records, a stray short record and an over-long one."""
    recs = [fixed_record(*r) for r in ROWS]
    lines = ["COMM Synthetic ASEG-GDF2 test file", PROJ_RECORD, *recs, "  12", recs[0] + "  EXTRA"]
    return "\n".join(lines) + "\n"


def write_set(folder, stem, dfn, dat, **extra):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stem}.dfn").write_text(dfn, encoding="latin-1")
    (folder / f"{stem}.dat").write_text(dat, encoding="latin-1")
    for suffix, text in extra.items():
        (folder / f"{stem}.{suffix}").write_text(text, encoding="latin-1")
    return folder / f"{stem}.dat"


# ---------------------------------------------------------------------------
# Definition (.dfn) parsing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt, expected", [
    ("F10.2", ("F", 10, 2, 1)), ("I6", ("I", 6, None, 1)), ("A4", ("A", 4, None, 1)),
    ("256f5.0", ("F", 5, 0, 256)), ("3X", ("X", 1, None, 3)), ("D12.4", ("D", 12, 4, 1)),
    ("E 10.3", ("E", 10, 3, 1)), ("F", None), ("Q10", None),
])
def test_parse_format(fmt, expected):
    assert parse_format(fmt) == expected


def test_standard_definition():
    d = parse_dfn(STANDARD_DFN)
    assert [f.name for f in d.fields] == ["LINE", "FID", "EASTING", "NORTHING", "MAG", "CH", "TAG", "DX"]
    assert d.data_rt == "" and d.other_record_types == ["COMM"]
    assert d.record_width == STANDARD_WIDTH
    mag = d.fields[4]
    assert (mag.kind, mag.width, mag.decimals, mag.unit, mag.null, mag.long_name) == \
        ("F", 10, 2, "nT", "-99999.00", "Total magnetic intensity")
    ch = d.fields[5]
    assert ch.count == 3 and ch.total_width == 18 and ch.column_names() == ["CH_1", "CH_2", "CH_3"]
    assert d.fields[6].numeric is False and d.fields[7].kind == "D"
    assert not any("ST=" in n for n in d.notes)


def test_departures_from_the_standard_are_accepted_and_reported():
    dfn = """\
DEFN   ST=RECD,RT=PROJ; RT: A4
DEFN001ST=RECORD,RT=DATA;RT:A4;LINE:F10.1:NAME=Line number
DEFN 2 ST=RECORD,RT=;X:F10.1:UNIT:metres
DEFN 2 ST=RECORD,RT=;TYPE:A4,NAME=Record type
DEFN 3 ST=RECORD,RT=;MAG:F10.2:UNIT=nT:NULL=-9999.99
DEFN 4 ST=RECORD,RT=;SPEC:20F5.0
DEFN 5 ST=RECORD,RT=;END DEFN
"""
    d = parse_dfn(dfn)
    assert [f.name for f in d.fields] == ["LINE", "X", "TYPE", "MAG", "SPEC"]
    assert d.data_rt == "DATA" and d.rt_width == 4 and d.other_record_types == ["PROJ"]
    x, typ, mag, spec = d.fields[1:]
    assert x.unit == "metres"  # "UNIT:metres" instead of "UNIT=metres"
    assert (typ.kind, typ.width, typ.long_name) == ("A", 4, "Record type")  # "A4,NAME=..." without ':'
    assert (mag.unit, mag.null) == ("nT", "-9999.99")  # ':' between attributes
    assert spec.count == 20
    notes = " ".join(d.notes)
    assert "ST=RECORD used instead of ST=RECD" in notes
    assert "DEFN numbers repeated within a record type (2)" in notes
    assert "both RT=DATA and an unnamed RT=" in notes
    assert "array of 20 values" in notes
    # Each record type numbers its own DEFN records: a PROJ block starting again at 1 is normal
    restart = parse_dfn("DEFN 1 ST=RECD,RT=;LINE:I6\nDEFN 2 ST=RECD,RT=;MAG:F10.2\nDEFN 3 ST=RECD,RT=;END DEFN\n"
                        "DEFN 1 ST=RECD,RT=PROJ; RT: A4\nDEFN 2 ST=RECD,RT=PROJ; COORDSYS: A40\n")
    assert not any("repeated" in n for n in restart.notes)


def test_definition_without_fields_is_refused():
    with pytest.raises(ImportFormatError):
        parse_dfn("just some text\nwith no definitions\n")
    with pytest.raises(ImportFormatError):  # only a comment record type: no data record
        parse_dfn("DEFN   ST=RECD,RT=COMM;RT:A4;COMMENTS:A76\n")


def test_unreadable_format_is_reported_and_forces_delimited_reading():
    d = parse_dfn("DEFN 1 ST=RECD,RT=;LINE:I6\nDEFN 2 ST=RECD,RT=;MAG:Q10\n")
    assert d.record_width is None
    assert any("Unreadable field format" in n and "MAG:Q10" in n for n in d.notes)
    r = read_dat_text("  1010   51234.5\n  1010   51235.5\n", d)
    assert r.mode == "whitespace-delimited"
    assert r.frame["MAG"].tolist() == ["51234.5", "51235.5"]


# ---------------------------------------------------------------------------
# Data (.dat) records
# ---------------------------------------------------------------------------


def test_fixed_width_records():
    d = parse_dfn(STANDARD_DFN)
    r = read_dat_text(standard_dat(), d)
    assert r.mode == "fixed-width"
    assert r.columns == ["LINE", "FID", "EASTING", "NORTHING", "MAG", "CH_1", "CH_2", "CH_3", "TAG", "DX"]
    # COMM (line 1) and an undeclared PROJ record (line 2) are skipped and counted, never read as data
    assert r.n_comment_lines == 2
    assert any("Non-data records skipped: COMM 1, PROJ 1" in n for n in r.notes)
    # the 4-character stray record (line 7) is malformed; the over-long record (line 8) is read and noted
    assert r.n_malformed == 1 and r.malformed[0]["line"] == 7
    assert any("longer than the record width" in n for n in r.notes)
    assert r.frame["_source_line"].tolist() == [3, 4, 5, 6, 8]
    assert r.frame["EASTING"].tolist()[:3] == ["500000.0", "500010.0", "500020.0"]
    # declared NULLs become missing (numeric and text), and are counted
    assert r.null_counts == {"MAG": 1, "TAG": 1}
    assert r.frame["MAG"].isna().tolist() == [False, True, False, False, False]
    assert r.frame["TAG"].isna().tolist() == [False, False, True, False, False]
    # Fortran D exponents are rewritten so they parse as numbers
    assert r.frame["DX"].tolist() == ["0.1234E+03", "0.2500E+01", "-.1000E-01", "0.1000E+01", "0.1234E+03"]
    assert r.column_info["MAG"]["unit"] == "nT" and r.column_info["CH_2"]["unit"] == "cps"


def test_long_arrays_are_skipped_but_keep_their_width():
    dfn = ("DEFN 1 ST=RECD,RT=;LINE:I6\nDEFN 2 ST=RECD,RT=;SPEC:20F5.0\nDEFN 3 ST=RECD,RT=;MAG:F10.2\n"
           "DEFN 4 ST=RECD,RT=;END DEFN\n")
    d = parse_dfn(dfn)
    rec = f"{1010:6d}" + "".join(f"{k:5.0f}" for k in range(20)) + f"{51234.5:10.2f}"
    r = read_dat_text(rec + "\n" + rec + "\n", d)
    assert r.columns == ["LINE", "MAG"]  # the 20-value array is not expanded
    assert r.frame["MAG"].tolist() == ["51234.50", "51234.50"]  # read past the array's 100 characters
    assert any("Array field 'SPEC' (20 values per record) was not imported" in n for n in r.notes)
    r16 = read_dat_text(rec + "\n", d, max_array=20)
    assert len(r16.columns) == 22


def test_tab_delimited_records_without_the_declared_prefix():
    dfn = ("DEFN 1 ST=RECD,RT=DATA;RT:A4;LINE:F10.1\nDEFN 2 ST=RECD,RT=;X:F10.1:UNIT=m\n"
           "DEFN 3 ST=RECD,RT=;MAG:F10.2:UNIT=nT:NULL=-9999.99\nDEFN 4 ST=RECD,RT=;END DEFN\n")
    d = parse_dfn(dfn)
    dat = "1010.0\t500000.0\t51234.56\t\n1010.0\t500010.0\t-9999.99\n1010.0\t500020.0\n"
    r = read_dat_text(dat, d)
    assert r.mode == "tab-delimited"
    assert r.frame["X"].tolist() == ["500000.0", "500010.0"]
    assert r.frame["MAG"].isna().tolist() == [False, True]
    assert r.n_malformed == 1 and r.malformed[0]["line"] == 3  # two fields instead of three
    assert any("declares RT=DATA but the records carry no 'DATA' prefix" in n for n in r.notes)


def test_data_prefix_is_removed():
    dfn = ("DEFN   ST=RECD,RT=COMM;RT:A4;COMMENTS:A76\nDEFN 1 ST=RECD,RT=DATA;RT:A4;LINE:I6\n"
           "DEFN 2 ST=RECD,RT=DATA;MAG:F10.2:UNIT=nT\nDEFN 3 ST=RECD,RT=DATA;END DEFN\n")
    d = parse_dfn(dfn)
    assert d.data_rt == "DATA" and d.rt_width == 4
    r = read_dat_text("COMM header\nDATA  1010  51234.56\nDATA  1010  51235.00\n", d)
    assert r.mode == "fixed-width"
    assert r.frame["LINE"].tolist() == ["1010", "1010"]
    assert r.frame["MAG"].tolist() == ["51234.56", "51235.00"]
    assert r.frame["_source_line"].tolist() == [2, 3]


def test_space_delimited_records_that_do_not_fit_the_widths():
    # The widths say I4 + F6.1, but the values were written separated by spaces with other widths. The
    # fixed-width reading still parses as numbers (" 51234"), but it would silently cut off the decimals.
    d = parse_dfn("DEFN 1 ST=RECD,RT=;LINE:I4\nDEFN 2 ST=RECD,RT=;MAG:F6.1\n")
    r = read_dat_text("1010 51234.56\n1010 51235.25\n1010 51236.75\n", d)
    assert r.mode == "whitespace-delimited" and not r.warnings
    assert r.frame["MAG"].tolist() == ["51234.56", "51235.25", "51236.75"]


def test_records_readable_two_ways_are_flagged():
    # Two records fit the .dfn; one does not. The standard's widths are kept, and the user is warned.
    d = parse_dfn("DEFN 1 ST=RECD,RT=;LINE:I4\nDEFN 2 ST=RECD,RT=;MAG:F6.1\n")
    r = read_dat_text("1010 123.5\n1010 124.5\n1010 51234.56\n", d)
    assert r.mode == "fixed-width"
    assert len(r.warnings) == 1 and "AMBIGUOUS" in r.warnings[0] and "1 different value" in r.warnings[0]


# ---------------------------------------------------------------------------
# File sets and the coordinate-system hint
# ---------------------------------------------------------------------------


def test_file_set_discovery(tmp_path):
    dat = write_set(tmp_path, "survey", STANDARD_DFN, standard_dat())
    dfn = tmp_path / "survey.dfn"
    assert aseg_gdf.is_aseg_gdf(dat) and aseg_gdf.is_aseg_gdf(dfn)
    assert aseg_gdf.find_dfn(dat) == dfn and aseg_gdf.data_file(dfn) == dat
    assert resolve_format("auto", dat) == "aseg_gdf2"
    lone = tmp_path / "lone.dat"
    lone.write_text("1 2 3\n")
    assert not aseg_gdf.is_aseg_gdf(lone)
    assert resolve_format("auto", lone) == "delimited"
    (tmp_path / "orphan.dfn").write_text(STANDARD_DFN)
    with pytest.raises(ImportFormatError):
        aseg_gdf.data_file(tmp_path / "orphan.dfn")
    with pytest.raises(ParameterError):
        resolve_format("netcdf", dat)


def test_epsg_lookup_is_exact_only():
    assert epsg_for_name("GDA94 / Map Grid of Australia zone 55") == ("EPSG:28355", "GDA94 / MGA zone 55")
    assert epsg_for_name("WGS 84 / UTM zone 33N") == ("EPSG:32633", "WGS 84 / UTM zone 33N")
    assert epsg_for_name("GDA94 / UTM zone 54S") is None  # not an EPSG name: no guessing
    assert epsg_for_name("") is None


def test_describe_proj():
    d = describe_proj(PROJ_RECORD)
    assert d["coordsys"] == "GDA94 / Map Grid of Australia zone 55" and d["datum"] == "GDA94"
    plus = describe_proj("PROJGDA94+/+MGA+zone+56+++++GDA94+++++6378137")  # the standard's printed form
    assert plus["coordsys"] == "GDA94 / MGA zone 56" and plus["datum"] == "GDA94"


def test_crs_hint_from_sidecar_and_absent(tmp_path):
    dat = write_set(tmp_path / "a", "s", STANDARD_DFN, standard_dat().replace(PROJ_RECORD + "\n", ""),
                    met=PROJ_RECORD.replace("zone 55", "zone 56") + "\n")
    h = aseg_gdf.crs_hint(dat)
    assert h["file"] == "s.met" and h["epsg"] == "EPSG:28356" and "suggested, not applied" in h["message"]
    nomatch = write_set(tmp_path / "b", "s", STANDARD_DFN, "",
                        prj="PROJGDA94 / UTM zone 54S     GDA94      6378137\n")
    h = aseg_gdf.crs_hint(nomatch)
    assert h["epsg"] is None and "no exact EPSG name match" in h["message"]
    none = write_set(tmp_path / "c", "s", STANDARD_DFN, standard_dat().replace(PROJ_RECORD + "\n", ""))
    assert aseg_gdf.crs_hint(none) is None


# ---------------------------------------------------------------------------
# Import (read_table) and sniffing
# ---------------------------------------------------------------------------


def test_import_through_read_table(tmp_path):
    dat = write_set(tmp_path, "survey", STANDARD_DFN, standard_dat())
    spec = ImportSpec(path=str(dat), roles={"line": "LINE", "x": "EASTING", "y": "NORTHING", "field": "MAG"},
                      crs="EPSG:28355", field_kind="total_field")
    ds, rep = read_table(spec)
    assert rep.delimiter == "fixed-width" and rep.n_records == 5 and rep.n_malformed == 1
    assert ds.data["_source_line"].tolist() == [3, 4, 5, 6, 8]
    assert np.isnan(ds.field_values()[1]) and ds.field_values()[0] == pytest.approx(51234.56)
    assert ds.data["DX"].to_numpy(float) == pytest.approx([123.4, 2.5, -0.01, 1.0, 123.4])
    assert ds.line_ids().tolist() == [1010, 1010, 1010, 1020, 1010]
    assert ds.meta.crs == "EPSG:28355"
    ex = ds.meta.extra
    assert ex["format"] == "ASEG-GDF2" and ex["source_dfn"] == "survey.dfn" and len(ex["source_dfn_sha256"]) == 64
    assert ex["gdf_crs_hint"]["epsg"] == "EPSG:28355" and ex["gdf_columns"]["MAG"]["null"] == "-99999.00"
    assert not any("unit" in w and ".dfn" in w for w in rep.warnings)


def test_proj_record_is_never_applied_silently(tmp_path):
    dat = write_set(tmp_path, "survey", STANDARD_DFN, standard_dat())
    ds, rep = read_table(ImportSpec(path=str(dat), roles={"x": "EASTING", "y": "NORTHING", "field": "MAG"},
                                    field_kind="total_field"))
    assert ds.meta.crs is None
    assert any("EPSG:28355" in n and "suggested, not applied" in n for n in rep.notes)


def test_dfn_unit_is_checked_against_the_declared_unit(tmp_path):
    dat = write_set(tmp_path, "survey", STANDARD_DFN, standard_dat())
    _, rep = read_table(ImportSpec(path=str(dat), roles={"field": "MAG"}, field_unit="uT", field_kind="total_field"))
    assert any("gives the unit of 'MAG' as 'nT', but the import declares 'uT'" in w for w in rep.warnings)
    _, rep = read_table(ImportSpec(path=str(dat), roles={"field": "CH_1"}, field_kind="unknown"))
    assert any("'cps', which is not a magnetic field unit" in w for w in rep.warnings)


def test_renaming_columns_and_missing_dfn(tmp_path):
    dat = write_set(tmp_path, "survey", STANDARD_DFN, standard_dat())
    names = ["L", "F", "E", "N", "T", "C1", "C2", "C3", "G", "D"]
    ds, _ = read_table(ImportSpec(path=str(dat), column_names=names, roles={"field": "T"}, field_kind="total_field"))
    assert [c for c in ds.data.columns if c != "_source_line"] == names
    with pytest.raises(ParameterError):
        read_table(ImportSpec(path=str(dat), column_names=names[:3], roles={}))
    (tmp_path / "survey.dfn").unlink()
    with pytest.raises(ImportFormatError, match="No .dfn"):
        read_table(ImportSpec(path=str(dat), format="aseg_gdf2", roles={}))


def test_sniff_reads_the_definition(tmp_path):
    dat = write_set(tmp_path, "survey", STANDARD_DFN, standard_dat())
    s = sniff_file(tmp_path / "survey.dfn")  # either file of the pair can be given
    assert s.format == "aseg_gdf2" and s.path == str(dat) and s.delimiter == "fixed-width"
    assert s.columns[:5] == ["LINE", "FID", "EASTING", "NORTHING", "MAG"]
    assert s.suggested_roles.get("x") == "EASTING" and s.suggested_roles.get("y") == "NORTHING"
    assert s.suggested_roles.get("field") == "MAG"
    assert s.crs_hint == "EPSG:28355" and "suggested, not applied" in s.crs_note
    assert s.column_info["MAG"]["long_name"] == "Total magnetic intensity"
    # forcing a delimiter reads the .dat as plain text instead
    assert sniff_file(dat, delimiter="whitespace").format == "delimited"


def test_reserved_coordinate_names_and_long_names_suggest_roles(tmp_path):
    dfn = ("DEFN 1 ST=RECD,RT=;LONGITUD:F12.6\nDEFN 2 ST=RECD,RT=;LATITUDE:F11.6\n"
           "DEFN 3 ST=RECD,RT=;C7:F10.2:UNIT=nT:NAME=TMI\nDEFN 4 ST=RECD,RT=;END DEFN\n")
    rec = f"{135.123456:12.6f}{-25.654321:11.6f}{51234.5:10.2f}"
    dat = write_set(tmp_path, "geo", dfn, "\n".join([rec] * 5) + "\n")
    s = sniff_file(dat)
    assert s.suggested_roles.get("lon") == "LONGITUD" and s.suggested_roles.get("lat") == "LATITUDE"
    assert s.suggested_roles.get("field") == "C7"  # from its .dfn NAME=TMI
    assert "No PROJ record" in s.crs_note


def test_project_stores_the_definition_with_the_data(tmp_path):
    src = tmp_path / "src"
    dat = write_set(src, "survey", STANDARD_DFN, standard_dat(), met=PROJ_RECORD + "\n")
    p = Project.create(tmp_path / "p", "GDF")
    res = p.import_table(ImportSpec(path=str(dat), roles={"x": "EASTING", "y": "NORTHING", "field": "MAG"},
                                    crs="EPSG:28355", field_kind="total_field"))
    raw = p.root / "raw"
    assert sorted(f.name for f in raw.iterdir()) == ["survey.dat", "survey.dfn", "survey.met"]
    entries = p._data["raw_files"]
    assert entries["raw/survey.dfn"]["companion_of"] == "raw/survey.dat"
    assert "companion_of" not in entries["raw/survey.dat"]
    assert all(p.verify_raw_files().values())
    assert res.output.meta.extra["source_dfn"] == "survey.dfn"
    # the same file set again is not copied twice; a different .dat of the same name gets a new stem
    assert p.store_import_file(dat) == "raw/survey.dat"
    other = write_set(tmp_path / "src2", "survey", STANDARD_DFN, standard_dat().replace("51234.56", "51111.11"))
    assert p.store_import_file(other) == "raw/survey_1.dat"
    assert (raw / "survey_1.dfn").is_file()


# ---------------------------------------------------------------------------
# Whole files, read chunk by chunk (read_dat_file)
# ---------------------------------------------------------------------------


def assert_reads_as_text_reader(path, defn, chunk_bytes):
    """read_dat_file must give what read_dat_text followed by the importer's
    numeric conversion gives: every value, line number, count and note."""
    import hashlib

    from magsurvey.io.tabular import DEFAULT_NODATA_TOKENS, _convert_numeric

    raw = path.read_bytes()
    text = raw.decode("utf-8-sig") if raw.startswith(b"\xef\xbb\xbf") else raw.decode("latin-1")
    old = read_dat_text(text, defn)
    new = aseg_gdf.read_dat_file(path, defn, nodata_tokens=frozenset(DEFAULT_NODATA_TOKENS), chunk_bytes=chunk_bytes)
    assert new.columns == old.columns and new.mode == old.mode
    lines = old.frame["_source_line"].to_numpy()
    assert new.frame["_source_line"].tolist() == lines.tolist()
    numeric = {c for c, f, *_ in aseg_gdf._plan_layout(defn, aseg_gdf.MAX_ARRAY_COLUMNS) if f.numeric}
    for c in old.columns:
        if c in numeric:
            num, bad, n_missing = _convert_numeric(old.frame[c], lines, set(DEFAULT_NODATA_TOKENS))
            np.testing.assert_array_equal(new.frame[c].to_numpy(float), num.to_numpy(float))
            assert new.missing[c] == n_missing, c
            assert new.non_numeric.get(c, {}).get("count", 0) == int(bad.sum()), c
            assert new.non_numeric.get(c, {}).get("first_lines", []) == [int(v) for v in lines[bad][:10]], c
        else:
            assert new.frame[c].fillna("<NA>").tolist() == old.frame[c].fillna("<NA>").tolist(), c
    assert (new.n_malformed, new.n_lines_total, new.n_comment_lines, new.null_counts) == \
        (old.n_malformed, old.n_lines_total, old.n_comment_lines, old.null_counts)
    assert [m["line"] for m in new.malformed] == [m["line"] for m in old.malformed]
    assert [m["reason"] for m in new.malformed] == [m["reason"] for m in old.malformed]
    assert new.notes == old.notes and new.warnings == old.warnings
    assert new.sha256 == hashlib.sha256(raw).hexdigest()
    return new


@pytest.mark.parametrize("chunk", [1, 7, 64, 1 << 20])
def test_file_reader_matches_the_text_reader_across_chunk_boundaries(tmp_path, chunk):
    d = parse_dfn(STANDARD_DFN)
    # blank lines, a COMM and an undeclared PROJ record, a short and an over-long record, NULLs, D exponents
    body = standard_dat().replace("\n", "\n\n", 2)
    r = assert_reads_as_text_reader(write_set(tmp_path, "s", STANDARD_DFN, body), d, chunk)
    assert r.frame["MAG"].dtype == np.float64 and r.frame["TAG"].dtype == "string"
    assert r.frame["DX"].tolist() == pytest.approx([123.4, 2.5, -0.01, 1.0, 123.4])


def test_file_reader_line_ends_bom_and_last_line(tmp_path):
    d = parse_dfn(STANDARD_DFN)
    body = standard_dat()
    crlf = tmp_path / "crlf"
    crlf.mkdir()
    (crlf / "s.dfn").write_text(STANDARD_DFN)
    (crlf / "s.dat").write_bytes(b"\xef\xbb\xbf" + body.replace("\n", "\r\n").encode("latin-1"))
    assert_reads_as_text_reader(crlf / "s.dat", d, 50)
    no_end = write_set(tmp_path / "noend", "s", STANDARD_DFN, body.rstrip("\n"))
    assert_reads_as_text_reader(no_end, d, 50)
    mac = tmp_path / "mac"  # lone carriage returns: read whole, with the same result
    mac.mkdir()
    (mac / "s.dfn").write_text(STANDARD_DFN)
    (mac / "s.dat").write_bytes(body.replace("\n", "\r").encode("latin-1"))
    r = aseg_gdf.read_dat_file(mac / "s.dat", d)
    assert r.frame["MAG"].isna().tolist() == [False, True, False, False, False]
    assert any("carriage return only" in n for n in r.notes)


def test_file_reader_counts_non_numbers_and_no_data_tokens(tmp_path):
    d = parse_dfn(STANDARD_DFN)
    recs = [fixed_record(*r) for r in ROWS]
    mag = slice(35, 45)  # LINE I6 + FID F8.1 + EASTING F10.1 + NORTHING F11.1, then MAG F10.2

    def put(rec, tok):
        return rec[:mag.start] + f"{tok:>10s}" + rec[mag.stop:]

    bad = [put(recs[0], "*"), put(recs[1], "abc"), put(recs[2], ""), put(recs[3], "NaN")]
    r = assert_reads_as_text_reader(write_set(tmp_path, "s", STANDARD_DFN, "\n".join(bad * 3) + "\n"), d, 64)
    assert r.non_numeric["MAG"] == {"count": 3, "first_lines": [2, 6, 10]}  # 'abc'
    assert r.missing["MAG"] == 9  # '*', blank and 'NaN', three times each


def test_file_reader_non_ascii_text_and_delimited_records(tmp_path):
    d = parse_dfn(STANDARD_DFN)
    recs = [fixed_record(*r) for r in ROWS]
    recs[1] = recs[1][:-15] + "ÄÖÜ " + recs[1][-11:]  # a Latin-1 text field: byte and character offsets differ
    assert_reads_as_text_reader(write_set(tmp_path / "latin", "s", STANDARD_DFN, "\n".join(recs * 5) + "\n"), d, 64)
    ws = parse_dfn("DEFN 1 ST=RECD,RT=;LINE:I4\nDEFN 2 ST=RECD,RT=;MAG:F6.1\n")
    # the splitting is decided on the first 300 records; a record with one field comes later
    good = "".join(f"1010 {51234.25 + k:.2f}\n" for k in range(310))
    r = assert_reads_as_text_reader(write_set(tmp_path / "ws", "s", "", good + "\n1010\n1010 51236.75\n"), ws, 256)
    assert r.mode == "whitespace-delimited" and r.n_malformed == 1 and r.malformed[0]["line"] == 312
    tab = parse_dfn("DEFN 1 ST=RECD,RT=DATA;RT:A4;LINE:F10.1\nDEFN 2 ST=RECD,RT=;X:F10.1:UNIT=m\n"
                    "DEFN 3 ST=RECD,RT=;MAG:F10.2:UNIT=nT:NULL=-9999.99\nDEFN 4 ST=RECD,RT=;END DEFN\n")
    dat = "1010.0\t500000.0\t51234.56\t\n1010.0\t500010.0\t-9999.99\n1010.0\t500020.0\n" * 4
    assert assert_reads_as_text_reader(write_set(tmp_path / "tab", "s", "", dat), tab, 32).mode == "tab-delimited"


def test_file_reader_reads_only_the_chosen_columns(tmp_path):
    d = parse_dfn(STANDARD_DFN)
    dat = write_set(tmp_path, "s", STANDARD_DFN, standard_dat())
    r = aseg_gdf.read_dat_file(dat, d, columns=["MAG", "TAG"])
    assert list(r.frame.columns) == ["MAG", "TAG", "_source_line"] and r.columns == ["MAG", "TAG"]
    assert any("2 of the 10 columns" in n for n in r.notes)
    with pytest.raises(ImportFormatError, match="not defined"):
        aseg_gdf.read_dat_file(dat, d, columns=["NOPE"])
    # through the importer: the columns with a role are always read; renamed columns are chosen by their new names
    ds, rep = read_table(ImportSpec(path=str(dat), roles={"x": "EASTING", "y": "NORTHING", "field": "MAG"},
                                    columns=["TAG"], field_kind="total_field"))
    assert sorted(c for c in ds.data.columns if c != "_source_line") == ["EASTING", "MAG", "NORTHING", "TAG"]
    names = ["L", "F", "E", "N", "T", "C1", "C2", "C3", "G", "D"]
    ds, _ = read_table(ImportSpec(path=str(dat), column_names=names, roles={"field": "T"}, columns=["G"],
                                  field_kind="total_field"))
    assert sorted(c for c in ds.data.columns if c != "_source_line") == ["G", "T"]
    with pytest.raises(ParameterError, match="not in the file"):
        read_table(ImportSpec(path=str(dat), roles={"field": "MAG"}, columns=["NOPE"]))


def test_numeric_date_fields_become_dates(tmp_path):
    dfn = ("DEFN 1 ST=RECD,RT=;LINE:I6\nDEFN 2 ST=RECD,RT=;DATE:I10\nDEFN 3 ST=RECD,RT=;TIME:F10.1\n"
           "DEFN 4 ST=RECD,RT=;MAG:F10.2\nDEFN 5 ST=RECD,RT=;END DEFN\n")
    recs = [f"{1010:6d}{20230522:10d}{36000.0 + 10 * k:10.1f}{51234.5 + k:10.2f}" for k in range(4)]
    recs.append(f"{1010:6d}{20230523:10d}{60.0:10.1f}{51240.0:10.2f}")
    dat = write_set(tmp_path, "t", dfn, "\n".join(recs) + "\n")
    ds, _ = read_table(ImportSpec(path=str(dat), roles={"line": "LINE", "time": "TIME", "field": "MAG"},
                                  date_column="DATE", time_kind="seconds_of_day", time_zone="UTC",
                                  field_kind="total_field"))
    t = ds.data[ds.roles.time]
    assert str(t.iloc[0]).startswith("2023-05-22 10:00:00") and str(t.iloc[4]).startswith("2023-05-23 00:01:00")


# Field attributes as Geoscience Australia's delivery system writes them (no PROJ record in the file set).
GA_DFN = """\
DEFN   ST=RECD,RT=COMM;RT:A4;COMMENTS:A128
DEFN 1 ST=RECD,RT=; line: I8: NULL=-999999, NAME=line_number
DEFN 2 ST=RECD,RT=; EASTING: E18.10: NULL=-9.9999999999e+32, NAME=EASTING, IntrepidDatumString=GDA2020, \
IntrepidProjectionString=SUTM55, IntrepidCoordinateTypeString=EN
DEFN 3 ST=RECD,RT=; latitude: E18.10: NULL=-9.9999999999e+32, NAME=latitude, IntrepidDatumString=GDA2020, \
IntrepidProjectionString=GEODETIC, IntrepidCoordinateTypeString=LATLONG, IntrepidAlias=Y, epsgcode=4283
DEFN 4 ST=RECD,RT=; mag: E18.10: NULL=-9.9999999999e+32, NAME=mag
DEFN 5 ST=RECD,RT=; END DEFN
DEFN 1 ST=RECD,RT=PROJ; RT: A4
DEFN 2 ST=RECD,RT=PROJ; COORDSYS: A40: NAME=GDA94, Projection name
DEFN 3 ST=RECD,RT=PROJ; END DEFN
"""


def test_coordinate_attributes_of_the_fields_suggest_a_crs(tmp_path):
    d = parse_dfn(GA_DFN)
    assert d.fields[1].attributes["IntrepidProjectionString"] == "SUTM55"
    assert d.fields[2].attributes["epsgcode"] == "4283"
    assert not any("repeated" in n for n in d.notes)
    rec = f"{1010:8d}{355950.44:18.10E}{-31.800281167:18.10E}{-40.891:18.10E}"
    dat = write_set(tmp_path, "ga", GA_DFN, rec + "\n")
    h = aseg_gdf.crs_hint(dat)
    assert h["source"] == "field attributes" and h["epsg"] == "EPSG:7855" and h["projected"]
    assert "not applied" in h["message"] and "EPSG:4283" in h["message"]
    # the latitude field names two datums: epsgcode=4283 (GDA94) and IntrepidDatumString=GDA2020
    assert len(h["conflicts"]) == 1 and "'latitude' two ways" in h["conflicts"][0]
    s = sniff_file(dat)
    assert s.crs_hint == "EPSG:7855" and s.crs_hint_source == "field attributes" and s.crs_conflicts
    _, rep = read_table(ImportSpec(path=str(dat), roles={"x": "EASTING", "field": "mag"}, field_kind="anomaly"))
    assert any("'latitude' two ways" in w for w in rep.warnings)
    # a PROJ record still comes first, and a field attribute that contradicts it is reported
    withproj = write_set(tmp_path / "p", "ga", GA_DFN, rec + "\n", met=PROJ_RECORD + "\n")
    h = aseg_gdf.crs_hint(withproj)
    assert h["source"] == "PROJ record" and h["epsg"] == "EPSG:28355"
    assert any("field attributes describe the x/y as EPSG:7855" in c for c in h["conflicts"])


@pytest.mark.parametrize("datum, projection, code", [
    ("GDA94", "GEODETIC", "EPSG:4283"), ("GDA2020", "GEODETIC", "EPSG:7844"), ("GDA2020", "SUTM55", "EPSG:7855"),
    ("GDA94", "MGA54", "EPSG:28354"), ("AGD66", "AMG54", "EPSG:20254"), ("WGS84", "SUTM55", "EPSG:32755"),
    ("WGS84", "NUTM31", "EPSG:32631"), ("WGS84", "UTM55", None), ("NAD27", "SUTM55", None), ("GDA94", "LCC", None),
])
def test_intrepid_datum_and_projection_names(datum, projection, code):
    assert aseg_gdf.intrepid_crs(datum, projection) == code


def test_duplicate_rows_are_counted_exactly():
    import pandas as pd

    from magsurvey.io.tabular import count_duplicate_rows

    rng = np.random.default_rng(3)
    df = pd.DataFrame({"a": rng.integers(0, 4, 2000).astype(float), "b": rng.integers(0, 3, 2000),
                       "c": pd.array(rng.choice(["x", "y", None], 2000), dtype="string")})
    df.loc[::7, "a"] = np.nan
    assert count_duplicate_rows(df) == int(df.duplicated().sum()) > 0
    assert count_duplicate_rows(df.drop_duplicates()) == 0
    assert count_duplicate_rows(df.iloc[:0]) == 0


def test_duplicate_rows_found_through_key_columns_are_exact():
    import pandas as pd

    from magsurvey.io.tabular import count_duplicate_rows

    rng = np.random.default_rng(5)
    df = pd.DataFrame({"x": rng.integers(0, 5, 5000).astype(float), "y": rng.integers(0, 4, 5000).astype(float),
                       "f": rng.integers(0, 3, 5000).astype(float), "z": rng.integers(0, 2, 5000)})
    df.loc[::9, "x"] = np.nan
    assert count_duplicate_rows(df, key=["x", "y"]) == count_duplicate_rows(df) == int(df.duplicated().sum())


def test_a_quick_check_reads_only_the_head_of_a_large_file(tmp_path):
    import pandas as pd

    path = tmp_path / "big.csv"
    pd.DataFrame({"x": np.arange(5000.0), "y": 0.0, "tmi": 50000.0}).to_csv(path, index=False)
    spec = ImportSpec(path=str(path), roles={"x": "x", "y": "y", "field": "tmi"}, field_kind="total_field")
    ds, rep = read_table(spec, max_bytes=4000)
    assert rep.sampled and rep.sha256 == "" and 0 < rep.n_records < 5000 and rep.file_bytes > rep.bytes_read
    assert rep.notes[0].startswith("Quick check: only the first")
    full, rep2 = read_table(spec)
    assert not rep2.sampled and rep2.n_records == 5000 and len(rep2.sha256) == 64
    dat = write_set(tmp_path / "g", "s", STANDARD_DFN, standard_dat() * 40)
    _, rep3 = read_table(ImportSpec(path=str(dat), roles={"field": "MAG"}, field_kind="total_field"), max_bytes=1500)
    assert rep3.sampled and rep3.sha256 == "" and rep3.n_records < 200


def test_a_byte_budget_that_ends_at_the_end_of_the_file_reads_every_record(tmp_path):
    d = parse_dfn(STANDARD_DFN)
    body = standard_dat().rstrip("\n")  # no newline after the last record
    dat = write_set(tmp_path, "s", STANDARD_DFN, body)
    whole = aseg_gdf.read_dat_file(dat, d)
    exact = aseg_gdf.read_dat_file(dat, d, max_bytes=dat.stat().st_size, chunk_bytes=64)
    assert not exact.sampled and len(exact.frame) == len(whole.frame) == 5 and exact.sha256 == whole.sha256
    head = aseg_gdf.read_dat_file(dat, d, max_bytes=300, chunk_bytes=64)
    assert head.sampled and head.sha256 == "" and len(head.frame) < 5
