"""Read IAGA-2002 geomagnetic observatory files, for use as a diurnal base station.

IAGA-2002 is the exchange format of the International Association of
Geomagnetism and Aeronomy for observatory and variometer data, adopted in 2001.
It is described by NOAA NCEI and in Appendix E.3 of the INTERMAGNET Technical
Reference Manual. A file has:

* 12 (or 13) header records, such as ``IAGA CODE  BOU``, ``Reported  XYZF``
  and ``Data Type  variation``. Labels start in column 2, values in column 25,
  and a ``|`` ends the record in column 70.
* Optional comment records, starting with `` #``.
* A data-header record: ``DATE  TIME  DOY  BOUX  BOUY  BOUZ  BOUF``.
* Data records: date, time, day of year and exactly four field elements.
  99999 marks a missing value and 88888 an element that was not observed.
  D and I are in minutes of arc; X, Y, Z, H, F, E, V and G are in nT.
  G = F(v) - F(s): the vector-derived total field minus the scalar one.

Time standard: the format definition does not name one. INTERMAGNET
observatories time-stamp their data on UTC (INTERMAGNET Technical Reference
Manual v6.0.0, sections 2.3.5 and 3.3.3), so times are read as UTC by default
and the report says so. Give another zone for a station that logs local time.

Which total field is used: the scalar F column when the file has one. Otherwise
the scalar field is recovered from G as F(s) = F(v) - G, or, if asked, F is
computed from the vector components. For *variation* data (no baselines
applied) vector-derived F is not absolute, so it is only used when explicitly
chosen.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, Provenance, SurveyDataset
from magsurvey.core.errors import ImportFormatError, MetadataError, ParameterError

MISSING = 99999.0
NOT_OBSERVED = 88888.0
F_SOURCES = ("auto", "scalar", "vector")
ANGLE_ELEMENTS = ("D", "I")  # minutes of arc
#: Canonical data types; INTERMAGNET treats 'reported' as variation and 'adjusted' as provisional
#: (INTERMAGNET Technical Reference Manual v6.0.0, data-type table).
DATA_TYPES = {
    "v": "variation", "variation": "variation", "reported": "variation",
    "p": "provisional", "provisional": "provisional", "adjusted": "provisional",
    "q": "quasi-definitive", "quasi-definitive": "quasi-definitive", "quasi definitive": "quasi-definitive",
    "d": "definitive", "definitive": "definitive",
}
DATA_TYPE_NOTES = {
    "variation": "Variation data: no baselines are applied to the vector components. The scalar F is still "
                 "suitable for diurnal correction, which uses only the CHANGE of the field with time.",
    "provisional": "Provisional (adjusted) data: baselines are applied provisionally and the record may still "
                   "contain spikes or filled gaps.",
    "quasi-definitive": "Quasi-definitive data: corrected with provisional baselines, close to definitive quality.",
    "definitive": "",
}


@dataclass
class IagaReport:
    """What happened when reading one or more IAGA-2002 files."""

    paths: list[str]
    sha256: list[str]
    station: str = ""
    data_type: str = ""
    reported: str = ""
    n_records: int = 0
    n_malformed: int = 0
    malformed: list[dict[str, Any]] = field(default_factory=list)
    missing_by_element: dict[str, int] = field(default_factory=dict)
    not_observed_by_element: dict[str, int] = field(default_factory=dict)
    f_source: str = ""
    time_zone: str = "UTC"
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class IagaFile:
    """One parsed IAGA-2002 file."""

    header: dict[str, str]
    comments: list[str]
    columns: list[str]  # element column names as in the file, e.g. ['BOUX', 'BOUY', 'BOUZ', 'BOUF']
    elements: list[str]  # element letters, e.g. ['X', 'Y', 'Z', 'F']
    frame: pd.DataFrame  # DATE, TIME, DOY, element columns (float, NaN for 99999/88888), _source_line
    missing: dict[str, int]
    not_observed: dict[str, int]
    malformed: list[dict[str, Any]]


def _header_record(line: str) -> tuple[str, str]:
    """Label and value of a header record (label from column 2, value from column 25)."""
    body = line.rstrip().rstrip("|").rstrip()
    label, value = body[1:24].strip(), body[24:].strip()
    if not label or (value == "" and "  " in body.strip()):
        parts = [p for p in body.strip().split("  ") if p.strip()]
        if len(parts) >= 2:
            label, value = parts[0].strip(), " ".join(p.strip() for p in parts[1:])
    return label, value


def parse_iaga2002(text: str, path: str = "<iaga>") -> IagaFile:
    """Parse the text of an IAGA-2002 file."""
    header: dict[str, str] = {}
    comments: list[str] = []
    lines = text.splitlines()
    data_start = None
    columns: list[str] = []
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s:
            continue
        if s.upper().startswith("DATE") and "TIME" in s.upper():
            columns = s.rstrip("|").split()
            data_start = i + 1
            break
        if s.startswith("#"):
            comments.append(s.lstrip("#").rstrip("|").strip())
            continue
        label, value = _header_record(ln if ln.startswith(" ") else " " + ln)
        if label:
            header[label.upper()] = value
    if data_start is None:
        raise ImportFormatError(f"{path}: no IAGA-2002 data-header record (DATE TIME DOY ...) found.")
    if header.get("FORMAT", "").upper().replace(" ", "") not in ("IAGA-2002", "IAGA2002"):
        raise ImportFormatError(f"{path}: the 'Format' header record is {header.get('FORMAT')!r}, not IAGA-2002.")
    if len(columns) != 7 or [c.upper() for c in columns[:3]] != ["DATE", "TIME", "DOY"]:
        raise ImportFormatError(f"{path}: unexpected data header {columns}; expected DATE TIME DOY and four "
                                "element columns.")
    el_cols = columns[3:]
    elements = [c[-1].upper() for c in el_cols]

    rows: list[list[str]] = []
    numbers: list[int] = []
    malformed: list[dict[str, Any]] = []
    for j, ln in enumerate(lines[data_start:], start=data_start + 1):
        s = ln.strip()
        if not s:
            continue
        toks = s.split()
        if len(toks) != 7:
            if len(malformed) < 1000:
                malformed.append({"line": j, "reason": f"expected 7 fields, found {len(toks)}", "text": s[:80]})
            continue
        rows.append(toks)
        numbers.append(j)
    if not rows:
        raise ImportFormatError(f"{path}: no data records.")
    df = pd.DataFrame(rows, columns=["DATE", "TIME", "DOY", *el_cols])
    missing: dict[str, int] = {}
    not_obs: dict[str, int] = {}
    for c, e in zip(el_cols, elements):
        v = pd.to_numeric(df[c], errors="coerce").to_numpy(float, copy=True)
        bad_text = int(np.isnan(v).sum())
        m = np.isclose(v, MISSING, rtol=0.0, atol=1e-3)
        n = np.isclose(v, NOT_OBSERVED, rtol=0.0, atol=1e-3)
        v[m | n] = np.nan
        df[c] = v
        missing[e] = int(m.sum()) + bad_text
        not_obs[e] = int(n.sum())
    df["DOY"] = pd.to_numeric(df["DOY"], errors="coerce")
    df["_source_line"] = np.asarray(numbers, dtype=np.int64)
    return IagaFile(header=header, comments=comments, columns=el_cols, elements=elements, frame=df,
                    missing=missing, not_observed=not_obs, malformed=malformed)


def iaga_times(dates: pd.Series, times: pd.Series, time_zone: str = "UTC") -> pd.Series:
    """DATE + TIME -> tz-aware UTC timestamps (hour 24:00:00 is the next day's midnight)."""
    t = times.astype(str).str.strip()
    h24 = t.str.startswith("24:")
    t = t.where(~h24, "00" + t.str[2:])
    stamp = pd.to_datetime(dates.astype(str).str.strip() + " " + t, format="ISO8601", errors="coerce")
    stamp = stamp + pd.to_timedelta(h24.astype(int), unit="D")
    try:
        return stamp.dt.tz_localize(time_zone).dt.tz_convert("UTC")
    except Exception as exc:  # unknown zone name
        raise MetadataError(f"Unknown time zone {time_zone!r} (use e.g. 'UTC').") from exc


def vector_total_field(values: dict[str, np.ndarray]) -> tuple[np.ndarray | None, str]:
    """F(v) from the vector elements present, with the formula used.

    X, Y, Z: F = sqrt(X^2 + Y^2 + Z^2). H and Z: F = sqrt(H^2 + Z^2).
    H and I (I in minutes of arc): F = H / cos(I), since H = F cos I.
    """
    if all(k in values for k in "XYZ"):
        return np.sqrt(values["X"] ** 2 + values["Y"] ** 2 + values["Z"] ** 2), "sqrt(X^2 + Y^2 + Z^2)"
    if "H" in values and "Z" in values:
        return np.sqrt(values["H"] ** 2 + values["Z"] ** 2), "sqrt(H^2 + Z^2)"
    if "H" in values and "I" in values:
        return values["H"] / np.cos(np.deg2rad(values["I"] / 60.0)), "H / cos(I)"
    return None, ""


def classify_data_type(text: str) -> str:
    return DATA_TYPES.get(text.strip().lower(), "unknown")


def total_field(values: dict[str, np.ndarray], data_type: str, f_source: str = "auto"
                ) -> tuple[np.ndarray, str, list[str], list[str]]:
    """Choose the total field: (values, description, notes, warnings)."""
    if f_source not in F_SOURCES:
        raise ParameterError(f"f_source must be one of {F_SOURCES}")
    notes: list[str] = []
    warns: list[str] = []
    fv, formula = vector_total_field(values)
    has_f = "F" in values and np.isfinite(values["F"]).any()
    has_g = "G" in values and np.isfinite(values["G"]).any() and fv is not None
    if f_source in ("auto", "scalar"):
        if has_f:
            return values["F"], "scalar F (from the file's F column)", notes, warns
        if has_g:
            notes.append(f"Scalar F recovered from G as F(s) = F(v) - G, with F(v) = {formula}.")
            if data_type == "variation":
                warns.append("G was combined with vector components of VARIATION data (no baselines), so the "
                             "recovered F is not absolute; its time variation is still usable.")
            return fv - values["G"], "scalar F recovered from G", notes, warns
        if f_source == "scalar":
            raise MetadataError("The file has no usable scalar F (or G) values. Choose f_source = 'vector' to "
                                "compute F from the vector components.")
    if fv is None:
        raise MetadataError("The file has neither a usable scalar F nor the vector elements needed to compute it.")
    if data_type == "variation" and f_source == "auto":
        raise MetadataError(
            "The file has no scalar F, and its vector components are VARIATION data without baselines, so F "
            "computed from them is not absolute and its variation is distorted slightly. Choose f_source = "
            "'vector' to use it anyway, or obtain provisional/definitive data.")
    if data_type == "variation":
        warns.append("F computed from VARIATION vector components (no baselines): not an absolute value, and its "
                     "variation differs slightly from the true F variation.")
    notes.append(f"F computed from the vector components as {formula}.")
    return fv, f"vector F = {formula}", notes, warns


def read_iaga2002(paths: str | Path | list[str | Path], *, time_zone: str = "UTC", f_source: str = "auto",
                  name: str | None = None) -> tuple[SurveyDataset, IagaReport]:
    """Read one or more IAGA-2002 files of ONE station into a base-station dataset.

    The dataset has a UTC ``time_utc`` column (role *time*), the four element
    columns as named in the file, and ``F_nT`` (role *field*): the total field
    chosen as described in the module docstring.
    """
    plist = [Path(p) for p in ([paths] if isinstance(paths, (str, Path)) else paths)]
    if not plist:
        raise ParameterError("No IAGA-2002 file given.")
    files: list[IagaFile] = []
    hashes: list[str] = []
    for p in plist:
        if not p.is_file():
            raise ImportFormatError(f"File not found: {p}")
        raw = p.read_bytes()
        hashes.append(hashlib.sha256(raw).hexdigest())
        files.append(parse_iaga2002(raw.decode("latin-1"), str(p)))
    first = files[0]
    code = first.header.get("IAGA CODE", "").strip()
    for p, f in zip(plist[1:], files[1:]):
        if f.header.get("IAGA CODE", "").strip() != code:
            raise ImportFormatError(f"{p.name} is from station {f.header.get('IAGA CODE')!r}, not {code!r}; "
                                    "import one station at a time.")
        if f.elements != first.elements:
            raise ImportFormatError(f"{p.name} reports elements {''.join(f.elements)}, the first file "
                                    f"{''.join(first.elements)}; files must report the same elements.")
    rep = IagaReport(paths=[str(p) for p in plist], sha256=hashes, station=code, time_zone=time_zone,
                     reported="".join(first.elements))
    dtypes = {f.header.get("DATA TYPE", "") for f in files}
    dt_raw = sorted(dtypes)[0] if dtypes else ""
    data_type = classify_data_type(dt_raw)
    if len({classify_data_type(d) for d in dtypes}) > 1:
        rep.warnings.append(f"The files mix data types {sorted(dtypes)}; the strictest reading is 'variation' "
                            "where any file is variation data.")
        if any(classify_data_type(d) == "variation" for d in dtypes):
            data_type = "variation"
    rep.data_type = data_type
    if data_type == "unknown":
        rep.warnings.append(f"Unrecognised data type {dt_raw!r} (expected variation, provisional, "
                            "quasi-definitive or definitive).")
    elif DATA_TYPE_NOTES[data_type]:
        rep.notes.append(DATA_TYPE_NOTES[data_type])
    reported_hdr = first.header.get("REPORTED", "").strip().upper()
    if reported_hdr and reported_hdr != rep.reported:
        rep.notes.append(f"The 'Reported' header says {reported_hdr} but the data columns are {rep.reported}; "
                         "the data-header columns were used.")

    frames = []
    for p, f in zip(plist, files):
        fr = f.frame.copy()
        fr["_source_file"] = p.name
        frames.append(fr)
        for e in f.elements:
            rep.missing_by_element[e] = rep.missing_by_element.get(e, 0) + f.missing[e]
            rep.not_observed_by_element[e] = rep.not_observed_by_element.get(e, 0) + f.not_observed[e]
        for m in f.malformed:
            if len(rep.malformed) < 1000:
                rep.malformed.append({"file": p.name, **m})
        rep.n_malformed += len(f.malformed)
    df = pd.concat(frames, ignore_index=True)
    t = iaga_times(df["DATE"], df["TIME"], time_zone)
    n_bad_t = int(t.isna().sum())
    if n_bad_t:
        rep.warnings.append(f"{n_bad_t} record(s) have an unreadable DATE/TIME; they are kept with no time.")
    df.insert(0, "time_utc", t)
    order = np.argsort(t.to_numpy(dtype="datetime64[ns]"), kind="stable")
    if not np.array_equal(order, np.arange(len(df))):
        df = df.iloc[order].reset_index(drop=True)
        rep.notes.append("Records were sorted by time (the files were not given in time order).")
    dup = int(df["time_utc"].duplicated().sum())
    if dup:
        rep.warnings.append(f"{dup} record(s) repeat a time already present (overlapping files?).")
    if time_zone.upper() == "UTC":
        rep.notes.append("Times read as UTC. The IAGA-2002 definition does not name a time standard; INTERMAGNET "
                         "observatories time-stamp on UTC (INTERMAGNET Technical Reference Manual v6.0.0, "
                         "sections 2.3.5 and 3.3.3). Re-import with another time zone if this station logs local "
                         "time.")
    else:
        rep.notes.append(f"Times read in time zone {time_zone!r} and converted to UTC.")

    values = {e: df[c].to_numpy(float) for c, e in zip(first.columns, first.elements)}
    fvals, fdesc, fnotes, fwarn = total_field(values, data_type, f_source)
    rep.f_source = fdesc
    rep.notes.extend(fnotes)
    rep.warnings.extend(fwarn)
    if not np.isfinite(fvals).any():
        raise ImportFormatError(f"The file(s) contain no valid total-field values: every record is missing "
                                f"(99999) or not observed (88888). Data type: {dt_raw!r}. Definitive data are "
                                "usually published months after the observation; try another data type.")
    df["F_nT"] = fvals
    n_nan = int(np.isnan(fvals).sum())
    if n_nan:
        rep.notes.append(f"{n_nan} record(s) have no total-field value (missing or not observed in the file).")
    rep.n_records = len(df)
    for e, n in rep.missing_by_element.items():
        if n:
            rep.notes.append(f"Element {e}: {n} missing value(s) (99999) set to NaN.")
    for e, n in rep.not_observed_by_element.items():
        if n:
            rep.notes.append(f"Element {e}: {n} 'not observed' value(s) (88888) set to NaN.")
    for e in ANGLE_ELEMENTS:
        if e in values:
            rep.notes.append(f"Element {e} is in minutes of arc (IAGA-2002 convention).")

    h = first.header
    lat = _float(h.get("GEODETIC LATITUDE"))
    lon = _float(h.get("GEODETIC LONGITUDE"))
    survey = {
        "format": "IAGA-2002",
        "observatory_code": code,
        "station_name": h.get("STATION NAME", ""),
        "source_of_data": h.get("SOURCE OF DATA", ""),
        "station_latitude": lat,
        "station_longitude": ((lon + 180.0) % 360.0) - 180.0 if lon is not None else None,
        "station_longitude_as_given": lon,
        "station_elevation_m": _float(h.get("ELEVATION")),
        "station_crs": "EPSG:4326",
        "reported": rep.reported,
        "sensor_orientation": h.get("SENSOR ORIENTATION", ""),
        "digital_sampling": h.get("DIGITAL SAMPLING", ""),
        "data_interval_type": h.get("DATA INTERVAL TYPE", ""),
        "data_type": dt_raw,
        "data_type_class": data_type,
        "publication_date": h.get("PUBLICATION DATE", ""),
    }
    kind = FieldKind.TOTAL_FIELD
    if data_type == "variation" and fdesc.startswith("vector"):
        kind = FieldKind.UNKNOWN
    t0, t1 = df["time_utc"].min(), df["time_utc"].max()
    label = name or f"{code} {t0:%Y-%m-%d}" + (f"..{t1:%Y-%m-%d}" if t1.date() != t0.date() else "") \
        + f" ({dt_raw or 'IAGA-2002'})"
    meta = DatasetMeta(
        name=label, field_kind=kind, field_unit="nT", quantity="observatory total field (base station)",
        crs=None, xy_unit="unknown", time_zone="UTC", survey=survey,
        description=f"IAGA-2002 observatory data from {survey['station_name'] or code} "
                    f"({len(plist)} file(s)); {fdesc}.",
        provenance=Provenance(operation="io.import_iaga2002",
                              parameters={"paths": [str(p) for p in plist], "time_zone": time_zone,
                                          "f_source": f_source, "name": name}),
        extra={"source_file": ", ".join(p.name for p in plist), "source_sha256": ", ".join(hashes),
               "iaga_header": h, "iaga_comments": first.comments, "import_report": rep.to_dict()},
    )
    roles = ColumnRoles(time="time_utc", field="F_nT")
    return SurveyDataset(data=df, roles=roles, meta=meta), rep


def _float(v: str | None) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def looks_like_iaga2002(path: str | Path) -> bool:
    """True if the first header record of ``path`` says 'Format IAGA-2002'."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(400).decode("latin-1")
    except OSError:
        return False
    first = head.splitlines()[0] if head else ""
    return "IAGA-2002" in first.upper() and first.strip().upper().startswith("FORMAT")
