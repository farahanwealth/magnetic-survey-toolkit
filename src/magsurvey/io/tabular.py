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
from magsurvey.io import aseg_gdf, geosoft_gdb
from magsurvey.io import crs as crsmod
from magsurvey.io.sniff import COMMENT_PREFIXES, LINE_TAG_RE, decode_bytes, sniff_text

DEFAULT_NODATA_TOKENS = ("", "*", "NA", "N/A", "NaN", "nan", "NAN", "NULL", "null", "None", "-")
SUSPECT_SENTINELS = (-9999.0, -99999.0, 99999.0, 9999.0, -999.0, 1e30, -1e30, 1e32, -1e32,
                     -9999.99, 99999.99, -99999.99)
NUMERIC_ROLES = ("x", "y", "lon", "lat", "field", "elevation")
TIME_KINDS = ("auto", "datetime", "time_of_day", "seconds_of_day", "decimal_hours", "none")
#: File layouts the importer reads. "auto" picks ASEG-GDF2 when a .dat/.dfn pair exists and
#: the Geosoft reader when the file starts as a Geosoft database does.
FORMATS = ("auto", "delimited", "aseg_gdf2", "geosoft_gdb")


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
    format: str = "auto"  # auto | delimited | aseg_gdf2 | geosoft_gdb
    #: Columns to import (None = all). Columns given a role, and the date column,
    #: are always imported. For ASEG-GDF2 the others are not even read, which
    #: saves time and memory on large files.
    columns: list[str] | None = None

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
    #: x/y compared with longitude/latitude in the declared CRS (see crs.xy_lonlat_check), or None.
    crs_check: dict[str, Any] | None = None
    #: Only the head of the file was read (a quick check of a large file, ``max_bytes``).
    sampled: bool = False
    bytes_read: int | None = None
    file_bytes: int | None = None
    #: Records in the whole file, when its header gives it (Geosoft databases) and only part was read.
    total_records: int | None = None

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
            d = _numeric_dates(dates)
            if d is None:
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


def _numeric_dates(dates: pd.Series) -> pd.Series | None:
    """Dates held as whole numbers (20230522, as an ASEG-GDF2 I8 field is read)
    -> datetime64, parsed once per distinct value; None if not such numbers."""
    if not (pd.api.types.is_float_dtype(dates.dtype) or pd.api.types.is_integer_dtype(dates.dtype)):
        return None
    v = dates.to_numpy(float)
    ok = np.isfinite(v)
    if not ok.any() or np.any(np.mod(v[ok], 1) != 0):
        return None
    cat = dates.astype("category")
    labels = [str(int(c)) for c in cat.cat.categories]
    parsed = pd.to_datetime(pd.Index(labels), errors="coerce").to_numpy()
    codes = cat.cat.codes.to_numpy()
    out = np.full(len(codes), np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    out[codes >= 0] = parsed[codes[codes >= 0]]
    return pd.Series(out, index=dates.index)


def _convert_numeric(series: pd.Series, line_numbers: np.ndarray, nodata: set[str],
                     nodata_numbers: tuple[float, ...] = ()):
    """Convert to float. Text tokens in ``nodata`` and values numerically equal to
    any of ``nodata_numbers`` (so '500' matches '500.000') become NaN."""
    if pd.api.types.is_float_dtype(series.dtype) or pd.api.types.is_integer_dtype(series.dtype):
        num = series.astype(float)  # already numbers (e.g. read from an ASEG-GDF2 file)
        is_nodata = num.isna()
        bad = pd.Series(np.zeros(len(num), dtype=bool), index=num.index)
    else:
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


def count_duplicate_rows(df: pd.DataFrame, key: list[str] | None = None) -> int:
    """Rows identical to an earlier row (as ``df.duplicated().sum()``).

    Rows are hashed first, on the ``key`` columns if given (rows identical in
    every column are identical in those), and only rows whose hash repeats are
    compared in full. The count is exact without comparing every column of
    millions of rows.
    """
    if df.empty or not len(df.columns):
        return 0
    cols = [c for c in (key or []) if c in df.columns] or list(df.columns)
    h = pd.util.hash_pandas_object(df[cols], index=False).to_numpy()
    candidates = pd.Series(h).duplicated(keep=False).to_numpy()
    if not candidates.any():
        return 0
    return int(df.loc[candidates].duplicated().sum())


def repeated_extreme(values: np.ndarray, min_fraction: float = 0.005,
                     isolated: bool = False) -> tuple[float, int] | None:
    """A value that repeats far more often than any other AND sits at the column's
    minimum or maximum — the signature of a no-data marker or clipping (e.g. 500.000
    in thousands of records of an otherwise continuous anomaly). Returns
    (value, count) or None. Columns with few distinct values (codes) are ignored.

    ``isolated``: report the value only if a gap of at least 10 % of the other
    values' range separates it from them. Used for coordinates, where a no-data
    marker lies far outside the survey, while a straight survey line at the edge of
    the area repeats its coordinate legitimately."""
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    if v.size < 50:
        return None
    need = max(10, min_fraction * v.size)
    if np.sum(v == v.min()) < need and np.sum(v == v.max()) < need:
        return None  # neither extreme repeats enough (spares sorting large columns)
    uniq, counts = np.unique(v, return_counts=True)
    if uniq.size < 20:
        return None
    k = int(np.argmax(counts))
    top, n_top = float(uniq[k]), int(counts[k])
    typical = float(np.median(counts))
    if n_top >= max(10, min_fraction * v.size) and n_top >= 20 * typical and top in (uniq[0], uniq[-1]):
        if isolated:
            rest = uniq[1:] if top == uniq[0] else uniq[:-1]
            gap = rest[0] - top if top == uniq[0] else top - rest[-1]
            if gap < 0.1 * (rest[-1] - rest[0]):
                return None
        return top, n_top
    return None


def resolve_format(fmt: str, path: str | Path) -> str:
    """``auto`` -> ``geosoft_gdb`` for a Geosoft database, ``aseg_gdf2`` when a matching
    ``.dfn``/``.dat`` pair exists, else ``delimited``."""
    if fmt not in FORMATS:
        raise ParameterError(f"Unknown file format {fmt!r}; use one of {FORMATS}")
    if fmt == "auto":
        if geosoft_gdb.is_geosoft_gdb(path):
            return "geosoft_gdb"
        return "aseg_gdf2" if aseg_gdf.is_aseg_gdf(path) else "delimited"
    return fmt


def _tokenise_gdb(path: Path, spec: ImportSpec, progress=None, max_bytes: int | None = None):
    """Read a Geosoft database: one column per channel, all lines one after the other.

    Values are stored as numbers, so nothing is converted from text. Returns the same
    items as :func:`_tokenise_gdf`.
    """
    roles = {r: c for r, c in (spec.roles or {}).items() if c}
    with geosoft_gdb.GeosoftDatabase(path) as db:
        names = db.column_names(aseg_gdf.MAX_ARRAY_COLUMNS)
        rename: dict[str, str] = {}
        if spec.column_names:
            if len(spec.column_names) != len(names):
                raise ParameterError(f"column_names has {len(spec.column_names)} names; the database has {len(names)} "
                                     f"channels: {names}")
            rename = dict(zip(names, spec.column_names))
        back = {v: k for k, v in rename.items()}
        wanted = None
        if spec.columns is not None:
            needed = set(spec.columns) | set(roles.values()) | ({spec.date_column} if spec.date_column else set())
            wanted = [c for c in names if rename.get(c, c) in needed]
        anchor = [back.get(roles[r], roles[r]) for r in ("x", "y", "lon", "lat") if r in roles]
        if not anchor:  # no positions chosen yet (a preview): the database says which channels they are
            anchor = [c for cs in db.coordinate_systems() for c in (cs.x, cs.y)]
        # a quick check reads whole lines up to about max_bytes of 8-byte values
        n_cols = max(1, len(names if wanted is None else wanted))
        limit = None if max_bytes is None else max(1000, max_bytes // (8 * n_cols))
        t = db.table(wanted, max_rows=limit, max_array=aseg_gdf.MAX_ARRAY_COLUMNS, anchor=anchor, progress=progress)
        systems = db.coordinate_systems()
        n_channels, compression = len(db.channels), {0: "none", 1: "speed", 2: "size"}.get(db.compression, "?")
    report = ImportReport(path=str(path), sha256="" if t.sampled else sha256_file(path), encoding="binary",
                          delimiter="geosoft", header_line=None)
    size = path.stat().st_size
    report.sampled, report.file_bytes = t.sampled, size
    report.bytes_read = int(size * len(t.frame) / t.total_rows) if t.total_rows else size
    report.total_records = t.total_rows
    report.n_lines_total = t.total_rows
    report.notes.append(f"Geosoft database: {n_channels} channels, {t.n_lines} line(s) read, {t.total_rows:,} records "
                        f"(compression: {compression}).")
    report.notes.extend(t.notes)
    report.warnings.extend(t.warnings)
    hint = gdb_crs_hint(systems, roles.get("x"), roles.get("y"))
    report.notes.append(hint["message"])
    df, info = t.frame, t.column_info
    if rename:
        df = df.rename(columns=rename)
        info = {rename.get(k, k): v for k, v in info.items()}
    converted = {rename.get(c, c): (n, None) for c, n in t.missing.items()}
    roles_new = {"line": t.line_column, "line_type": t.type_column}
    extra = {"format": "Geosoft GDB", "gdb_columns": info, "gdb_crs_hint": hint, "gdb_roles": roles_new}
    return df, df["_source_line"].to_numpy(np.int64), report, extra, converted


def gdb_crs_hint(systems, x: str | None, y: str | None) -> dict[str, Any]:
    """What a Geosoft database says about the coordinate system of the chosen x/y channels."""
    if not systems:
        return {"epsg": None, "epsg_name": None, "name": None,
                "message": "The database stores no coordinate system. Declare it from the survey documentation."}
    pick = next((s for s in systems if x and y and (s.x, s.y) == (x, y)), None)
    if pick is None and (x or y):
        listed = "; ".join(f"{s.x}/{s.y}: {s.name}" for s in systems)
        return {"epsg": None, "epsg_name": None, "name": None,
                "message": f"The database stores no coordinate system for the chosen x/y ({x}, {y}). It has: {listed}."}
    pick = pick or next((s for s in systems if " / " in s.name), systems[0])
    if pick.epsg:
        msg = (f"The database gives the coordinate system of {pick.x}/{pick.y} as '{pick.name}' ({pick.epsg}). It is "
               "suggested, not applied: confirm it before importing.")
    else:
        msg = (f"The database gives the coordinate system of {pick.x}/{pick.y} as '{pick.name}' (datum '{pick.datum}'). "
               "It has no exact EPSG name match; declare the matching CRS yourself.")
    return {"epsg": pick.epsg, "epsg_name": pick.epsg_name, "name": pick.name, "x": pick.x, "y": pick.y, "message": msg}


def _tokenise_gdf(path: Path, spec: ImportSpec, progress=None, max_bytes: int | None = None):
    """Read an ASEG-GDF2 ``.dat`` using its ``.dfn``.

    Numeric fields are converted while the file is read (chunk by chunk, see
    :func:`aseg_gdf.read_dat_file`); text fields stay strings. Returns the frame,
    the .dat line numbers, the report, the metadata extras, and for each numeric
    column (missing count, non-numeric info or None).
    """
    dat = aseg_gdf.data_file(path)
    dfn = aseg_gdf.find_dfn(dat)
    if dfn is None:
        raise ImportFormatError(f"No .dfn definition file found next to {dat.name}. ASEG-GDF2 records cannot be "
                                "read without it.")
    dfn_raw = dfn.read_bytes()
    defn = aseg_gdf.parse_dfn(decode_bytes(dfn_raw)[0], str(dfn))
    file_names = aseg_gdf.column_names(defn)
    rename: dict[str, str] = {}
    if spec.column_names:
        if len(spec.column_names) != len(file_names):
            raise ParameterError(f"column_names has {len(spec.column_names)} names; the .dfn defines "
                                 f"{len(file_names)} columns: {file_names}")
        rename = dict(zip(file_names, spec.column_names))
    read_cols = None
    if spec.columns is not None:
        final = [rename.get(c, c) for c in file_names]
        needed = set(spec.columns) | {c for c in (spec.roles or {}).values() if c}
        if spec.date_column:
            needed.add(spec.date_column)
        unknown = sorted(needed - set(final))
        if unknown:
            raise ParameterError(f"Column(s) {unknown} are not in the file; its columns are {final}.")
        read_cols = [c for c in file_names if rename.get(c, c) in needed]
    nodata = frozenset(DEFAULT_NODATA_TOKENS) | {str(v).strip() for v in spec.nodata_values}
    read = aseg_gdf.read_dat_file(dat, defn, columns=read_cols, nodata_tokens=nodata, progress=progress,
                                  max_bytes=max_bytes)
    report = ImportReport(path=str(dat), sha256=read.sha256, encoding=read.encoding,
                          delimiter=read.mode, header_line=None)
    report.sampled, report.bytes_read, report.file_bytes = read.sampled, read.bytes_read, dat.stat().st_size
    report.n_lines_total = read.n_lines_total
    report.n_comment_lines = read.n_comment_lines
    report.n_malformed = read.n_malformed
    report.malformed = read.malformed
    report.notes.append(f"ASEG-GDF2 file set: records in {dat.name}, field definitions in {dfn.name} "
                        f"({len(defn.fields)} fields).")
    report.notes.extend(defn.notes)
    report.notes.extend(read.notes)
    report.warnings.extend(read.warnings)
    hint = aseg_gdf.crs_hint(dat, defn)
    if hint:
        report.notes.append(hint["message"])
        report.warnings.extend(hint.get("conflicts", []))
    else:
        report.notes.append("No PROJ record in the file set: under the ASEG-GDF2 standard the coordinate system is "
                            "then unknown. Declare it from the survey documentation.")
    df = read.frame
    info = dict(read.column_info)
    if rename:
        df = df.rename(columns=rename)
        info = {rename[k]: v for k, v in info.items()}
    converted = {rename.get(c, c): (n, read.non_numeric.get(c)) for c, n in read.missing.items()}
    extra = {"format": "ASEG-GDF2", "source_dfn": dfn.name,
             "source_dfn_sha256": hashlib.sha256(dfn_raw).hexdigest(),
             "gdf_columns": info, "gdf_crs_hint": hint}
    return df, df["_source_line"].to_numpy(np.int64), report, extra, converted


def _tokenise_delimited(path: Path, spec: ImportSpec,
                        max_bytes: int | None = None) -> tuple[pd.DataFrame, np.ndarray, ImportReport]:
    """Split a delimited text file into string columns (malformed records excluded and reported).

    With ``max_bytes`` only the head of a larger file is read (whole lines).
    """
    size = path.stat().st_size
    sampled = max_bytes is not None and size > max_bytes
    if sampled:
        with open(path, "rb") as fh:
            raw = fh.read(max_bytes)
        raw = raw[: raw.rfind(bytes([10])) + 1] or raw
    else:
        raw = path.read_bytes()
    text, encoding = decode_bytes(raw)
    sniff = sniff_text(text, str(path), encoding)

    delimiter = sniff.delimiter if spec.delimiter == "auto" else spec.delimiter
    if delimiter == "\\t":
        delimiter = "\t"
    header_line = sniff.header_line if spec.header_line == "auto" else spec.header_line
    report = ImportReport(path=str(path), sha256="" if sampled else hashlib.sha256(raw).hexdigest(),
                          encoding=encoding, delimiter=delimiter, header_line=header_line,
                          sampled=sampled, bytes_read=len(raw), file_bytes=size)
    # The sniffer's role suggestions were advice for the dialog; the spec now gives
    # the roles. Its header notes apply only if its header and names are used.
    header_from_sniff = spec.header_line == "auto" and not spec.column_names
    report.notes.extend(n for n in sniff.notes
                        if n not in sniff.role_notes and (header_from_sniff or n not in sniff.header_notes))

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
    return df, line_numbers, report


def read_table(spec: ImportSpec | dict[str, Any], progress=None,
               max_bytes: int | None = None) -> tuple[SurveyDataset, ImportReport]:
    """Import a survey file (delimited text, ASEG-GDF2 or a Geosoft database) according to ``spec``.

    ``progress(fraction, message)``, if given, is called while a large ASEG-GDF2
    file is read and before the checks that follow. ``max_bytes`` reads only
    about that much of a larger file, for a quick check (``report.sampled``);
    an import reads the whole file.
    """
    if isinstance(spec, dict):
        spec = ImportSpec.from_dict(spec)
    path = Path(spec.path)
    if not path.is_file():
        raise ImportFormatError(f"File not found: {path}")
    fmt = resolve_format(spec.format, path)
    gdf_extra: dict[str, Any] = {}
    converted: dict[str, tuple[int, dict[str, Any] | None]] = {}
    if fmt == "aseg_gdf2":
        reading = (lambda f, m: progress(0.85 * f, m)) if progress else None
        df, line_numbers, report, gdf_extra, converted = _tokenise_gdf(path, spec, reading, max_bytes)
    elif fmt == "geosoft_gdb":
        reading = (lambda f, m: progress(0.85 * f, m)) if progress else None
        df, line_numbers, report, gdf_extra, converted = _tokenise_gdb(path, spec, reading, max_bytes)
    else:
        df, line_numbers, report = _tokenise_delimited(path, spec, max_bytes)
    if report.sampled:
        report.notes.insert(0, f"Quick check: only the first {len(df):,} records were read "
                               f"({report.bytes_read / 1e6:,.0f} MB of {report.file_bytes / 1e6:,.0f} MB). The whole "
                               "file is read and checked when it is imported.")
    if progress:
        progress(0.86, f"Checking {len(df):,} records")
    columns = [c for c in df.columns if c != "_source_line"]
    report.n_records = len(df)
    if report.n_records == 0:
        raise ImportFormatError("No valid data records were found in the file.")

    # ---- roles ----------------------------------------------------------------
    roles_d = dict(spec.roles or {})
    for role, col in gdf_extra.pop("gdb_roles", {}).items():  # lines come from the database's line table
        roles_d.setdefault(role, col)
    if report.n_line_tags and "line" not in roles_d:
        roles_d["line"] = "line" if "line" in df.columns and "line_tag" not in df.columns else "line_tag"
        roles_d.setdefault("line_type", "line_type")
        report.notes.append(f"Line identifiers taken from the file's line tags (column '{roles_d['line']}').")
    for role, col in roles_d.items():
        if col is not None and col not in df.columns:
            raise ParameterError(f"Column '{col}' mapped to role '{role}' is not in the file: {columns}")
    if spec.columns is not None and fmt == "delimited":  # (otherwise the columns were chosen while reading)
        keep = set(spec.columns) | {c for c in roles_d.values() if c} | {spec.date_column, "_source_line"}
        unknown = sorted(set(spec.columns) - set(df.columns))
        if unknown:
            raise ParameterError(f"Column(s) {unknown} are not in the file; its columns are {columns}.")
        dropped = [c for c in df.columns if c not in keep]
        if dropped:
            df = df.drop(columns=dropped)
            report.notes.append(f"{len(columns) - len(dropped)} of the {len(columns)} columns were imported (chosen "
                                f"at import); not imported: {', '.join(dropped)}.")
            columns = [c for c in df.columns if c != "_source_line"]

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
        if col in converted:  # an ASEG-GDF2 numeric field, converted while the file was read
            n_missing, bad_info = converted[col]
            num, _, n_extra = _convert_numeric(df[col], line_numbers, nodata, tuple(nodata_numbers))
            n_missing += n_extra - int(df[col].isna().sum())  # values that match a declared no-data number
            bad = None
        else:
            num, bad, n_missing = _convert_numeric(df[col], line_numbers, nodata, tuple(nodata_numbers))
            bad_info = ({"count": int(bad.sum()), "first_lines": [int(v) for v in line_numbers[bad][:10]]}
                        if bad.any() else None)
        if col in numeric_cols or bad is None or bad.mean() < 0.05:
            df[col] = num
            report.missing_by_column[col] = int(n_missing)
            if bad_info:
                report.non_numeric[col] = bad_info
            vals = num.to_numpy()
            sentinels = {}
            lo, hi = (np.fmin.reduce(vals), np.fmax.reduce(vals)) if vals.size else (np.nan, np.nan)
            for sv in SUSPECT_SENTINELS:
                if lo <= sv <= hi:  # (only values inside the column's range can occur in it)
                    n = int(np.sum(vals == sv))
                    if n:
                        sentinels[repr(sv)] = n
            coord = col in {roles_d.get(r) for r in ("x", "y", "lon", "lat")}
            rep_ext = repeated_extreme(vals, isolated=coord)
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
    if fmt == "aseg_gdf2" and field_col:
        dfn_unit = (gdf_extra["gdf_columns"].get(field_col) or {}).get("unit")
        if dfn_unit:
            key = normalise_unit_name(dfn_unit)
            key = {"gammas": "gamma", "nanoteslas": "nanotesla"}.get(key, key)
            try:
                same = field_unit_factor(key) == field_unit_factor(spec.field_unit)
            except ParameterError:
                same = None
            if same is False:
                report.warnings.append(f"The .dfn gives the unit of '{field_col}' as '{dfn_unit}', but the import "
                                       f"declares '{spec.field_unit}'. Check which is right.")
            elif same is None:
                report.warnings.append(f"The .dfn gives the unit of '{field_col}' as '{dfn_unit}', which is not a "
                                       f"magnetic field unit the toolkit knows; the import declares "
                                       f"'{spec.field_unit}'.")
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
        report.duplicate_coordinates = count_duplicate_rows(pd.DataFrame({"x": x, "y": y}, copy=False).dropna())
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
        if roles_d.get("x") and roles_d.get("y") and crs_obj is not None and not crs_obj.is_geographic:
            chk = crsmod.xy_lonlat_check(df[roles_d["x"]], df[roles_d["y"]], df[roles_d["lon"]],
                                         df[roles_d["lat"]], crs_obj)
            if chk:
                report.crs_check = chk
                (report.notes if chk["verdict"] == "agree" else report.warnings).append(chk["message"])
                if chk["verdict"] == "wrong":  # the declared CRS is contradicted by the file's own lon/lat
                    report.declaration_conflicts.append(chk["message"])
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
    report.duplicate_rows = count_duplicate_rows(
        df[data_cols], key=[roles_d[r] for r in ("x", "y", "lon", "lat", "field") if roles_d.get(r)])
    if progress:
        progress(0.97, "Checks done")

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
        extra={"source_file": Path(report.path).name, "source_sha256": report.sha256,
               "import_report": report.to_dict(), **gdf_extra},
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
