"""Detect the layout of survey files (CSV, TXT, XYZ; ASEG-GDF2 via its .dfn).

The sniffer *suggests*; it never decides silently. Its results populate the
import dialog where the user confirms or overrides them, and every choice is
recorded in the import provenance.

Handles:
* encodings: UTF-8 (with/without BOM), falling back to Latin-1 (reported);
* delimiters: comma, semicolon, tab, pipe, or runs of whitespace;
* comment lines starting with ``#``, ``/`` (Geosoft XYZ convention) or ``%``;
* Geosoft-style line tags (``Line 1010``, ``Tie 5000``) that precede blocks of data;
* a header row, including a header carried on the last comment line
  (``/ X  Y  MAG`` as written by many XYZ exporters).
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

DELIMITERS = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe", "whitespace": "whitespace"}
COMMENT_PREFIXES = ("#", "/", "%")
LINE_TAG_RE = re.compile(r"^\s*(line|tie|trend)\s+([^\s,;]+)\s*$", re.IGNORECASE)
_NUM_RE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eEdD][+-]?\d+)?$")

ROLE_HINTS: dict[str, tuple[str, ...]] = {
    "x": ("x", "easting", "east", "e", "utm_e", "utme", "x_m", "xutm", "x_utm", "xm", "eastings"),
    "y": ("y", "northing", "north", "n", "utm_n", "utmn", "y_m", "yutm", "y_utm", "ym", "northings"),
    "lon": ("lon", "long", "longitude", "lng", "lon_deg", "longitude_deg"),
    "lat": ("lat", "latitude", "lat_deg", "latitude_deg"),
    "field": ("tmi", "mag", "magnetic", "tf", "total_field", "totalfield", "field", "nt", "mag_nt",
              "tmi_nt", "f", "b", "magcor", "mag_cor", "mag_raw", "rawmag", "anomaly", "tmi_anom"),
    "time": ("time", "datetime", "date_time", "timestamp", "utc", "utc_time", "gps_time", "time_utc"),
    "elevation": ("z", "elev", "elevation", "height", "alt", "altitude", "gps_height", "gpsalt",
                  "sensor_height", "h"),
    "line": ("line", "line_no", "lineno", "line_id", "lineid", "flight_line", "linenumber", "line_number"),
    "line_type": ("line_type", "linetype"),
    "station": ("station", "stn", "fid", "point", "station_id", "stationid", "fiducial"),
}


def is_number(token: str) -> bool:
    return bool(_NUM_RE.match(token.strip()))


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9_]", "", name.strip().lower().replace(" ", "_").replace("-", "_"))


FIELD_UNITS = {"nt", "nanotesla", "nanoteslas", "gamma", "gammas", "γ"}
DEGREE_UNITS = {"deg", "degree", "degrees", "°", "dd", "decdeg"}
LENGTH_UNITS = {"m", "metre", "metres", "meter", "meters", "ft", "feet", "km"}
#: Words marking a column as an index, an error estimate or a model value rather
#: than the quantity itself ('LON-I' = longitude index, 'MAG_ERR', 'IGRF').
INDEX_WORDS = {"i", "idx", "index", "ix", "iy", "row", "col", "column"}
ERROR_WORDS = {"err", "error", "errors", "std", "sd", "sigma", "unc", "uncertainty", "rms", "res_err"}
COORD_FIELD_ROLES = ("x", "y", "lon", "lat", "field", "elevation")
MIN_SCORE = 50


def _parts(name: str) -> tuple[str, list[str], list[str]]:
    """(base name, words, units) of a column name.

    'MAG4(nT)' -> ('mag', ['mag'], ['nt']);  'LON-I' -> ('lon_i', ['lon', 'i'], []);
    'Easting [m]' -> ('easting', ['easting'], ['m']).
    """
    s = name.strip().lower()
    units = [u.strip() for u in re.findall(r"[\(\[\{]([^\)\]\}]*)[\)\]\}]", s)]
    base = re.sub(r"[\(\[\{][^\)\]\}]*[\)\]\}]", " ", s)
    words = re.findall(r"[a-zα-ωµ°]+", base)
    return "_".join(words), words, units


def _numeric_sample(sample: pd.DataFrame | None, col: str) -> np.ndarray | None:
    """Numeric values of a mostly numeric column (blank cells are missing values, not text)."""
    if sample is None or col not in sample.columns or len(sample) == 0:
        return None
    s = sample[col].astype("string").str.strip()
    s = s[s.notna() & (s != "")]
    if len(s) == 0:
        return None
    v = pd.to_numeric(s, errors="coerce").to_numpy(float)
    return v if np.isfinite(v).mean() > 0.8 else None


def _plausible(role: str, col: str, sample: pd.DataFrame | None) -> bool:
    """Reject name-based candidates that the values contradict."""
    if role not in COORD_FIELD_ROLES:
        return True
    v = _numeric_sample(sample, col)
    if v is None:
        return sample is None or col not in getattr(sample, "columns", [])  # no sample: trust the name
    v = v[np.isfinite(v)]
    if role == "lon":
        return bool(np.all(np.abs(v) <= 360))
    if role == "lat":
        return bool(np.all(np.abs(v) <= 90))
    return True


def _name_score(role: str, col: str) -> tuple[int, str]:
    hints = ROLE_HINTS[role]
    full = _norm(col)
    base, words, units = _parts(col)
    score, why = 0, ""
    if full in hints:
        score, why = 100, f"name '{col}'"
    elif base in hints:
        score, why = 90, f"name '{col}'"
    elif words and len(words[0]) >= 2 and words[0] in hints:
        score, why = 70, f"name '{col}' starts with '{words[0]}'"
    elif any(len(w) >= 3 and w in hints for w in words):
        score, why = 55, f"name '{col}' contains '{next(w for w in words if len(w) >= 3 and w in hints)}'"
    uset = set(units)
    if role == "field" and uset & FIELD_UNITS:
        score, why = (score + 15, why + " and unit nT") if score else (60, f"unit of '{col}' is nT")
    elif role in ("lon", "lat") and uset & DEGREE_UNITS and score:
        score, why = score + 15, why + " and unit degrees"
    elif role in ("x", "y", "elevation") and uset & LENGTH_UNITS and score:
        score += 10
    if role in COORD_FIELD_ROLES and set(words[1:]) & INDEX_WORDS:
        score -= 40  # e.g. LON-I, LAT-I: grid indices
    if role == "field" and (set(words) & ERROR_WORDS or base == "igrf"):
        score -= 60  # error estimates or model values, not the measurement
    return score, why


def explain_roles(columns: list[str], sample: pd.DataFrame | None = None):
    """Suggest column roles from names, units and (optionally) sample values.

    Returns ``(roles, reasons, alternatives)``: ``reasons[role]`` explains each
    suggestion; ``alternatives`` lists other columns that may hold magnetic
    values. Suggestions only — the user confirms them in the import dialog. For
    example 'h' or 'alt' may be height above *ground* (radar altimeter) rather than
    elevation above datum.
    """
    cands = []
    for col in columns:
        for role in ROLE_HINTS:
            sc, why = _name_score(role, col)
            if sc >= MIN_SCORE and _plausible(role, col, sample):
                cands.append((sc, role, col, why))
    cands.sort(key=lambda t: (-t[0], list(ROLE_HINTS).index(t[1]), columns.index(t[2])))
    roles: dict[str, str] = {}
    reasons: dict[str, str] = {}
    for sc, role, col, why in cands:
        if role not in roles and col not in roles.values():
            roles[role] = col
            reasons[role] = why
    # x/y and lon/lat describe the same positions: keep both only if both pairs exist
    alternatives = [c for sc, r, c, _ in cands if r == "field" and c != roles.get("field")
                    and c not in roles.values()]
    _value_fallbacks(columns, sample, roles, reasons)
    return roles, reasons, list(dict.fromkeys(alternatives))


def _value_fallbacks(columns, sample, roles, reasons) -> None:
    """Fill roles that names could not identify, from value patterns (low confidence)."""
    if sample is None or len(sample) == 0:
        return
    free = [c for c in columns if c not in roles.values()]
    # a bare 'Z' is ambiguous (elevation, or the value of a grid exported as XYZ)
    ambiguous_z = roles.get("elevation") if roles.get("elevation") and _norm(roles["elevation"]) == "z" else None
    num = {c: _numeric_sample(sample, c) for c in free + ([ambiguous_z] if ambiguous_z else [])}
    num = {c: v[np.isfinite(v)] for c, v in num.items() if v is not None and np.isfinite(v).any()}
    has_pos = ("x" in roles and "y" in roles) or ("lon" in roles and "lat" in roles)
    if not has_pos:
        big = [c for c, v in num.items() if np.median(np.abs(v)) > 1000 and not (15000 <= np.median(v) <= 75000)]
        geo_lon = [c for c, v in num.items() if np.all(np.abs(v) <= 180) and np.any(np.abs(v) > 90)]
        if len(big) >= 2:
            roles["x"], roles["y"] = big[0], big[1]
            reasons["x"] = reasons["y"] = f"values (first two large-number columns '{big[0]}', '{big[1]}')"
        elif len(geo_lon) == 1:
            lat_c = [c for c, v in num.items() if c != geo_lon[0] and np.all(np.abs(v) <= 90)]
            if lat_c:
                roles["lon"], roles["lat"] = geo_lon[0], lat_c[0]
                reasons["lon"] = reasons["lat"] = "values (ranges fit longitude/latitude)"
        has_pos = ("x" in roles and "y" in roles) or ("lon" in roles and "lat" in roles)
    if "field" not in roles:
        rest = {c: v for c, v in num.items() if c not in roles.values() or c == ambiguous_z}
        earth = [c for c, v in rest.items() if 15000 <= np.median(v) <= 75000]
        cont = [c for c, v in rest.items() if not np.all(np.mod(v, 1) == 0)]
        if earth:
            roles["field"] = earth[0]
            reasons["field"] = f"values (median {np.median(rest[earth[0]]):.0f} nT is in the range of Earth's field)"
        elif has_pos and len(cont) == 1:
            roles["field"] = cont[0]
            reasons["field"] = (f"values ('{cont[0]}' is the only remaining non-integer column; e.g. a grid "
                                "exported as XYZ). Change it if it is elevation")
            # a 'Z' column that was taken as elevation by name is now the field
            if roles.get("elevation") == cont[0]:
                del roles["elevation"]
    if "time" not in roles:
        for c in free:
            if c in roles.values() or c not in sample.columns:
                continue
            vals = sample[c].astype("string").str.strip().dropna()
            if len(vals) and vals.str.match(r"^\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?$").all():
                roles["time"] = c
                reasons["time"] = "values look like times of day"
                break


def suggest_roles(columns: list[str], sample: pd.DataFrame | None = None) -> dict[str, str]:
    """Role suggestions only (see :func:`explain_roles`)."""
    return explain_roles(columns, sample)[0]


def decode_bytes(raw: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig",):
        try:
            return raw.decode(enc), "utf-8"
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1"), "latin-1"


def split_line(line: str, delimiter: str) -> list[str]:
    if delimiter == "whitespace":
        return line.split()
    return next(csv.reader([line], delimiter=delimiter, skipinitialspace=True))


@dataclass
class SniffResult:
    path: str
    encoding: str
    delimiter: str
    header_line: int | None  # 1-based file line number of the header, or None
    columns: list[str]
    first_data_line: int | None
    has_line_tags: bool
    suggested_roles: dict[str, str]
    preview: pd.DataFrame
    notes: list[str] = field(default_factory=list)
    #: The notes about the header row and column names (a subset of ``notes``).
    header_notes: list[str] = field(default_factory=list)
    #: The suggested roles and other role advice (a subset of ``notes``).
    role_notes: list[str] = field(default_factory=list)
    #: "delimited", "aseg_gdf2" (a .dat described by a .dfn) or "geosoft_gdb".
    format: str = "delimited"
    #: EPSG code suggested by an ASEG-GDF2 PROJ record (exact name match only) or, without one,
    #: by the coordinate attributes of the .dfn fields. Never applied silently.
    crs_hint: str | None = None
    #: The sentence explaining ``crs_hint`` (or why there is none).
    crs_note: str | None = None
    #: Where ``crs_hint`` came from: "PROJ record" or "field attributes".
    crs_hint_source: str | None = None
    #: Places where the file set contradicts itself about its coordinates.
    crs_conflicts: list[str] = field(default_factory=list)
    #: Per-column units, NULL values and long names from a .dfn.
    column_info: dict[str, dict] = field(default_factory=dict)

    @property
    def delimiter_name(self) -> str:
        return DELIMITERS.get(self.delimiter, self.delimiter)


def _detect_delimiter(lines: list[str]) -> tuple[str, int]:
    best = ("whitespace", 0, 0.0)
    for delim in (",", "\t", ";", "|", "whitespace"):
        counts = [len(split_line(ln, delim)) for ln in lines]
        if not counts:
            continue
        vals, freq = np.unique(counts, return_counts=True)
        mode = int(vals[np.argmax(freq)])
        consistency = float(freq.max() / len(counts))
        if mode > 1 and consistency >= 0.8:
            if consistency > best[2] + 0.05 or best[1] <= 1:
                best = (delim, mode, consistency)
            if delim != "whitespace":
                return delim, mode  # prefer explicit delimiters when consistent
    return best[0], best[1]


def sniff_text(text: str, path: str = "<text>", encoding: str = "utf-8", max_lines: int = 400,
               delimiter: str | None = None) -> SniffResult:
    """Detect the layout of ``text``. ``delimiter`` forces a delimiter choice."""
    notes: list[str] = []
    header_notes: list[str] = []
    role_notes: list[str] = []
    all_lines = text.splitlines()
    comments: list[tuple[int, str]] = []
    data: list[tuple[int, str]] = []
    has_tags = False
    for i, ln in enumerate(all_lines[: max_lines * 4], start=1):
        s = ln.strip()
        if not s:
            continue
        if LINE_TAG_RE.match(s):
            has_tags = True
            continue
        if s.startswith(COMMENT_PREFIXES):
            if not data:
                comments.append((i, s))
            continue
        data.append((i, ln))
        if len(data) >= max_lines:
            break
    if not data:
        return SniffResult(path, encoding, ",", None, [], None, has_tags, {}, pd.DataFrame(),
                           ["No data lines found."])
    sample = [ln for _, ln in data[1:60]] or [data[0][1]]
    if delimiter:
        delim = delimiter
        counts = [len(split_line(ln, delim)) for ln in sample]
        vals, freq = np.unique(counts, return_counts=True)
        ncols = int(vals[np.argmax(freq)])
    else:
        delim, ncols = _detect_delimiter(sample)

    first_tokens = split_line(data[0][1], delim)
    second_tokens = split_line(data[1][1], delim) if len(data) > 1 else first_tokens
    n_num_first = sum(is_number(t) for t in first_tokens)
    n_num_second = sum(is_number(t) for t in second_tokens)
    header_line = None
    columns: list[str]
    first_data_idx = 0
    # A header row is mostly text. A data row with a few missing-value markers
    # ('*', 'NA') also has fewer numbers than the next row, but it is mostly numbers.
    if len(first_tokens) == ncols and n_num_first < n_num_second and n_num_first <= len(first_tokens) / 2:
        header_line = data[0][0]
        columns = [t.strip() for t in first_tokens]
        first_data_idx = 1
    else:
        # Header carried on the last comment line before the data (XYZ style)?
        columns = []
        if comments:
            cand = comments[-1][1].lstrip("#/% ").strip()
            toks = split_line(cand, delim) if delim != "whitespace" else cand.split()
            if len(toks) == ncols and not any(is_number(t) for t in toks):
                header_line = comments[-1][0]
                columns = toks
                header_notes.append(f"Column names taken from comment line {header_line}.")
        if not columns:
            columns = [f"col{j + 1}" for j in range(ncols)]
            header_notes.append("No header row detected; generic column names assigned.")
    if len(set(columns)) != len(columns):
        seen: dict[str, int] = {}
        uniq = []
        for c in columns:
            seen[c] = seen.get(c, 0) + 1
            uniq.append(c if seen[c] == 1 else f"{c}_{seen[c]}")
        columns = uniq
        header_notes.append("Duplicate column names were made unique.")
    rows = []
    for _, ln in data[first_data_idx: first_data_idx + 50]:
        toks = split_line(ln, delim)
        if len(toks) == len(columns):
            rows.append(toks)
    preview = pd.DataFrame(rows, columns=columns)
    roles, reasons, alternatives = explain_roles(columns, preview)
    if roles:
        role_notes.append("Suggested roles (please check): " + "; ".join(
            f"{r} = '{c}' ({reasons.get(r, '')})" for r, c in roles.items()) + ".")
    else:
        role_notes.append("No column roles could be recognised; map them by hand.")
    if alternatives:
        role_notes.append("Other columns that may hold magnetic values: " + ", ".join(f"'{a}'" for a in alternatives)
                          + ". Choose which one is the field.")
    if "field" not in roles:
        role_notes.append("No magnetic value column recognised: assign the 'field' role.")
    if has_tags:
        notes.append("Geosoft-style 'Line'/'Tie' tags detected; they will become line identifiers.")
    if encoding != "utf-8":
        notes.append(f"File is not valid UTF-8; decoded as {encoding}.")
    return SniffResult(
        path=path, encoding=encoding, delimiter=delim, header_line=header_line, columns=columns,
        first_data_line=data[first_data_idx][0] if len(data) > first_data_idx else None,
        has_line_tags=has_tags, suggested_roles=roles, preview=preview,
        notes=[*header_notes, *role_notes, *notes], header_notes=header_notes, role_notes=role_notes,
    )


def sniff_gdf(path: str | Path, max_lines: int = 400) -> SniffResult:
    """Sniff an ASEG-GDF2 file set: columns come from the .dfn, not from guessing."""
    from magsurvey.io import aseg_gdf

    dat = aseg_gdf.data_file(path)
    dfn = aseg_gdf.find_dfn(dat)
    defn = aseg_gdf.parse_dfn(decode_bytes(Path(dfn).read_bytes())[0], str(dfn))
    with open(dat, "rb") as fh:
        head = fh.read(4_000_000)
    if len(head) == 4_000_000:  # do not cut a character in half
        head = head[: head.rfind(b"\n") + 1]
    text, enc = decode_bytes(head)
    read = aseg_gdf.read_dat_text(text, defn, max_records=max_lines)
    preview = read.frame.drop(columns="_source_line").head(50).astype(object).where(
        read.frame.drop(columns="_source_line").head(50).notna(), "")
    roles, reasons, alternatives = explain_roles(read.columns, preview)
    # The .dfn's long names (NAME=Easting ...) fill roles the field names did not reveal.
    long_names = aseg_gdf.long_name_columns(read)
    if long_names != read.columns:
        uniq = [f"{n}#{i}" if long_names.count(n) > 1 else n for i, n in enumerate(long_names)]
        r2, why2, _ = explain_roles(uniq, preview.set_axis(uniq, axis=1))
        for role, lc in r2.items():
            if role not in roles and lc in uniq:
                col = read.columns[uniq.index(lc)]
                if col not in roles.values():
                    roles[role] = col
                    reasons[role] = f"its .dfn NAME is '{long_names[uniq.index(lc)]}'"
    for role, col in aseg_gdf.role_hints(defn).items():
        if role not in roles and col in read.columns and col not in roles.values():
            roles[role] = col
            reasons[role] = f"'{col}' is a coordinate name reserved by the ASEG-GDF2 standard"
    notes = [f"ASEG-GDF2 file set: field definitions from {Path(dfn).name} ({len(defn.fields)} fields), records "
             f"from {Path(dat).name}.", *defn.notes, *read.notes, *read.warnings]
    if roles:
        notes.append("Suggested roles (please check): " + "; ".join(
            f"{r} = '{c}' ({reasons.get(r, '')})" for r, c in roles.items()) + ".")
    if alternatives:
        notes.append("Other columns that may hold magnetic values: " + ", ".join(f"'{a}'" for a in alternatives)
                     + ". Choose which one is the field.")
    hint = aseg_gdf.crs_hint(dat, defn)
    crs_note = hint["message"] if hint else ("No PROJ record in the file set: under the ASEG-GDF2 standard the "
                                             "coordinate system is then unknown.")
    notes.append(crs_note)
    conflicts = list(hint.get("conflicts", [])) if hint else []
    notes.extend(conflicts)
    first = int(read.frame["_source_line"].iloc[0]) if len(read.frame) else None
    return SniffResult(
        path=str(dat), encoding=enc, delimiter=read.mode, header_line=None, columns=list(read.columns),
        first_data_line=first, has_line_tags=False, suggested_roles=roles, preview=preview, notes=notes,
        format="aseg_gdf2", crs_hint=hint["epsg"] if hint else None, crs_note=crs_note,
        crs_hint_source=hint["source"] if hint else None, crs_conflicts=conflicts, column_info=read.column_info,
    )


def sniff_gdb(path: str | Path) -> SniffResult:
    """Sniff a Geosoft database: columns are its channels, the preview its first line."""
    from magsurvey.io import aseg_gdf, geosoft_gdb
    from magsurvey.io.tabular import gdb_crs_hint

    with geosoft_gdb.GeosoftDatabase(path) as db:
        systems = db.coordinate_systems()
        anchor = [c for s in systems for c in (s.x, s.y)]
        t = db.table(max_rows=1, max_array=aseg_gdf.MAX_ARRAY_COLUMNS, anchor=anchor)
        left_out = [c.name for c in db.channels if c.width > aseg_gdf.MAX_ARRAY_COLUMNS]
    frame = t.frame.drop(columns="_source_line")
    columns = list(frame.columns)
    head = frame.dropna(how="all", subset=[c for c in columns if c not in (t.line_column, t.type_column)]).head(50)
    preview = head.astype(object).where(head.notna(), "")
    roles, reasons, alternatives = explain_roles(columns, preview)
    # The database itself says which channels are coordinates, and in which system.
    for s in systems:
        if s.x in columns and s.y in columns:
            pair = ("x", "y") if " / " in s.name else ("lon", "lat")
            for role, col in zip(pair, (s.x, s.y)):
                for other in [r for r, c in roles.items() if c == col and r != role]:
                    del roles[other]
                roles[role] = col
                reasons[role] = f"the database stores '{s.name}' for {s.x}/{s.y}"
    roles["line"], roles["line_type"] = t.line_column, t.type_column
    notes = [f"Geosoft database: {len(t.column_info)} channel column(s), {t.total_rows:,} records. The preview shows its "
             "first line.", *t.notes, *t.warnings]
    if left_out:
        notes.append("Array channels (several values per record) that are too wide to import: " + ", ".join(left_out) + ".")
    notes.append("Suggested roles (please check): " + "; ".join(
        f"{r} = '{c}' ({reasons.get(r, 'from the line table')})" for r, c in roles.items()) + ".")
    if alternatives:
        notes.append("Other columns that may hold magnetic values: " + ", ".join(f"'{a}'" for a in alternatives)
                     + ". Choose which one is the field.")
    hint = gdb_crs_hint(systems, roles.get("x"), roles.get("y"))
    notes.append(hint["message"])
    return SniffResult(
        path=str(path), encoding="binary", delimiter="geosoft", header_line=None, columns=columns, first_data_line=1,
        has_line_tags=False, suggested_roles=roles, preview=preview, notes=notes, format="geosoft_gdb",
        crs_hint=hint["epsg"], crs_note=hint["message"], crs_hint_source="database" if hint["epsg"] else None,
        column_info=t.column_info,
    )


def sniff_file(path: str | Path, max_lines: int = 400, delimiter: str | None = None) -> SniffResult:
    """Sniff a survey file. A ``.dat``/``.dfn`` pair is read as ASEG-GDF2 unless a delimiter is forced."""
    from magsurvey.io import aseg_gdf, geosoft_gdb

    if geosoft_gdb.is_geosoft_gdb(path):
        return sniff_gdb(path)

    if delimiter is None and aseg_gdf.is_aseg_gdf(path):
        return sniff_gdf(path, max_lines)
    raw = Path(path).read_bytes()
    text, enc = decode_bytes(raw)
    return sniff_text(text, str(path), enc, max_lines, delimiter)
