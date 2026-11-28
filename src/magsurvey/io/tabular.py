"""Import of delimited text survey data (CSV / TXT / XYZ).

Guarantees
----------
* The raw file is never modified; its SHA-256 is recorded.
* Every imported record keeps its source file line number (``_source_line``).
* Malformed records (wrong number of fields) are **excluded and reported** with
  their line numbers; non-numeric values in numeric columns become NaN and are
  **reported**.
* Possible numeric no-data sentinels (e.g. -9999, 1e30) are **reported but not
  converted** unless the user lists them in ``nodata_values``.
* Unit and time conversions create *new* columns (``<name>_nT``, ``_time_utc``);
  the original columns are kept unchanged.
* Nothing about CRS, units, time zone or field kind is assumed: undeclared
  metadata is flagged in the report.
"""

from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from magsurvey.core.dataset import (
    ColumnRoles,
    Corrections,
    DatasetMeta,
    FieldKind,
    Provenance,
    SurveyDataset,
)
from magsurvey.core.errors import ImportFormatError, MetadataError, ParameterError
from magsurvey.core.units import field_unit_factor, normalise_unit_name
from magsurvey.io import crs as crsmod
from magsurvey.io.sniff import COMMENT_PREFIXES, LINE_TAG_RE, decode_bytes, sniff_text

DEFAULT_NODATA_TOKENS = ("", "*", "NA", "N/A", "NaN", "nan", "NAN", "NULL", "null", "None", "-")
SUSPECT_SENTINELS = (-9999.0, -99999.0, 99999.0, 9999.0, -999.0, 1e30, -1e30, 1e32, -1e32,
                     -9999.99, 99999.99, -99999.99)
NUMERIC_ROLES = ("x", "y", "lon", "lat", "field", "elevation")
TIME_KINDS = ("auto", "datetime", "time_of_day", "seconds_of_day", "decimal_hours", "none")


@dataclass
class ImportSpec:
    """All choices made when importing a table (stored verbatim in provenance)."""

    path: str
    delimiter: str = "auto"  # auto | , | ; | \t | | | whitespace
    header_line: int | str | None = "auto"  # 1-based file line, "auto", or None (no header)
    column_names: list[str] | None = None
    roles: dict[str, str] = field(default_factory=dict)
    crs: str | None = None
    field_unit: str = "nT"
    field_kind: str = "unknown"
    nodata_values: list[str] = field(default_factory=list)
    time_kind: str = "auto"
    time_format: str | None = None
    time_zone: str | None = None
    date_column: str | None = None
    survey_date: str | None = None
    handle_midnight_rollover: bool = True
    elevation_unit: str = "m"
    name: str | None = None
    survey: dict[str, Any] = field(default_factory=dict)
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ImportSpec":
        return cls(**d)


@dataclass
class ImportReport:
    path: str
    sha256: str
    encoding: str
    delimiter: str
    header_line: int | None
    n_lines_total: int = 0
    n_records: int = 0
    n_comment_lines: int = 0
    n_line_tags: int = 0
    n_malformed: int = 0
    malformed: list[dict[str, Any]] = field(default_factory=list)
    missing_by_column: dict[str, int] = field(default_factory=dict)
    non_numeric: dict[str, dict[str, Any]] = field(default_factory=dict)
    duplicate_rows: int = 0
    duplicate_coordinates: int = 0
    possible_sentinels: dict[str, dict[str, int]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    #: Declarations contradicted by the data (e.g. "absolute total field" with values near 0 nT).
    declaration_conflicts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def summary_lines(self) -> list[str]:
        out = [
            f"File: {self.path}",
            f"SHA-256: {self.sha256}",
            f"Records imported: {self.n_records} (of {self.n_lines_total} lines; "
            f"{self.n_comment_lines} comment, {self.n_line_tags} line tags)",
            f"Malformed records excluded: {self.n_malformed}",
            f"Duplicate rows: {self.duplicate_rows}; duplicate coordinates: {self.duplicate_coordinates}",
        ]
        for col, n in self.missing_by_column.items():
            if n:
                out.append(f"Missing values in '{col}': {n}")
        for col, info in self.non_numeric.items():
            out.append(f"Non-numeric values in numeric column '{col}': {info['count']} "
                       f"(first at lines {info['first_lines']})")
        for col, s in self.possible_sentinels.items():
            out.append(f"Possible no-data sentinel(s) in '{col}' (NOT converted): {s}")
        out += [f"WARNING: {w}" for w in self.warnings]
        out += [f"ASSUMPTION: {a}" for a in self.assumptions]
        return out


def field_kind_conflict(kind: FieldKind, values: np.ndarray) -> str | None:
    """Message if a declared field kind is contradicted by the values (in nT).

    Earth's total field is about 22 000-67 000 nT everywhere, so absolute readings
    have medians in that range while anomalies are centred within a few thousand
    nT of zero. Returns None when the declaration is plausible or undeclared.
    """
    v = np.asarray(values, float)
    if kind == FieldKind.UNKNOWN or not np.isfinite(v).any():
        return None
    med = float(np.nanmedian(v))
    earth_like = 15000.0 <= med <= 75000.0
    if kind == FieldKind.TOTAL_FIELD and not earth_like:
        return (f"Values are declared as ABSOLUTE total field, but their median is {med:.4g} nT; Earth's total field "
                "is about 22 000-67 000 nT. These look like anomaly values (main field already removed): declare "
                "them as 'Total-field anomaly' unless you are sure.")
    if kind in (FieldKind.ANOMALY, FieldKind.RESIDUAL, FieldKind.REGIONAL) and earth_like:
        return (f"Values are declared as '{kind.value}', but their median is {med:.4g} nT, in the range of Earth's "
                "total field. These look like absolute readings that still contain the main field.")
    return None


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Time handling
# ---------------------------------------------------------------------------

_TOD_RE = re.compile(r"^\s*\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\s*$")


def parse_times(
    values: pd.Series,
    *,
    kind: str = "auto",
    fmt: str | None = None,
    time_zone: str | None = None,
    dates: pd.Series | None = None,
    survey_date: str | None = None,
    handle_midnight_rollover: bool = True,
) -> tuple[pd.Series, list[str]]:
    """Parse a time column into datetimes. Returns (series, notes).

    If ``time_zone`` is given, naive times are interpreted in that zone and the
    result is converted to UTC (tz-aware). Otherwise the result is naive and a
    note says so. Numeric time columns are ambiguous (seconds? hours? GPS
    seconds?) and require an explicit ``kind``.
    """
    notes: list[str] = []
    if kind not in TIME_KINDS:
        raise ParameterError(f"time kind must be one of {TIME_KINDS}")
    s = values.astype("string").str.strip()
    numeric = pd.to_numeric(s, errors="coerce")
    if kind == "auto":
        sample = s.dropna().head(50)
        if numeric.notna().mean() > 0.95:
            raise MetadataError(
                "The time column is numeric. Its meaning is ambiguous (seconds of day, decimal "
                "hours, GPS seconds...). Choose the time format explicitly."
            )
        if len(sample) and sample.map(lambda v: bool(_TOD_RE.match(v))).all():
            kind = "time_of_day"
        else:
            kind = "datetime"
        notes.append(f"Time format detected as '{kind}'.")

    def base_dates() -> pd.Series:
        if dates is not None:
            d = pd.to_datetime(dates.astype("string"), errors="coerce")
            if d.isna().any():
                notes.append(f"{int(d.isna().sum())} unparseable date value(s) -> NaT.")
            return d.dt.normalize()
        if survey_date:
            return pd.Series(pd.Timestamp(survey_date).normalize(), index=values.index)
        raise MetadataError(
            "Times are given as time-of-day only. Provide the survey date (or a date column) "
            "so that absolute times can be formed."
        )

    if kind == "datetime":
        t = pd.to_datetime(s, format=fmt, errors="coerce", utc=False)
    elif kind in ("time_of_day", "seconds_of_day", "decimal_hours"):
        if kind == "time_of_day":
            if fmt:
                tod = pd.to_datetime(s, format=fmt, errors="coerce")
                delta = tod - tod.dt.normalize()
            else:
                delta = pd.to_timedelta(s.where(s.str.count(":") != 1, s + ":00"), errors="coerce")
        elif kind == "seconds_of_day":
            delta = pd.to_timedelta(numeric, unit="s")
        else:
            delta = pd.to_timedelta(numeric * 3600.0, unit="s")
        d = base_dates()
        if handle_midnight_rollover and dates is None:
            secs = delta.dt.total_seconds().to_numpy()
            back = np.zeros(secs.size, dtype=int)
            if secs.size > 1:
                jumps = np.diff(secs) < -12 * 3600
                back[1:] = np.cumsum(jumps)
                if jumps.any():
                    notes.append(f"Midnight rollover detected {int(jumps.sum())} time(s); dates advanced.")
            d = d + pd.to_timedelta(back, unit="D")
        t = d + delta
    elif kind == "none":
        return pd.Series(pd.NaT, index=values.index), notes
    else:  # pragma: no cover
        raise ParameterError(kind)

    n_bad = int(t.isna().sum() - s.isna().sum())
    if n_bad > 0:
        notes.append(f"{n_bad} time value(s) could not be parsed -> NaT.")
    tz_aware = isinstance(t.dtype, pd.DatetimeTZDtype)
    if tz_aware:
        if time_zone:
            notes.append("Times carry their own UTC offset; the declared time zone was not applied.")
        t = t.dt.tz_convert("UTC")
    elif time_zone:
        try:
            t = t.dt.tz_localize(time_zone, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
        except Exception as exc:  # invalid zone name
            raise MetadataError(f"Unknown time zone {time_zone!r} (use e.g. 'UTC', 'Africa/Lagos', 'Etc/GMT-1').") from exc
        notes.append(f"Times interpreted in time zone '{time_zone}' and converted to UTC.")
    else:
        notes.append("No time zone declared: times stored as naive (zone unknown).")
    return t, notes


# ---------------------------------------------------------------------------
# Main reader
# ---------------------------------------------------------------------------


def _convert_numeric(series: pd.Series, line_numbers: np.ndarray, nodata: set[str],
                     nodata_numbers: tuple[float, ...] = ()):
    """Convert to float. Text tokens in ``nodata`` and values numerically equal to
    any of ``nodata_numbers`` (so '500' matches '500.000') become NaN."""
    s = series.astype("string").str.strip()
    is_nodata = s.isna() | s.isin(nodata)
    num = pd.to_numeric(s.where(~is_nodata), errors="coerce")
    bad = num.isna() & ~is_nodata
    if nodata_numbers:
        hit = np.zeros(len(num), dtype=bool)
        vals = num.to_numpy(float)
        for nv in nodata_numbers:
            hit |= np.isclose(vals, nv, rtol=0.0, atol=1e-9 * max(1.0, abs(nv)))
        num = num.mask(hit)
        is_nodata = is_nodata | pd.Series(hit, index=num.index)
    return num.astype(float), bad.to_numpy(), int(is_nodata.sum())


def repeated_extreme(values: np.ndarray, min_fraction: float = 0.005) -> tuple[float, int] | None:
    """A value that repeats far more often than any other AND sits at the column's
    minimum or maximum — the signature of a no-data marker or clipping (e.g. 500.000
    in thousands of records of an otherwise continuous anomaly). Returns
    (value, count) or None. Columns with few distinct values (codes) are ignored."""
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    if v.size < 50:
        return None
    uniq, counts = np.unique(v, return_counts=True)
    if uniq.size < 20:
        return None
    k = int(np.argmax(counts))
    top, n_top = float(uniq[k]), int(counts[k])
    typical = float(np.median(counts))
    if n_top >= max(10, min_fraction * v.size) and n_top >= 20 * typical and top in (uniq[0], uniq[-1]):
        return top, n_top
    return None


def read_table(spec: ImportSpec | dict[str, Any]) -> tuple[SurveyDataset, ImportReport]:
    """Import a delimited text survey file according to ``spec``."""
    if isinstance(spec, dict):
        spec = ImportSpec.from_dict(spec)
    path = Path(spec.path)
    if not path.is_file():
        raise ImportFormatError(f"File not found: {path}")
    raw = path.read_bytes()
    text, encoding = decode_bytes(raw)
    sniff = sniff_text(text, str(path), encoding)

    delimiter = sniff.delimiter if spec.delimiter == "auto" else spec.delimiter
    if delimiter == "\\t":
        delimiter = "\t"
    header_line = sniff.header_line if spec.header_line == "auto" else spec.header_line
    report = ImportReport(path=str(path), sha256=hashlib.sha256(raw).hexdigest(), encoding=encoding,
                          delimiter=delimiter, header_line=header_line)
    report.notes.extend(sniff.notes)

    lines = text.splitlines()
    report.n_lines_total = len(lines)
    if header_line is not None:
        hdr = lines[int(header_line) - 1].strip().lstrip("#/% ").strip()
        columns = (hdr.split() if delimiter == "whitespace"
                   else next(csv.reader([hdr], delimiter=delimiter, skipinitialspace=True)))
        columns = [c.strip() for c in columns]
    elif spec.column_names:
        columns = list(spec.column_names)
    else:
        columns = sniff.columns
    if spec.column_names and header_line is not None:
        if len(spec.column_names) != len(columns):
            raise ParameterError("column_names length does not match the header")
        columns = list(spec.column_names)
    if not columns:
        raise ImportFormatError("Could not determine the columns of the file.")
    if len(set(columns)) != len(columns):
        raise ImportFormatError(f"Duplicate column names in header: {columns}")
    ncol = len(columns)

    good_lines: list[str] = []
    good_numbers: list[int] = []
    tag_line: list[str | None] = []
    tag_type: list[str | None] = []
    cur_tag: str | None = None
    cur_type: str | None = None
    for i, ln in enumerate(lines, start=1):
        s = ln.strip()
        if not s or (header_line is not None and i == int(header_line)):
            continue
        m = LINE_TAG_RE.match(s)
        if m:
            report.n_line_tags += 1
            cur_type = m.group(1).lower()
            cur_tag = m.group(2)
            continue
        if s.startswith(COMMENT_PREFIXES):
            report.n_comment_lines += 1
            continue
        good_lines.append(ln)
        good_numbers.append(i)
        tag_line.append(cur_tag)
        tag_type.append(cur_type)

    if delimiter == "whitespace":
        tokens = [ln.split() for ln in good_lines]
    else:
        tokens = list(csv.reader(good_lines, delimiter=delimiter, skipinitialspace=True))
    keep_rows = []
    for row, num, ln in zip(tokens, good_numbers, good_lines):
        if len(row) == ncol:
            keep_rows.append(True)
        else:
            keep_rows.append(False)
            report.n_malformed += 1
            if len(report.malformed) < 1000:
                report.malformed.append({"line": num, "reason": f"expected {ncol} fields, found {len(row)}",
                                         "text": ln[:120]})
    keep = np.array(keep_rows, dtype=bool)
    rows = [r for r, k in zip(tokens, keep_rows) if k]
    df = pd.DataFrame(rows, columns=columns, dtype="string")
    line_numbers = np.asarray(good_numbers)[keep] if len(good_numbers) else np.array([], int)
    df["_source_line"] = line_numbers.astype(np.int64)
    if report.n_line_tags:
        tl = pd.Series(np.asarray(tag_line, dtype=object)[keep])
        tt = pd.Series(np.asarray(tag_type, dtype=object)[keep])
        tag_col = "line" if "line" not in df.columns else "line_tag"
        df[tag_col] = tl.to_numpy()
        df["line_type"] = tt.replace({"trend": "line"}).to_numpy()
    report.n_records = len(df)
    if report.n_records == 0:
        raise ImportFormatError("No valid data records were found in the file.")

    # ---- roles ----------------------------------------------------------------
    roles_d = dict(spec.roles or {})
    if report.n_line_tags and "line" not in roles_d:
        roles_d["line"] = "line" if "line" in df.columns and "line_tag" not in df.columns else "line_tag"
        roles_d.setdefault("line_type", "line_type")
        report.notes.append(f"Line identifiers taken from the file's line tags (column '{roles_d['line']}').")
    for role, col in roles_d.items():
        if col is not None and col not in df.columns:
            raise ParameterError(f"Column '{col}' mapped to role '{role}' is not in the file: {columns}")

    nodata = set(DEFAULT_NODATA_TOKENS) | {str(v).strip() for v in spec.nodata_values}
    nodata_numbers = []
    for tok in spec.nodata_values:
        try:
            nodata_numbers.append(float(str(tok).strip()))
        except ValueError:
            pass
    numeric_cols = {roles_d[r] for r in NUMERIC_ROLES if roles_d.get(r)}
    exclude = {roles_d.get("time"), roles_d.get("line"), roles_d.get("line_type"), roles_d.get("station"),
               spec.date_column, "_source_line"}
    for col in df.columns:
        if col in exclude:
            continue
        num, bad, n_missing = _convert_numeric(df[col], line_numbers, nodata, tuple(nodata_numbers))
        if col in numeric_cols or bad.mean() < 0.05:
            df[col] = num
            report.missing_by_column[col] = int(n_missing)
            if bad.any():
                report.non_numeric[col] = {"count": int(bad.sum()),
                                           "first_lines": [int(v) for v in line_numbers[bad][:10]]}
            vals = num.to_numpy()
            sentinels = {}
            for sv in SUSPECT_SENTINELS:
                n = int(np.sum(vals == sv))
                if n:
                    sentinels[repr(sv)] = n
            rep_ext = repeated_extreme(vals)
            if rep_ext and repr(rep_ext[0]) not in sentinels:
                sentinels[repr(rep_ext[0])] = rep_ext[1]
            if sentinels:
                report.possible_sentinels[col] = sentinels
    for col in (roles_d.get("line"), roles_d.get("station")):
        if col and col in df.columns:
            num = pd.to_numeric(df[col], errors="coerce")
            if num.notna().all() and np.all(np.mod(num, 1) == 0):
                df[col] = num.astype(np.int64)

    # ---- units ------------------------------------------------------------------
    field_col = roles_d.get("field")
    if field_col:
        factor = field_unit_factor(spec.field_unit)
        if factor != 1.0:
            new = f"{field_col}_nT"
            df[new] = df[field_col] * factor
            roles_d["field"] = new
            report.notes.append(f"Field column '{field_col}' converted from {spec.field_unit} to nT "
                                f"(x{factor:g}) into new column '{new}'.")
    else:
        report.warnings.append("No magnetic field column mapped.")
    elev_col = roles_d.get("elevation")
    if elev_col and normalise_unit_name(spec.elevation_unit) in ("ft", "foot", "feet"):
        new = f"{elev_col}_m"
        df[new] = df[elev_col] * 0.3048
        roles_d["elevation"] = new
        report.notes.append(f"Elevation column converted from feet to metres into '{new}'.")

    # ---- time -------------------------------------------------------------------
    time_col = roles_d.get("time")
    if time_col and spec.time_kind != "none":
        dates = df[spec.date_column] if spec.date_column else None
        t, tnotes = parse_times(df[time_col], kind=spec.time_kind, fmt=spec.time_format,
                                time_zone=spec.time_zone, dates=dates, survey_date=spec.survey_date,
                                handle_midnight_rollover=spec.handle_midnight_rollover)
        df["_time"] = t.to_numpy() if not isinstance(t.dtype, pd.DatetimeTZDtype) else t
        roles_d["time"] = "_time"
        report.notes.extend(tnotes)
        if not spec.time_zone and not isinstance(t.dtype, pd.DatetimeTZDtype):
            report.assumptions.append("Time zone not declared; time differences are valid but absolute "
                                      "UTC times are unknown.")

    # ---- CRS & coordinates ---------------------------------------------------------
    crs_obj = crsmod.parse_crs(spec.crs)
    crs_str = crsmod.crs_to_string(crs_obj)
    xy_unit = crsmod.xy_unit(crs_obj)
    if crs_obj is None and roles_d.get("x") and roles_d.get("y"):
        report.warnings.append(
            "No coordinate reference system declared. Coordinates are treated as local Cartesian "
            "with unknown units; IGRF removal and georeferenced export are unavailable until a CRS is set."
        )
    if roles_d.get("x") and roles_d.get("y"):
        x = df[roles_d["x"]].to_numpy(float)
        y = df[roles_d["y"]].to_numpy(float)
        if crs_obj is not None and not crs_obj.is_geographic and crsmod.looks_geographic(x, y):
            report.warnings.append("x/y values look like geographic degrees but the declared CRS is "
                                   "projected. Check the CRS.")
        if crs_obj is None and crsmod.looks_geographic(x, y):
            report.warnings.append("x/y values look like longitude/latitude in degrees. If so, declare "
                                   "EPSG:4326 and project to a metric CRS before gridding.")
        if crs_obj is not None and crs_obj.is_geographic:
            roles_d.setdefault("lon", roles_d["x"])
            roles_d.setdefault("lat", roles_d["y"])
        report.duplicate_coordinates = int(pd.DataFrame({"x": x, "y": y}).dropna().duplicated().sum())
        from magsurvey.gridding.lattice import looks_like_grid_export, regular_lattice

        lat = regular_lattice(x, y) if len(x) >= 50 else None
        if looks_like_grid_export(lat):
            report.notes.append(
                f"The points lie on a regular {lat['dx']:g} x {lat['dy']:g} lattice ({lat['nx']} x {lat['ny']} "
                f"nodes, {lat['filled_fraction']:.0%} filled): this looks like a GRID exported as points. After "
                "import, use Gridding -> 'Grid from regularly spaced points (exact)' rather than interpolating again.")
    elif roles_d.get("lon") and roles_d.get("lat"):
        if crs_obj is None:
            crs_str, xy_unit = "EPSG:4326", "degree"
            report.assumptions.append("Longitude/latitude columns mapped without a CRS: WGS 84 (EPSG:4326) "
                                      "assumed for them. Change it if they use another datum.")
    else:
        report.warnings.append("No coordinate columns mapped (x/y or lon/lat).")
    if roles_d.get("lon") and roles_d.get("lat"):
        report.warnings.extend(crsmod.validate_lonlat(df[roles_d["lon"]], df[roles_d["lat"]]))
        if not (roles_d.get("x") and roles_d.get("y")) or crs_obj is not None and crs_obj.is_geographic:
            from magsurvey.gridding.lattice import GRID_EXPORT_MIN_FILL, regular_lattice

            lo = df[roles_d["lon"]].to_numpy(float)
            la = df[roles_d["lat"]].to_numpy(float)
            glat = regular_lattice(lo, la) if len(lo) >= 50 else None
            if glat is not None and glat["filled_fraction"] >= GRID_EXPORT_MIN_FILL:
                km = glat["dy"] * 111.32
                report.notes.append(
                    f"The points lie on a regular {glat['dx']:g}° x {glat['dy']:g}° longitude/latitude lattice "
                    f"({glat['nx']} x {glat['ny']} nodes, {glat['filled_fraction']:.0%} filled): a GRID in geographic "
                    "coordinates. Degrees are not metric, so derivatives and filters need it re-gridded in a projected "
                    f"CRS: run 'Project coordinates' (e.g. auto_utm) and then 'Grid survey data' with a cell of about "
                    f"{km:.3g} km (the node spacing).")

    data_cols = [c for c in df.columns if c != "_source_line"]
    report.duplicate_rows = int(df[data_cols].duplicated().sum())

    try:
        kind = FieldKind(spec.field_kind)
    except ValueError:
        raise ParameterError(f"Unknown field kind {spec.field_kind!r}; use one of {[k.value for k in FieldKind]}")
    if kind == FieldKind.UNKNOWN:
        report.warnings.append("The nature of the magnetic values (absolute total field vs anomaly) was not "
                               "declared. Main-field (IGRF) removal will be refused until it is.")
    fcol_nt = roles_d.get("field")
    if fcol_nt:
        msg = field_kind_conflict(kind, pd.to_numeric(df[fcol_nt], errors="coerce").to_numpy(float))
        if msg:
            report.declaration_conflicts.append(msg)
            report.warnings.append(msg)
    corrections: tuple[str, ...] = ()
    if field_col and field_unit_factor(spec.field_unit) != 1.0:
        corrections = (Corrections.UNIT_CONVERSION,)

    roles = ColumnRoles.from_dict(roles_d)
    prov = Provenance(operation="io.import_table", parameters=spec.to_dict(), parents=())
    meta = DatasetMeta(
        name=spec.name or path.stem,
        field_kind=kind,
        field_unit="nT",
        quantity=kind.description,
        crs=crs_str,
        xy_unit=xy_unit,
        corrections=corrections,
        description=spec.description,
        time_zone=spec.time_zone if time_col else None,
        survey=dict(spec.survey or {}),
        provenance=prov,
        extra={"source_file": path.name, "source_sha256": report.sha256, "import_report": report.to_dict()},
    )
    return SurveyDataset(data=df.reset_index(drop=True), roles=roles, meta=meta), report


def dataframe_to_dataset(
    df: pd.DataFrame, roles: dict[str, str], *, name: str, field_kind: str = "unknown",
    crs: str | None = None, **meta_kw,
) -> SurveyDataset:
    """Wrap an in-memory DataFrame (e.g. from a notebook) as a dataset."""
    crs_obj = crsmod.parse_crs(crs)
    meta = DatasetMeta(name=name, field_kind=FieldKind(field_kind), crs=crsmod.crs_to_string(crs_obj),
                       xy_unit=crsmod.xy_unit(crs_obj),
                       provenance=Provenance(operation="io.from_dataframe", parameters={"roles": roles}),
                       **meta_kw)
    return SurveyDataset(data=df.copy(), roles=ColumnRoles.from_dict(roles), meta=meta)
