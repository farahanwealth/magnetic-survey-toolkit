"""Read ASEG-GDF2 point-located data (a ``.dat`` file described by a ``.dfn``).

ASEG-GDF2 (Pratt, 2003) is the Australian Society of Exploration Geophysicists'
standard for exchanging point-located (line) data. Geoscience Australia and the
Australian state surveys distribute airborne survey data in it. A file set has:

* ``.dfn``: the *definition* file. It has one ``DEFN`` record per field, giving
  the field's name, its Fortran format (``F10.2``, ``I6``, ``A8``, ``256F5.0``
  ...) and optional ``UNIT``/``UNITS``, ``NULL`` and ``NAME`` attributes.
* ``.dat``: the data, as fixed-width records laid out by those formats.
* optional ``.des``/``.met`` description files and a ``PROJ`` record naming the
  coordinate system. Without a PROJ record the standard says the projection
  is unknown.

Real files depart from the standard in small ways. All of these occur in the
ASEG's own example file set:

* ``ST=RECORD`` instead of ``ST=RECD``;
* ``DEFN001ST=`` written with no spaces;
* repeated DEFN numbers;
* ``:`` instead of ``,`` between attributes, and ``UNIT:metres`` instead of ``UNIT=metres``;
* ``RT=DATA`` declared while the records carry no ``DATA`` prefix;
* tab-delimited records;
* characters beyond the defined record width.

This reader accepts each of them and reports every departure it accepted.

Guarantees (the same as the delimited-text importer):

* The files are never modified. The SHA-256 of the .dat and the .dfn are recorded.
* Every record keeps its .dat line number.
* Values equal to a field's declared NULL become missing, and are counted per column.
* A PROJ record produces a CRS *suggestion*. It is never applied silently.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from magsurvey.core.errors import ImportFormatError
from magsurvey.io.crs import epsg_for_name

DFN_LINE_RE = re.compile(r"^\s*DEFN\s*(\d*)\s*(.*)$", re.IGNORECASE)
FORMAT_RE = re.compile(r"^(\d*)([AIFEDLX])(\d*)(?:\.(\d+))?$", re.IGNORECASE)
ATTR_RE = re.compile(r"^(UNITS?|NULL|NAME)\s*=\s*(.*)$", re.IGNORECASE)
ATTR_KEYS = {"UNIT": "unit", "UNITS": "unit", "NULL": "null", "NAME": "long_name"}
NUMERIC_KINDS = ("I", "F", "E", "D")
#: Array fields longer than this (e.g. 256-channel gamma-ray spectra) are not
#: expanded into columns; the toolkit processes scalar magnetic channels.
MAX_ARRAY_COLUMNS = 16
#: Record types that never hold data values.
NON_DATA_RECORD_TYPES = ("COMM", "PROJ", "TRNS", "HEAD")
SIDECAR_SUFFIXES = (".dfn", ".dat", ".des", ".met", ".prj")
#: Names the standard reserves for the primary coordinates.
RESERVED_COORDINATES = {"EASTING": "x", "NORTHING": "y", "LONGITUD": "lon", "LATITUDE": "lat"}


@dataclass
class GdfField:
    """One field of the data record, as defined by a DEFN record."""

    name: str
    kind: str  # Fortran edit descriptor: A I F E D L X (or "?" if unreadable)
    width: int
    decimals: int | None = None
    count: int = 1  # > 1 for array fields such as 256F5.0
    unit: str | None = None
    null: str | None = None
    long_name: str | None = None
    comment: str = ""
    fmt: str = ""
    record_type: str = ""
    #: Other ``key=value`` attributes, e.g. ``epsgcode=4283`` or Intrepid's
    #: ``IntrepidDatumString=GDA94`` (they also stay in ``comment``).
    attributes: dict[str, str] = field(default_factory=dict)

    @property
    def total_width(self) -> int:
        return self.width * self.count

    @property
    def numeric(self) -> bool:
        return self.kind in NUMERIC_KINDS

    def column_names(self) -> list[str]:
        if self.count == 1:
            return [self.name]
        return [f"{self.name}_{i + 1}" for i in range(self.count)]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GdfDefinition:
    """The data-record layout read from a ``.dfn`` file."""

    path: str
    fields: list[GdfField]
    data_rt: str = ""  # record-type code declared for data records ("" = none)
    rt_width: int = 0  # width of that record-type prefix
    other_record_types: list[str] = field(default_factory=list)
    #: Departures from the standard that were accepted, and other remarks.
    notes: list[str] = field(default_factory=list)

    @property
    def record_width(self) -> int | None:
        """Total width of a data record (None if a field's width is unreadable)."""
        if any(f.width <= 0 for f in self.fields):
            return None
        return sum(f.total_width for f in self.fields)


def _parse_attributes(text: str) -> dict[str, str]:
    """``UNIT=nT, NULL=-99999, NAME=Easting, GDA94 / MGA zone 54`` -> dict.

    Both ``,`` and ``:`` separate attributes in practice, and ``UNIT:metres``
    also occurs. Free text that is not an attribute becomes the comment.
    """
    out: dict[str, str] = {}
    extra: list[str] = []
    pending: str | None = None
    for tok in re.split(r"[,:]", text):
        t = tok.strip()
        if not t:
            continue
        m = ATTR_RE.match(t)
        if m:
            out[ATTR_KEYS[m.group(1).upper()]] = m.group(2).strip()
            pending = None
            continue
        if pending:
            out[pending] = t
            pending = None
            continue
        if t.upper() in ATTR_KEYS:
            pending = ATTR_KEYS[t.upper()]
            continue
        extra.append(t)
    if extra:
        out["comment"] = ", ".join(extra)
    return out


def _other_attributes(comment: str) -> dict[str, str]:
    """``key=value`` items of a field's free text (``epsgcode=4283`` ...)."""
    out: dict[str, str] = {}
    for item in comment.split(","):
        k, sep, v = item.partition("=")
        if sep and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k.strip()) and v.strip():
            out[k.strip()] = v.strip()
    return out


def parse_format(fmt: str) -> tuple[str, int, int | None, int] | None:
    """Fortran edit descriptor -> (kind, width, decimals, count), or None.

    ``F10.2`` -> ("F", 10, 2, 1); ``256f5.0`` -> ("F", 5, 0, 256); ``A4`` ->
    ("A", 4, None, 1); ``3X`` -> ("X", 1, None, 3).
    """
    m = FORMAT_RE.match(fmt.replace(" ", ""))
    if not m:
        return None
    count = int(m.group(1)) if m.group(1) else 1
    kind = m.group(2).upper()
    if kind == "X":
        return "X", 1, None, count
    if not m.group(3):
        return None
    dec = int(m.group(4)) if m.group(4) is not None else None
    return kind, int(m.group(3)), dec, count


def parse_dfn(text: str, path: str = "<dfn>") -> GdfDefinition:
    """Parse the DEFN records of a ``.dfn`` file."""
    notes: list[str] = []
    items: list[tuple[str, GdfField]] = []
    rt_widths: dict[str, int] = {}
    numbers: list[tuple[str, int]] = []  # (record type, DEFN number)
    st_variants: set[str] = set()
    bad_formats: list[str] = []
    n_other = 0
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        m = DFN_LINE_RE.match(s)
        if not m:
            n_other += 1
            continue
        rest = m.group(2)
        if ";" not in rest:
            notes.append(f"DEFN record without ';' ignored: {s[:60]!r}.")
            continue
        head, body = rest.split(";", 1)
        st = re.search(r"ST\s*=\s*([A-Za-z]*)", head, re.IGNORECASE)
        if st and st.group(1).upper() != "RECD":
            st_variants.add(st.group(1))
        rtm = re.search(r"RT\s*=\s*([A-Za-z0-9_]*)", head, re.IGNORECASE)
        rt = rtm.group(1).upper() if rtm else ""
        if m.group(1):  # each record type numbers its own DEFN records
            numbers.append((rt, int(m.group(1))))
        for item in body.split(";"):
            it = item.strip()
            if not it:
                continue
            if re.match(r"^END\s*DEFN", it, re.IGNORECASE):
                break  # ends this DEFN record (each record type has its own END DEFN)
            parts = it.split(":")
            name = parts[0].strip()
            if len(parts) < 2 or not name:
                continue  # free text (a comment) between fields
            fmt = parts[1].strip()
            # "A8,NAME=TYPE": attributes written straight after the format, without ':'
            fm = re.match(r"^(\d*\s*[A-Za-z]\s*\d*(?:\.\d+)?)\s*[,\s]\s*(\S.*)$", fmt)
            if fm and parse_format(fm.group(1)) is not None:
                fmt = fm.group(1).strip()
                parts = parts[:2] + [fm.group(2)] + parts[2:]
            parsed = parse_format(fmt)
            if name.upper() == "RT":
                rt_widths[rt] = parsed[1] * parsed[3] if parsed else 4
                continue
            if parsed is None:
                bad_formats.append(f"{name}:{fmt}")
                kind, width, dec, count = "?", 0, None, 1
            else:
                kind, width, dec, count = parsed
            attrs = _parse_attributes(":".join(parts[2:]))
            items.append((rt, GdfField(
                name=name, kind=kind, width=width, decimals=dec, count=count,
                unit=attrs.get("unit") or None, null=attrs.get("null") or None,
                long_name=attrs.get("long_name") or None, comment=attrs.get("comment", ""),
                fmt=fmt, record_type=rt, attributes=_other_attributes(attrs.get("comment", "")),
            )))
    if not items:
        raise ImportFormatError(f"No field definitions (DEFN records) found in {path}.")

    rts_in_order: list[str] = []
    for rt, _ in items:
        if rt not in rts_in_order:
            rts_in_order.append(rt)
    data_keys = [rt for rt in rts_in_order if rt in ("", "DATA")]
    if not data_keys:
        cands = [rt for rt in rts_in_order if rt not in NON_DATA_RECORD_TYPES]
        if not cands:
            raise ImportFormatError(f"{path} defines no data record (RT=DATA or RT= with no name).")
        best = max(cands, key=lambda r: sum(1 for rt, _ in items if rt == r))
        data_keys = [best]
        notes.append(f"No RT=DATA or unnamed record type: the fields of record type {best!r} were read as data.")
    if len(data_keys) > 1:
        notes.append("Data fields are declared under both RT=DATA and an unnamed RT=; they were read as one "
                     "record, in file order (as in the ASEG example files).")
    fields = [f for rt, f in items if rt in data_keys]
    other = [rt for rt in rts_in_order if rt not in data_keys]
    for rt in rt_widths:
        if rt not in data_keys and rt not in other and rt:
            other.append(rt)
    data_rt = "DATA" if "DATA" in data_keys else (data_keys[0] if data_keys[0] else "")
    rt_width = rt_widths.get(data_rt, len(data_rt)) if data_rt else 0

    if st_variants:
        notes.append(f"ST={'/'.join(sorted(st_variants))} used instead of ST=RECD (accepted).")
    dupes = sorted({n for rt, n in numbers if numbers.count((rt, n)) > 1})
    if dupes:
        notes.append(f"DEFN numbers repeated within a record type ({', '.join(map(str, dupes[:5]))}); fields "
                     "were read in file order.")
    if bad_formats:
        notes.append("Unreadable field format(s): " + ", ".join(bad_formats[:5])
                     + ". Their widths are unknown, so the records must be delimited to be read.")
    if n_other:
        notes.append(f"{n_other} line(s) in the .dfn that are not DEFN records were ignored.")
    arrays = [f for f in fields if f.count > 1]
    for f in arrays:
        notes.append(f"Field '{f.name}' is an array of {f.count} values per record ({f.fmt}).")
    return GdfDefinition(path=path, fields=fields, data_rt=data_rt, rt_width=rt_width,
                         other_record_types=other, notes=notes)


# ---------------------------------------------------------------------------
# Data records
# ---------------------------------------------------------------------------


@dataclass
class GdfRead:
    """Records of a ``.dat`` file split according to a :class:`GdfDefinition`.

    :func:`read_dat_text` gives string columns (for previews); :func:`read_dat_file`
    gives numeric fields as float64 and text fields as strings.
    """

    frame: pd.DataFrame  # the columns + ``_source_line``
    columns: list[str]
    mode: str  # "fixed-width" | "tab-delimited" | "whitespace-delimited"
    n_lines_total: int
    n_comment_lines: int
    n_malformed: int
    malformed: list[dict[str, Any]]
    null_counts: dict[str, int]
    column_info: dict[str, dict[str, Any]]
    notes: list[str]
    #: Problems the user must check (e.g. records that can be read two ways).
    warnings: list[str] = field(default_factory=list)
    #: read_dat_file only: tokens of numeric fields that are not numbers,
    #: {column: {"count": n, "first_lines": [.dat line numbers]}}.
    non_numeric: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: read_dat_file only: values missing per numeric column (NULL, blank or a no-data token).
    missing: dict[str, int] = field(default_factory=dict)
    #: read_dat_file only: SHA-256 of the .dat, computed while it was read.
    sha256: str = ""
    encoding: str = ""
    #: read_dat_file only: bytes read, and whether only the head of the file was read (``max_bytes``).
    bytes_read: int = 0
    sampled: bool = False


def _bad_number(tok: str) -> bool:
    t = tok.strip()
    if not t:
        return False
    try:
        float(t.replace("D", "E").replace("d", "e"))
        return False
    except ValueError:
        return True


def _layout(defn: GdfDefinition, max_array: int):
    """(column name, field, offset, token index) for every column to emit."""
    out = []
    offset = 0
    tok = 0
    for f in defn.fields:
        for k, cname in enumerate(f.column_names()):
            emit = f.kind != "X" and (f.count == 1 or f.count <= max_array)
            if emit:
                out.append((cname, f, offset + k * f.width, tok))
            if f.kind != "X":
                tok += 1
        offset += f.total_width
    n_tokens = tok
    return out, n_tokens


def _same_number(a: str, b: str) -> bool:
    try:
        x = float(a.strip().replace("D", "E").replace("d", "e"))
        y = float(b.strip().replace("D", "E").replace("d", "e"))
    except ValueError:
        return a.strip() == b.strip()
    return x == y or abs(x - y) <= 1e-12 * max(abs(x), abs(y))


def _choose_mode(sample: list[str], defn: GdfDefinition, layout, n_tokens: int) -> tuple[str, str]:
    """Pick fixed-width or delimited parsing, with the reason.

    Fixed-width is the standard, so it wins ties. When both readings parse as
    numbers but give different values, the widths in the .dfn do not match the
    records; spaces are then trusted only if the records are also longer than
    the .dfn says (a sign the widths are wrong), and the ambiguity is reported.
    """
    if any("\t" in ln for ln in sample):
        return "tab-delimited", "the records contain tab characters"
    width = defn.record_width
    if width is None:
        return "whitespace-delimited", "some field widths in the .dfn are unreadable"
    numeric = [(f, off, i) for _, f, off, i in layout if f.numeric]
    fw_bad = sum(_bad_number(ln[off:off + f.width]) for ln in sample for f, off, _ in numeric)
    ws_bad = 0
    differ = 0  # numeric values the two readings give differently, on lines both read cleanly
    for ln in sample:
        toks = ln.split()
        if len(toks) != n_tokens:
            ws_bad += len(numeric) or 1
            continue
        bad = sum(_bad_number(toks[i]) for _, _, i in numeric)
        ws_bad += bad
        if bad == 0:
            differ += sum(not _same_number(ln[off:off + f.width], toks[i]) for f, off, i in numeric)
    if fw_bad < ws_bad or (fw_bad == ws_bad and differ == 0):
        return "fixed-width", "records parse cleanly with the widths defined in the .dfn"
    if ws_bad < fw_bad:
        return ("whitespace-delimited", f"the .dfn widths misread {fw_bad} value(s) in the first {len(sample)} "
                f"records while splitting on spaces misread {ws_bad}")
    longer = sum(len(ln.rstrip()) > width for ln in sample)
    if longer > len(sample) / 2:
        return ("whitespace-delimited", f"{longer} of the first {len(sample)} records are longer than the {width} "
                f"characters the .dfn defines, and its widths split {differ} value(s) differently from the spaces "
                "between them")
    return ("fixed-width", f"AMBIGUOUS: splitting on spaces would give {differ} different value(s) in the first "
            f"{len(sample)} records; the widths defined in the .dfn were used. Check the values")


@dataclass
class _Plan:
    """How the records of a file are split, decided from its first data records."""

    strip: int  # characters of record-type prefix removed from each record
    layout: list  # (column, field, offset, token index) of every column
    n_tokens: int
    mode: str
    notes: list[str]
    warnings: list[str]


def _skip_types(defn: GdfDefinition) -> set[str]:
    """Record types that never hold data: those the .dfn declares for other
    records, plus the ones the standard reserves (a PROJ record may sit in the
    .dat undeclared)."""
    return {rt[:4] for rt in defn.other_record_types if rt} | set(NON_DATA_RECORD_TYPES)


def _is_other_record(line: str, skip_types: set[str], defn: GdfDefinition) -> bool:
    head = line[:4].upper()
    return head in skip_types and head != defn.data_rt[:4]


def _skipped_note(skipped_by_type: dict[str, int]) -> str:
    return "Non-data records skipped: " + ", ".join(f"{k} {v}" for k, v in sorted(skipped_by_type.items())) + "."


def _plan(data_lines: list[str], defn: GdfDefinition, max_array: int) -> _Plan:
    """Decide the record-type prefix, the column names and the splitting mode."""
    notes: list[str] = []
    probe = data_lines[:500]
    strip = 0
    if defn.data_rt:
        frac = np.mean([ln[:len(defn.data_rt)].upper() == defn.data_rt for ln in probe])
        if frac >= 0.9:
            strip = defn.rt_width or len(defn.data_rt)
        else:
            notes.append(f"The .dfn declares RT={defn.data_rt} but the records carry no '{defn.data_rt}' prefix; "
                         "they were read without one.")
    elif np.mean([ln[:4].upper() == "DATA" for ln in probe]) >= 0.9:
        strip = 4
        notes.append("The records start with 'DATA' although the .dfn declares no record type; the prefix was "
                     "removed.")
    layout, n_tokens = _layout(defn, max_array)
    names = [c for c, *_ in layout]
    if len(set(names)) != len(names):
        seen: dict[str, int] = {}
        uniq = []
        for c in names:
            seen[c] = seen.get(c, 0) + 1
            uniq.append(c if seen[c] == 1 else f"{c}_{seen[c]}")
        layout = [(u, *rest) for u, (_, *rest) in zip(uniq, layout)]
        notes.append("Duplicate field names in the .dfn were made unique.")
    for f in defn.fields:
        if f.count > max_array:
            notes.append(f"Array field '{f.name}' ({f.count} values per record) was not imported: arrays longer "
                         f"than {max_array} values are skipped (this toolkit processes scalar magnetic channels).")
    body = [ln[strip:] for ln in data_lines[:300]]
    mode, why = _choose_mode(body, defn, layout, n_tokens)
    notes.append(f"Records read as {mode} ({why}).")
    warnings = [f"The records can be read two ways that give different values: {why}."] \
        if why.startswith("AMBIGUOUS") else []
    return _Plan(strip=strip, layout=layout, n_tokens=n_tokens, mode=mode, notes=notes, warnings=warnings)


def _split_text(body: list[str], raw_lines: list[str], numbers, plan: _Plan, defn: GdfDefinition,
                budget: int, want: set[str] | None = None):
    """Split text records into string tokens.

    Returns ({column: [token per record]}, keep mask, malformed records (at most
    ``budget``), number of records longer than the defined width).
    """
    n = len(body)
    keep = np.ones(n, dtype=bool)
    malformed: list[dict[str, Any]] = []
    cols: dict[str, list[str]] = {}
    over = 0
    layout = [it for it in plan.layout if want is None or it[0] in want]
    if plan.mode == "fixed-width":
        width = defn.record_width or 0
        for j, b in enumerate(body):
            n_chars = len(b.rstrip())
            over += n_chars > width
            if n_chars < width / 2:
                keep[j] = False
                if len(malformed) < budget:
                    malformed.append({"line": int(numbers[j]), "reason": f"record is {n_chars} characters long; "
                                      f"the .dfn defines {width}", "text": raw_lines[j][:120]})
        for cname, f, off, _ in layout:
            cols[cname] = [b[off:off + f.width] for b in body]
    else:
        if plan.mode == "tab-delimited":
            toks = [b.split("\t") for b in body]
            for t in toks:
                while len(t) > plan.n_tokens and not t[-1].strip():
                    t.pop()
        else:
            toks = [b.split() for b in body]
        for j, t in enumerate(toks):
            if len(t) != plan.n_tokens:
                keep[j] = False
                if len(malformed) < budget:
                    malformed.append({"line": int(numbers[j]), "reason": f"expected {plan.n_tokens} fields, found "
                                      f"{len(t)}", "text": raw_lines[j][:120]})
        for cname, _, _, idx in layout:
            cols[cname] = [t[idx] if k else "" for t, k in zip(toks, keep)]
    return cols, keep, malformed, over


def _over_note(over: int, width: int) -> str:
    return (f"{over} record(s) are longer than the record width defined in the .dfn ({width} characters); the "
            "extra characters were ignored.")


def read_dat_text(text: str, defn: GdfDefinition, *, max_records: int | None = None,
                  max_array: int = MAX_ARRAY_COLUMNS) -> GdfRead:
    """Split the records of a ``.dat`` text according to ``defn`` (string columns).

    Used for previews. :func:`read_dat_file` reads whole files.
    """
    lines = text.splitlines()
    skip_types = _skip_types(defn)
    skipped_by_type: dict[str, int] = {}
    data_lines: list[str] = []
    numbers: list[int] = []
    n_comment = 0
    for i, ln in enumerate(lines, start=1):
        if not ln.strip():
            continue
        if _is_other_record(ln, skip_types, defn):
            n_comment += 1
            head = ln[:4].upper()
            skipped_by_type[head] = skipped_by_type.get(head, 0) + 1
            continue
        data_lines.append(ln.rstrip("\r\n"))
        numbers.append(i)
        if max_records is not None and len(data_lines) >= max_records:
            break
    if not data_lines:
        raise ImportFormatError("No data records were found in the .dat file.")
    notes = [_skipped_note(skipped_by_type)] if skipped_by_type else []
    plan = _plan(data_lines, defn, max_array)
    notes.extend(plan.notes)
    body = [ln[plan.strip:] for ln in data_lines] if plan.strip else data_lines
    cols, keep, malformed, over = _split_text(body, data_lines, numbers, plan, defn, 1000)
    if over:
        notes.append(_over_note(over, defn.record_width or 0))
    names = [c for c, *_ in plan.layout]
    frame = pd.DataFrame({c: pd.array(cols[c], dtype="string") for c in names})
    frame = frame.loc[keep].reset_index(drop=True)
    for c in names:
        frame[c] = frame[c].str.strip()

    null_counts: dict[str, int] = {}
    for cname, f, _, _ in plan.layout:
        s = frame[cname]
        if f.kind == "D":
            s = s.str.replace(D_EXPONENT_RE, "E", regex=True)
        if f.null is not None:
            if f.numeric:
                nv = _null_number(f.null)
                if nv is not None:
                    vals = pd.to_numeric(s, errors="coerce").to_numpy(float)
                    hit = _is_null(vals, nv)
                    if hit.any():
                        s = s.mask(hit)
                        null_counts[cname] = int(hit.sum())
            else:
                hit = (s == f.null.strip()).fillna(False).to_numpy(bool)
                if hit.any():
                    s = s.mask(hit)
                    null_counts[cname] = int(hit.sum())
        frame[cname] = s
    if null_counts:
        notes.append(_null_note(null_counts))
    frame["_source_line"] = np.asarray(numbers, dtype=np.int64)[keep]
    return GdfRead(frame=frame, columns=names, mode=plan.mode, n_lines_total=len(lines), n_comment_lines=n_comment,
                   n_malformed=int((~keep).sum()), malformed=malformed, null_counts=null_counts,
                   column_info=_column_info(plan), notes=notes, warnings=list(plan.warnings))


def _column_info(plan: _Plan) -> dict[str, dict[str, Any]]:
    return {c: {"field": f.name, "format": f.fmt, "unit": f.unit, "null": f.null, "long_name": f.long_name,
                "comment": f.comment} for c, f, _, _ in plan.layout}


def _null_number(null: str) -> float | None:
    try:
        return float(null.replace("D", "E").replace("d", "e"))
    except ValueError:
        return None


def _is_null(vals: np.ndarray, nv: float) -> np.ndarray:
    return np.isclose(vals, nv, rtol=0.0, atol=1e-9 * max(1.0, abs(nv)))


def _null_note(null_counts: dict[str, int]) -> str:
    return "Values equal to the NULL declared in the .dfn were set to missing: " + ", ".join(
        f"'{c}' {n}" for c, n in null_counts.items()) + "."


# ---------------------------------------------------------------------------
# Reading whole files: chunk by chunk, numbers converted as they are read
# ---------------------------------------------------------------------------

#: Bytes read at a time by :func:`read_dat_file`. Records are converted to numbers
#: chunk by chunk, so the memory needed stays close to that of the final table.
CHUNK_BYTES = 32 << 20
#: Fortran ``D`` exponents (``0.1234D+03``), rewritten as ``E`` before conversion.
D_EXPONENT_RE = r"(?<=\d)[dD](?=[+-]?\d)"
#: Spellings of "not a number" that mean missing, not malformed.
NAN_TOKENS = frozenset({"nan", "NaN", "NAN", "-nan", "+nan"})
_WHITESPACE_BYTE = np.zeros(256, dtype=bool)
_WHITESPACE_BYTE[[9, 10, 11, 12, 13, 28, 29, 30, 31, 32]] = True  # what str.strip() removes, for ASCII


def _gather(a: np.ndarray, starts: np.ndarray, lengths: np.ndarray, off: int, width: int,
            pad: int = 32) -> np.ndarray:
    """Bytes ``off`` .. ``off + width`` of each line as an (n, width) array; past
    the end of a line the bytes are ``pad`` (a space, as for a short record)."""
    pos = off + np.arange(width)
    m = a[np.minimum(starts[:, None] + pos[None, :], len(a) - 1)]
    m[pos[None, :] >= lengths[:, None]] = pad
    return m


def _fast_numbers(s, kind: str) -> np.ndarray | None:
    """Arrow string array -> float64 (blank -> NaN), or None if any token is not a
    plain number (the caller then uses :func:`_slow_numbers`)."""
    import pyarrow as pa
    import pyarrow.compute as pc

    t = pc.utf8_trim_whitespace(s)
    if kind == "D":
        t = pc.replace_substring(pc.replace_substring(t, "D", "E"), "d", "e")
    t = pc.if_else(pc.equal(t, ""), pa.scalar(None, pa.string()), t)
    try:
        out = t.cast(pa.float64())
    except (pa.ArrowInvalid, pa.ArrowNotImplementedError):
        return None
    # A copy in NumPy's memory: Arrow's buffers go back to its pool at once and are
    # reused for the next chunk (its allocator keeps freed memory rather than
    # returning it to the system).
    return np.array(out.to_numpy(zero_copy_only=False), dtype=np.float64, copy=True)


def _slow_numbers(tokens, kind: str, nodata: frozenset[str]) -> tuple[np.ndarray, np.ndarray]:
    """Tokens -> (float64, mask of tokens that are not numbers), with the rules of
    the delimited-text importer: blanks, no-data tokens and NaN spellings are
    missing; anything else that does not parse is reported as non-numeric."""
    s = pd.Series(tokens, dtype="string").str.strip()
    if kind == "D":
        s = s.str.replace(D_EXPONENT_RE, "E", regex=True)
    missing = (s.isna() | (s == "") | s.isin(nodata) | s.isin(NAN_TOKENS)).to_numpy(bool)
    num = pd.to_numeric(s.where(~missing), errors="coerce").to_numpy(float)
    return num, np.isnan(num) & ~missing


def _numbers_from_bytes(m: np.ndarray, kind: str, nodata: frozenset[str]):
    """(n, width) ASCII bytes -> (float64, non-numeric mask or None)."""
    import pyarrow as pa

    n, width = m.shape
    if n == 0:
        return np.empty(0), None
    buf = np.ascontiguousarray(m)
    arr = pa.FixedSizeBinaryArray.from_buffers(pa.binary(width), n, [None, pa.py_buffer(buf)])
    vals = _fast_numbers(arr.cast(pa.binary()).cast(pa.string()), kind)
    if vals is not None:
        return vals, None
    return _slow_numbers(buf.view(f"S{width}").ravel().astype(f"U{width}"), kind, nodata)


def _numbers_from_tokens(tokens: list[str], kind: str, nodata: frozenset[str]):
    import pyarrow as pa

    if not tokens:
        return np.empty(0), None
    vals = _fast_numbers(pa.array(tokens, pa.string()), kind)
    if vals is not None:
        return vals, None
    return _slow_numbers(tokens, kind, nodata)


class _Reader:
    """Accumulates the columns of a .dat read chunk by chunk."""

    def __init__(self, defn: GdfDefinition, plan: _Plan, want: set[str] | None, nodata: frozenset[str]):
        self.defn = defn
        self.plan = plan
        self.nodata = nodata
        self.emit = [it for it in plan.layout if want is None or it[0] in want]
        self.parts: dict[str, list[np.ndarray]] = {c: [] for c, *_ in self.emit}
        self.line_parts: list[np.ndarray] = []
        self.n_lines = 0
        self.n_records = 0
        self.skipped: dict[str, int] = {}
        self.malformed: list[dict[str, Any]] = []
        self.n_malformed = 0
        self.over = 0
        self.null_counts: dict[str, int] = {}
        self.missing: dict[str, int] = {}
        self.bad_counts: dict[str, int] = {}
        self.bad_lines: dict[str, list[int]] = {}
        self.latin1 = False
        #: Threads that convert the columns of a chunk in parallel (Arrow releases the GIL).
        self.pool = None
        skip = _skip_types(defn)
        data4 = defn.data_rt[:4].encode("latin-1")
        self.skip_keys = np.array([t.encode("latin-1") for t in skip if t.encode("latin-1") != data4] or [b"\xff"],
                                  dtype="S4")

    # -- values ---------------------------------------------------------------------
    def _add(self, cname: str, f: GdfField, vals, bad, numbers: np.ndarray) -> None:
        """Store one chunk of a column, applying its NULL and counting what is missing."""
        if f.numeric:
            if f.null is not None:
                nv = _null_number(f.null)
                if nv is not None:
                    hit = _is_null(vals, nv)
                    if hit.any():
                        vals = vals.copy() if not vals.flags.writeable else vals
                        vals[hit] = np.nan
                        self.null_counts[cname] = self.null_counts.get(cname, 0) + int(hit.sum())
            nan = np.isnan(vals)
            n_bad = int(bad.sum()) if bad is not None else 0
            self.missing[cname] = self.missing.get(cname, 0) + int(nan.sum()) - n_bad
            if n_bad:
                self.bad_counts[cname] = self.bad_counts.get(cname, 0) + n_bad
                lst = self.bad_lines.setdefault(cname, [])
                if len(lst) < 10:
                    lst.extend(int(v) for v in numbers[bad][:10 - len(lst)])
        else:
            vals = np.asarray(vals, dtype=object)
            if f.null is not None:
                hit = vals == f.null.strip()
                if hit.any():
                    vals[hit] = None
                    self.null_counts[cname] = self.null_counts.get(cname, 0) + int(hit.sum())
        self.parts[cname].append(vals)

    # -- chunks -----------------------------------------------------------------------
    def chunk(self, buf: bytes) -> None:
        """Read a chunk of whole lines (``buf`` ends with a newline)."""
        line0 = self.n_lines
        a = np.frombuffer(buf, np.uint8)
        nl = np.flatnonzero(a == 10)
        self.n_lines += len(nl)
        if not len(nl):
            return
        if (a >= 128).any():  # byte offsets are not character offsets: split as text
            try:
                text = buf.decode("utf-8")
            except UnicodeDecodeError:
                text = buf.decode("latin-1")
                self.latin1 = True
            self._text_lines([ln[:-1] if ln.endswith(chr(13)) else ln for ln in text.split(chr(10))[:-1]], line0)
            return
        n_lines = len(nl)
        starts = np.empty(n_lines, np.int64)
        starts[0] = 0
        starts[1:] = nl[:-1] + 1
        ends = nl.astype(np.int64)
        ends -= (ends > starts) & (a[np.maximum(ends - 1, 0)] == 13)  # CR of a CR LF
        # Lines of one length (the usual fixed-width file): the chunk is a 2-D array of bytes.
        stride = int(nl[0]) + 1
        length = int(ends[0])
        grid = None
        if n_lines * stride == len(a) and np.all(ends - starts == length):
            grid = a.reshape(n_lines, stride)
            body = grid[:, :length]
            # With no control characters in the records (the usual case), a byte is not
            # whitespace exactly when it is above the space (32); else use the table.
            nonws = body > 32 if body.min(initial=255) >= 32 else ~_WHITESPACE_BYTE[body]
            nonblank = nonws.any(axis=1)
            head = np.zeros((n_lines, 4), np.uint8)
            head[:, :min(4, length)] = grid[:, :min(4, length)]
        else:
            nonws = None
            cs = np.zeros(len(a) + 1, np.int64)
            np.cumsum(~_WHITESPACE_BYTE[a], out=cs[1:])
            nonblank = cs[ends] > cs[starts]
            head = _gather(a, starts, ends - starts, 0, 4, pad=0)
        head[(head >= 97) & (head <= 122)] -= 32
        keys = head.view("S4").ravel()
        other = nonblank & np.isin(keys, self.skip_keys)
        if other.any():
            for k, c in zip(*np.unique(keys[other], return_counts=True)):
                key = k.decode("latin-1")
                self.skipped[key] = self.skipped.get(key, 0) + int(c)
        data = nonblank & ~other
        all_data = bool(data.all())
        numbers = line0 + 1 + np.flatnonzero(data)
        if self.plan.mode != "fixed-width":
            text = buf.decode("ascii")
            lines = [text[s:e] for s, e in zip(starts[data], ends[data])]
            self._records([ln[self.plan.strip:] for ln in lines], lines, numbers)
            return
        width = self.defn.record_width or 0
        strip = self.plan.strip
        k = max(-(-width // 2) - 1, 0)  # a record is malformed if nothing but spaces from here on
        d_ends = ends[data]
        d_starts = np.minimum(starts[data] + strip, d_ends)
        if nonws is not None:
            nw = nonws if all_data else nonws[data]
            short = ~nw[:, strip + k:].any(axis=1) if strip + k < length else np.ones(len(nw), bool)
            self.over += int(nw[:, strip + width:].any(axis=1).sum()) if strip + width < length else 0
        else:
            short = cs[d_ends] == cs[np.minimum(d_starts + k, d_ends)]
            self.over += int(np.sum(cs[d_ends] > cs[np.minimum(d_starts + width, d_ends)]))
        if short.any():
            self.n_malformed += int(short.sum())
            for j in np.flatnonzero(short)[: max(0, 1000 - len(self.malformed))]:
                line = buf[starts[data][j]:d_ends[j]].decode("ascii")
                n_chars = len(line[strip:].rstrip())
                self.malformed.append({"line": int(numbers[j]), "reason": f"record is {n_chars} characters long; "
                                       f"the .dfn defines {width}", "text": line[:120]})
        keep = ~short
        k_starts, k_lens, k_nums = d_starts[keep], (d_ends - d_starts)[keep], numbers[keep]
        direct = grid is not None and all_data and not short.any()

        def column(item):
            cname, f, off, _ = item
            lo = strip + off
            if direct and lo + f.width <= length:
                m = grid[:, lo:lo + f.width]
            else:
                m = _gather(a, k_starts, k_lens, off, f.width)
            if f.numeric:
                return _numbers_from_bytes(m, f.kind, self.nodata)
            u = np.ascontiguousarray(m).view(f"S{f.width}").ravel().astype(f"U{f.width}")
            return np.char.strip(u), None

        results = list(self.pool.map(column, self.emit)) if self.pool else [column(it) for it in self.emit]
        for (cname, f, _, _), (vals, bad) in zip(self.emit, results):
            self._add(cname, f, vals, bad, k_nums)
        self.line_parts.append(k_nums)
        self.n_records += len(k_nums)

    def _text_lines(self, lines: list[str], line0: int) -> None:
        """Physical lines (terminators removed) of a chunk that must be split as text."""
        skip = _skip_types(self.defn)
        data_lines, numbers = [], []
        for j, ln in enumerate(lines):
            if not ln.strip():
                continue
            if _is_other_record(ln, skip, self.defn):
                head = ln[:4].upper()
                self.skipped[head] = self.skipped.get(head, 0) + 1
                continue
            data_lines.append(ln.rstrip("\r\n"))
            numbers.append(line0 + 1 + j)
        strip = self.plan.strip
        self._records([ln[strip:] for ln in data_lines] if strip else data_lines, data_lines,
                      np.asarray(numbers, np.int64))

    def _records(self, body: list[str], raw_lines: list[str], numbers: np.ndarray) -> None:
        want = {c for c, *_ in self.emit}
        cols, keep, malformed, over = _split_text(body, raw_lines, numbers, self.plan, self.defn,
                                                  max(0, 1000 - len(self.malformed)), want)
        self.over += over
        self.malformed.extend(malformed)
        self.n_malformed += int((~keep).sum())
        k_nums = numbers[keep]
        for cname, f, _, _ in self.emit:
            toks = [t for t, k in zip(cols[cname], keep) if k]
            if f.numeric:
                vals, bad = _numbers_from_tokens(toks, f.kind, self.nodata)
            else:
                vals, bad = np.array([t.strip() for t in toks], dtype=object), None
            self._add(cname, f, vals, bad, k_nums)
        self.line_parts.append(k_nums)
        self.n_records += len(k_nums)

    # -- result --------------------------------------------------------------------------
    def frame(self) -> pd.DataFrame:
        data: dict[str, Any] = {}
        for cname, f, _, _ in self.emit:
            parts = self.parts.pop(cname)
            if f.numeric:
                data[cname] = np.concatenate(parts) if parts else np.empty(0)
            else:
                data[cname] = pd.array(np.concatenate(parts) if parts else np.empty(0, object), dtype="string")
            del parts
        data["_source_line"] = np.concatenate(self.line_parts) if self.line_parts else np.empty(0, np.int64)
        return pd.DataFrame(data, copy=False)


def _first_data_lines(path: Path, defn: GdfDefinition, n: int = 500) -> tuple[list[str], bool]:
    """The first ``n`` data records (as text), and whether lines end with a lone CR."""
    skip = _skip_types(defn)
    out: list[str] = []
    lone_cr = False
    carry = b""
    with open(path, "rb") as fh:
        while len(out) < n:
            block = fh.read(4 << 20)
            buf = carry + block
            if not block:
                cut = len(buf)
            else:
                cut = buf.rfind(b"\n") + 1
                if cut == 0:
                    if b"\r" in buf and buf.count(b"\r") > 1:
                        lone_cr = True
                        break
                    carry = buf
                    continue
            part, carry = buf[:cut], buf[cut:]
            if part.count(b"\r") > part.count(b"\r\n"):
                lone_cr = True
                break
            try:
                text = part.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = part.decode("latin-1")
            for ln in text.splitlines():
                if ln.strip() and not _is_other_record(ln, skip, defn):
                    out.append(ln.rstrip("\r\n"))
                    if len(out) >= n:
                        break
            if not block:
                break
    return out, lone_cr


def read_dat_file(path: str | Path, defn: GdfDefinition, *, columns: list[str] | None = None,
                  nodata_tokens: tuple[str, ...] | frozenset[str] = (), max_array: int = MAX_ARRAY_COLUMNS,
                  chunk_bytes: int = CHUNK_BYTES, progress=None, max_bytes: int | None = None) -> GdfRead:
    """Read a whole ``.dat``: numeric fields become float64, text fields strings.

    The file is read in chunks of ``chunk_bytes`` and each chunk is converted at
    once, so the memory needed is about that of the final table (8 bytes per
    value), not of the text. The rules are those of :func:`read_dat_text`
    followed by the importer's numeric conversion: declared NULLs, blanks,
    ``nodata_tokens`` and NaN spellings are missing and counted; other tokens
    that are not numbers are counted as non-numeric, with their line numbers.

    ``columns`` limits the columns read (all by default); ``progress(fraction,
    message)`` is called after each chunk. The SHA-256 of the file is computed
    on the same pass. ``max_bytes`` stops after about that many bytes (whole
    records), to check the head of a large file: ``sha256`` is then empty and
    ``bytes_read`` tells how much was read.
    """
    path = Path(path)
    size = max(path.stat().st_size, 1)
    first, lone_cr = _first_data_lines(path, defn)
    if lone_cr:  # old Macintosh line ends: rare, and read whole
        return _read_whole(path, defn, columns, frozenset(nodata_tokens), max_array)
    if not first:
        raise ImportFormatError("No data records were found in the .dat file.")
    plan = _plan(first, defn, max_array)
    names = [c for c, *_ in plan.layout]
    want = None
    if columns is not None:
        unknown = [c for c in columns if c not in names]
        if unknown:
            raise ImportFormatError(f"Column(s) {unknown} are not defined in the .dfn; it defines {names}.")
        want = set(columns)
    rd = _Reader(defn, plan, want, frozenset(nodata_tokens))
    digest = hashlib.sha256()
    done = 0
    carry = b""
    first_block = True
    workers = min(8, os.cpu_count() or 1, max(1, len(rd.emit)))
    if workers > 1 and size > 4 * chunk_bytes:
        rd.pool = ThreadPoolExecutor(max_workers=workers)
    sampled = False
    hasher = ThreadPoolExecutor(max_workers=1) if rd.pool else None  # hashes while the records are parsed
    with rd.pool or contextlib.nullcontext(), hasher or contextlib.nullcontext(), open(path, "rb") as fh:
        while True:
            if max_bytes is not None and done >= max_bytes:
                sampled = fh.read(1) != b""  # stopped before the end of the file
                if not sampled and carry.strip():  # the end after all: its last line has no newline
                    rd.chunk(carry + bytes([10]))
                break
            block = fh.read(chunk_bytes if max_bytes is None else max(1, min(chunk_bytes, max_bytes - done)))
            if hasher:
                hasher.submit(digest.update, block)  # one worker: the blocks are hashed in order
            else:
                digest.update(block)
            if first_block and block.startswith(b"\xef\xbb\xbf"):
                block = block[3:]
            first_block = False
            if not block:
                if carry.strip():
                    rd.chunk(carry + b"\n")
                break
            done += len(block)
            buf = carry + block
            cut = buf.rfind(b"\n") + 1
            if cut:
                rd.chunk(buf[:cut])
                carry = buf[cut:]
            else:
                carry = buf
            if progress is not None:
                progress(done / size, f"Read {rd.n_records:,} records")
    _release_arrow_memory()
    if not rd.n_records and not rd.n_malformed:
        raise ImportFormatError("No data records were found in the .dat file.")
    notes = [_skipped_note(rd.skipped)] if rd.skipped else []
    notes.extend(plan.notes)
    if rd.over:
        notes.append(_over_note(rd.over, defn.record_width or 0))
    if want is not None:
        notes.append(f"{len(rd.emit)} of the {len(names)} columns defined in the .dfn were imported (chosen at "
                     "import); the others were not read.")
    if rd.null_counts:
        notes.append(_null_note(rd.null_counts))
    frame = rd.frame()
    non_numeric = {c: {"count": n, "first_lines": rd.bad_lines.get(c, [])} for c, n in rd.bad_counts.items()}
    return GdfRead(frame=frame, columns=[c for c, *_ in rd.emit], mode=plan.mode, n_lines_total=rd.n_lines,
                   n_comment_lines=sum(rd.skipped.values()), n_malformed=rd.n_malformed, malformed=rd.malformed,
                   null_counts=rd.null_counts, column_info={c: v for c, v in _column_info(plan).items()
                                                            if want is None or c in want},
                   notes=notes, warnings=list(plan.warnings), non_numeric=non_numeric,
                   missing={c: rd.missing.get(c, 0) for c, f, _, _ in rd.emit if f.numeric},
                   sha256="" if sampled else digest.hexdigest(), encoding="latin-1" if rd.latin1 else "utf-8",
                   bytes_read=done if sampled else size, sampled=sampled)


def _release_arrow_memory() -> None:
    """Return the memory Arrow's pool keeps after use to the system."""
    try:
        import pyarrow as pa

        pa.default_memory_pool().release_unused()
    except Exception:  # noqa: BLE001 - only memory housekeeping
        pass


def _read_whole(path: Path, defn: GdfDefinition, columns, nodata: frozenset[str], max_array: int) -> GdfRead:
    """Read a .dat whose lines end with a lone CR: all at once, through read_dat_text."""
    raw = path.read_bytes()
    try:
        text, enc = raw.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        text, enc = raw.decode("latin-1"), "latin-1"
    r = read_dat_text(text, defn, max_array=max_array)
    info = {c: (f, off) for c, f, off, _ in _plan_layout(defn, max_array)}
    keep_cols = [c for c in r.columns if columns is None or c in columns]
    if columns is not None:
        unknown = [c for c in columns if c not in r.columns]
        if unknown:
            raise ImportFormatError(f"Column(s) {unknown} are not defined in the .dfn; it defines {r.columns}.")
    lines = r.frame["_source_line"].to_numpy(np.int64)
    data: dict[str, Any] = {}
    missing: dict[str, int] = {}
    non_numeric: dict[str, dict[str, Any]] = {}
    for c in keep_cols:
        f = info[c][0] if c in info else None
        if f is not None and f.numeric:
            vals, bad = _slow_numbers(r.frame[c], "F", nodata)  # D exponents were rewritten by read_dat_text
            missing[c] = int((np.isnan(vals) & ~bad).sum())
            if bad.any():
                non_numeric[c] = {"count": int(bad.sum()), "first_lines": [int(v) for v in lines[bad][:10]]}
            data[c] = vals
        else:
            data[c] = r.frame[c]
    data["_source_line"] = lines
    r.frame = pd.DataFrame(data)
    r.columns = keep_cols
    r.missing, r.non_numeric = missing, non_numeric
    r.sha256, r.encoding = hashlib.sha256(raw).hexdigest(), enc
    r.notes.append("Lines end with a carriage return only; the file was read whole.")
    return r


def _plan_layout(defn: GdfDefinition, max_array: int):
    """The column layout with duplicate names made unique (as :func:`_plan` does)."""
    layout, _ = _layout(defn, max_array)
    seen: dict[str, int] = {}
    out = []
    for c, *rest in layout:
        seen[c] = seen.get(c, 0) + 1
        out.append((c if seen[c] == 1 else f"{c}_{seen[c]}", *rest))
    return out


# ---------------------------------------------------------------------------
# File discovery and the coordinate-system hint
# ---------------------------------------------------------------------------


def sidecars(path: str | Path) -> dict[str, Path]:
    """Files with the same stem next to ``path``, keyed by lower-case suffix."""
    p = Path(path)
    out: dict[str, Path] = {}
    try:
        for q in p.parent.iterdir():
            if q.is_file() and q.stem.lower() == p.stem.lower() and q.suffix.lower() in SIDECAR_SUFFIXES:
                out[q.suffix.lower()] = q
    except OSError:
        pass
    return out


def find_dfn(path: str | Path) -> Path | None:
    """The ``.dfn`` that defines ``path`` (``path`` itself if it is one)."""
    p = Path(path)
    if p.suffix.lower() == ".dfn":
        return p
    return sidecars(p).get(".dfn")


def is_aseg_gdf(path: str | Path) -> bool:
    """True for a ``.dat``/``.dfn`` that has the matching other half of the pair."""
    p = Path(path)
    if p.suffix.lower() not in (".dat", ".dfn"):
        return False
    sc = sidecars(p)
    return ".dfn" in sc and ".dat" in sc


def data_file(path: str | Path) -> Path:
    """The ``.dat`` of a GDF2 file set, given either of its files."""
    p = Path(path)
    if p.suffix.lower() == ".dfn":
        dat = sidecars(p).get(".dat")
        if dat is None:
            raise ImportFormatError(f"No .dat file found next to {p.name}.")
        return dat
    return p


def proj_records(path: str | Path, max_bytes: int = 2_000_000) -> list[tuple[str, str]]:
    """``PROJ`` records found in the file set: [(file name, record text)]."""
    out: list[tuple[str, str]] = []
    for suffix, q in sorted(sidecars(path).items()):
        try:
            with open(q, "rb") as fh:
                head = fh.read(max_bytes)
        except OSError:
            continue
        text = head.decode("latin-1")
        for ln in text.splitlines()[:5000]:
            if ln[:4].upper() == "PROJ" and len(ln.strip()) > 4:
                out.append((q.name, ln.rstrip()))
    return out


def describe_proj(record: str) -> dict[str, str]:
    """Coordinate-system name and datum from a PROJ record.

    The standard lays the record out as A40 name + A40 datum + numbers, but real
    files pad loosely, so fields are split on runs of two or more spaces.
    """
    body = record[4:]
    if "+++" in body:  # the standard's printed examples show spaces as '+'
        body = body.replace("+", " ")
    parts = [p.strip() for p in re.split(r"\s{2,}", body.strip()) if p.strip()]
    return {"coordsys": parts[0] if parts else "", "datum": parts[1] if len(parts) > 1 else "",
            "record": record.strip()}


def crs_hint(path: str | Path, defn: GdfDefinition | None = None) -> dict[str, Any] | None:
    """A CRS suggestion for the file set, or None if nothing in it names one.

    The PROJ record (the standard's place for it) comes first. Without one, the
    coordinate attributes of the .dfn fields are used (``epsgcode=``, or
    Intrepid's ``IntrepidDatumString``/``IntrepidProjectionString``), as written
    by Geoscience Australia's delivery system. Either way the CRS is suggested,
    never applied. Returns {"source", "file", "coordsys", "datum", "record",
    "epsg", "epsg_name", "message", "conflicts"}; ``conflicts`` lists places
    where the file set contradicts itself.
    """
    if defn is None:
        dfn = find_dfn(path)
        if dfn is not None:
            try:
                defn = parse_dfn(Path(dfn).read_bytes().decode("latin-1"), str(dfn))
            except (OSError, ImportFormatError):
                defn = None
    attrs = field_crs(defn) if defn is not None else None
    recs = proj_records(path)
    if not recs:
        return attrs
    fname, rec = recs[0]
    d = describe_proj(rec)
    match = epsg_for_name(d["coordsys"]) if d["coordsys"] else None
    if match:
        msg = (f"The PROJ record in {fname} names the coordinate system '{d['coordsys']}', whose EPSG name is "
               f"'{match[1]}' ({match[0]}). It is suggested, not applied: confirm it before importing.")
    else:
        msg = (f"The PROJ record in {fname} names the coordinate system '{d['coordsys']}' (datum "
               f"'{d['datum']}'). It has no exact EPSG name match; declare the matching CRS yourself.")
    conflicts = list(attrs["conflicts"]) if attrs else []
    if attrs and match and attrs["epsg"] and attrs["epsg"] != match[0] and attrs["projected"]:
        conflicts.append(f"The PROJ record names {match[0]} ({match[1]}), but the .dfn's field attributes describe "
                         f"the x/y as {attrs['epsg']} ({attrs['epsg_name']}). Check the survey documentation.")
    return {"source": "PROJ record", "file": fname, **d, "epsg": match[0] if match else None,
            "epsg_name": match[1] if match else None, "message": msg, "conflicts": conflicts}


#: Geographic CRSs of the datum names Intrepid writes (IntrepidDatumString).
INTREPID_GEOGRAPHIC = {"GDA94": "EPSG:4283", "GDA2020": "EPSG:7844", "AGD66": "EPSG:4202", "AGD84": "EPSG:4203",
                       "WGS84": "EPSG:4326"}


def intrepid_crs(datum: str, projection: str) -> str | None:
    """EPSG code for an Intrepid datum + projection pair, or None if not recognised.

    ``("GDA2020", "SUTM55")`` -> EPSG:7855 (GDA2020 / MGA zone 55); ``("GDA94",
    "GEODETIC")`` -> EPSG:4283. Only Australian datums and WGS 84 are known; the
    projected name is looked up exactly in the EPSG database.
    """
    d = re.sub(r"[\s_-]", "", datum.upper())
    p = re.sub(r"[\s_-]", "", projection.upper())
    if p in ("GEODETIC", "GEOGRAPHIC", "LATLONG", "LATLON"):
        return INTREPID_GEOGRAPHIC.get(d)
    m = re.fullmatch(r"([NS]?)(UTM|MGA|AMG)(\d{1,2})([NS]?)", p)
    if not m:
        return None
    hemi, zone = m.group(1) or m.group(4), int(m.group(3))
    if d in ("GDA94", "GDA2020"):
        name = f"{d} / MGA zone {zone}"
    elif d in ("AGD66", "AGD84"):
        name = f"{d} / AMG zone {zone}"
    elif d == "WGS84" and hemi:
        name = f"WGS 84 / UTM zone {zone}{hemi}"
    else:
        return None
    hit = epsg_for_name(name)
    return hit[0] if hit else None


def _crs_name(code: str) -> str:
    try:
        from pyproj import CRS

        return CRS.from_user_input(code).name
    except Exception:  # noqa: BLE001 - an unknown code is reported by name only
        return code


def field_crs(defn: GdfDefinition) -> dict[str, Any] | None:
    """The CRS the .dfn's field attributes give the coordinate fields.

    Returns None when no field carries CRS attributes; else a hint dict as
    :func:`crs_hint` (``source`` "field attributes") plus ``projected`` and
    ``fields`` ({field: (EPSG code, what it came from)}).
    """
    found: dict[str, tuple[str, str]] = {}
    conflicts: list[str] = []
    for f in defn.fields:
        a = {k.lower(): v for k, v in f.attributes.items()}
        ways: list[tuple[str, str]] = []
        epsg = next((v for k, v in a.items() if k in ("epsgcode", "epsg", "epsg_code")), None)
        if epsg and re.fullmatch(r"\d{4,6}", epsg.strip()):
            ways.append((f"EPSG:{epsg.strip()}", f"epsgcode={epsg.strip()}"))
        if "intrepiddatumstring" in a and "intrepidprojectionstring" in a:
            code = intrepid_crs(a["intrepiddatumstring"], a["intrepidprojectionstring"])
            how = (f"IntrepidDatumString={a['intrepiddatumstring']}, "
                   f"IntrepidProjectionString={a['intrepidprojectionstring']}")
            if code:
                ways.append((code, how))
            elif not ways:
                conflicts.append(f"Field '{f.name}' has {how}, which the toolkit does not recognise.")
        if not ways:
            continue
        found[f.name] = ways[0]
        if len({c for c, _ in ways}) > 1:
            conflicts.append(f"The .dfn describes field '{f.name}' two ways: {ways[0][1]} ({ways[0][0]}, "
                             f"{_crs_name(ways[0][0])}) and {ways[1][1]} ({ways[1][0]}, {_crs_name(ways[1][0])}).")
    if not found:
        return None
    try:
        from pyproj import CRS

        geographic = {n: CRS.from_user_input(c).is_geographic for n, (c, _) in found.items()}
    except Exception:  # noqa: BLE001
        geographic = {n: False for n in found}
    proj = {n: v for n, v in found.items() if not geographic[n]}
    pick = proj or found
    codes = sorted({c for c, _ in pick.values()})
    code = codes[0]
    if len(codes) > 1:
        conflicts.append("The coordinate fields name different CRSs: " + ", ".join(
            f"'{n}' {c}" for n, (c, _) in pick.items()) + ".")
    groups: dict[tuple[str, str], list[str]] = {}
    for n, (c, how) in found.items():
        groups.setdefault((c, how), []).append(n)
    described = "; ".join(f"{', '.join(ns)}: {c} ({_crs_name(c)}, from {how})" for (c, how), ns in groups.items())
    msg = (f"The file set has no PROJ record, but the .dfn's field attributes describe the coordinates: {described}. "
           f"{code} is suggested for the {'x/y' if proj else 'longitude/latitude'}, not applied: confirm it before "
           "importing.")
    return {"source": "field attributes", "file": Path(defn.path).name, "coordsys": _crs_name(code), "datum": "",
            "record": "", "epsg": code, "epsg_name": _crs_name(code), "message": msg, "conflicts": conflicts,
            "projected": bool(proj), "fields": found}


def column_names(defn: GdfDefinition, max_array: int = MAX_ARRAY_COLUMNS) -> list[str]:
    """The columns a file set gives (arrays expanded, duplicate names made unique)."""
    return [c for c, *_ in _plan_layout(defn, max_array)]


def role_hints(defn: GdfDefinition) -> dict[str, str]:
    """Roles implied by the standard's reserved coordinate names (EASTING ...)."""
    out: dict[str, str] = {}
    for f in defn.fields:
        up = f.name.upper()
        role = RESERVED_COORDINATES.get("LONGITUD" if up == "LONGITUDE" else up)
        if role and f.count == 1 and role not in out:
            out[role] = f.name
    return out


def long_name_columns(read: GdfRead) -> list[str]:
    """For each column, its DFN long name (NAME=) if given, else its field name."""
    out = []
    for c in read.columns:
        ln = read.column_info.get(c, {}).get("long_name")
        out.append(ln if ln else c)
    return out
