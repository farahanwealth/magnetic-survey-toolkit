"""Reading Geosoft (Oasis montaj) databases, ``.gdb``.

A Geosoft database is a table of **channels** (columns) by **lines**. The values of
one channel on one line are stored together in one block ("blob"), possibly
compressed. Geosoft does not publish the layout. This reader was written from the
format description of the open-source python-gdb project (J. Capriotti, 2026,
MIT licence), which was worked out from public survey files; no Geosoft software
and no code of that project is used here. It reads and never writes.

What is read
------------
* the channel table (name, type, array width) and the line table (name, line or tie,
  flight, version);
* the directory of current blobs, so that a superseded copy of a channel, which the
  file may still contain, is never returned;
* uncompressed data and both compressed forms: zlib ("size") and LZRW1 ("speed");
* each block's fiducial start and increment, used to line up channels of different
  length or sampling;
* the name and EPSG match of the coordinate system stored with each x/y channel pair.

Geosoft's "dummy" values (−1e32 and its integer counterparts) become NaN.

Anything that does not fit the description raises :class:`ImportFormatError` or is
reported in ``notes``/``warnings``; nothing is guessed silently.

Note: ESRI "file geodatabases" also end in ``.gdb`` but are *folders*, not files.
"""

from __future__ import annotations

import mmap
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from magsurvey.core.errors import ImportFormatError

MAGIC = b"!CBD"
BLOB_MAGIC = b"\xcc\xcc\x00\xff"
CHUNK_MAGIC = b"\x0f\x0e\xff\xfe\x12\x34\x56\x78"
RECORD = 128  # bytes of one symbol-table record
DIRECTORY = 280  # offset of the blob directory
LZRW1_PACKED, LZRW1_STORED = -186263865, -253635901

#: Geosoft type code -> (numpy type, dummy value)
TYPES: dict[int, tuple[str, float]] = {
    0: ("<i1", -127), 1: ("<u2", 65535), 2: ("<i2", -32767), 3: ("<i4", -2147483647), 4: ("<f4", -1.0e32),
    5: ("<f8", -1.0e32), 6: ("<u1", 255), 7: ("<u4", 4294967295), 8: ("<i8", -(2**63)), 9: ("<u8", 2**64 - 1),
}
LINE_NORMAL, LINE_GROUP = 100, 200
LINE_TYPES = {0: "line", 1: "base", 2: "tie", 3: "test", 4: "trend", 5: "special", 6: "random"}
FORMAT_TIME, FORMAT_DATE = 2, 3


@dataclass(frozen=True)
class Channel:
    slot: int
    name: str
    #: Geosoft type code; negative for text of that many bytes.
    type_code: int
    format_code: int = 0
    #: Values per record (more than 1 for an array channel).
    width: int = 1

    @property
    def is_text(self) -> bool:
        return self.type_code < 0


@dataclass(frozen=True)
class Line:
    slot: int
    name: str
    category: int
    line_type: str = "line"
    flight: int = 0


@dataclass(frozen=True)
class Blob:
    """One stored block: where it is and how its rows are numbered."""

    offset: int
    n_bytes: int
    rows: int
    type_code: int
    fid_start: float | None
    fid_step: float | None
    compressed: bool


@dataclass(frozen=True)
class CoordinateSystem:
    x: str
    y: str
    name: str
    datum: str = ""
    epsg: str | None = None
    epsg_name: str | None = None


@dataclass
class GdbTable:
    frame: pd.DataFrame
    #: Column -> {"unit": None, "channel": ..., ...}
    column_info: dict[str, dict[str, Any]]
    missing: dict[str, int]
    line_column: str
    type_column: str
    flight_column: str | None
    n_lines: int
    total_rows: int
    sampled: bool
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def is_geosoft_gdb(path: str | Path) -> bool:
    """True for a file that starts as a Geosoft database does."""
    try:
        with open(path, "rb") as fh:
            return fh.read(4) == MAGIC
    except OSError:
        return False


def lzrw1_decompress(src: bytes, n_out: int) -> bytes:
    """LZRW1 (Williams, 1991). Items come in groups of 16 announced by a control word,
    least significant bit first: 0 = one literal byte, 1 = a copy of 1-16 bytes from up
    to 4095 bytes back, packed in two bytes."""
    out = bytearray()
    i, n = 0, len(src)
    while len(out) < n_out:
        if i + 2 > n:
            raise ImportFormatError("A compressed block ends early (LZRW1).")
        control = src[i] | (src[i + 1] << 8)
        i += 2
        if control == 0 and i + 16 <= n:  # sixteen literals
            out += src[i:i + 16]
            i += 16
            continue
        for _ in range(16):
            if i >= n or len(out) >= n_out:
                break
            if control & 1:
                if i + 2 > n:
                    raise ImportFormatError("A compressed block ends early (LZRW1).")
                b = src[i]
                back = ((b & 0xF0) << 4) | src[i + 1]
                length = (b & 0x0F) + 1
                i += 2
                start = len(out) - back
                if back == 0 or start < 0:
                    raise ImportFormatError("A compressed block is damaged (LZRW1 copy before its start).")
                if back >= length:
                    out += out[start:start + length]
                else:  # the copy overlaps itself: the last `back` bytes repeat
                    piece = bytes(out[start:])
                    out += (piece * (length // back + 1))[:length]
            else:
                out.append(src[i])
                i += 1
            control >>= 1
    return bytes(out[:n_out])


def _text(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("latin-1").strip()


class GeosoftDatabase:
    """Read-only access to a Geosoft database by line and channel."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        if self.path.is_dir():
            raise ImportFormatError(f"{self.path.name} is a folder: an ESRI file geodatabase, not a Geosoft database.")
        self._fh = open(self.path, "rb")
        try:
            self._m = mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:
            self._fh.close()
            raise ImportFormatError(f"{self.path.name} is empty.") from None
        try:
            self._read_header()
            self.channels = self._read_channels()
            self.lines = self._read_lines()
            self._index_blobs()
        except (struct.error, ValueError, IndexError) as exc:
            self.close()
            raise ImportFormatError(f"{self.path.name} does not have the expected Geosoft database layout: {exc}") from exc
        except ImportFormatError:
            self.close()
            raise

    def __enter__(self) -> "GeosoftDatabase":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        self._dir = None
        self._m.close()
        self._fh.close()

    # ------------------------------------------------------------------ structure
    def _i4(self, offset: int) -> int:
        return struct.unpack_from("<i", self._m, offset)[0]

    def _read_header(self) -> None:
        if self._m[:4] != MAGIC:
            raise ImportFormatError(f"{self.path.name} is not a Geosoft database (its first bytes are not '!CBD').")
        self.warnings: list[str] = []
        self.chans_max, self.blobs_max = self._i4(24), self._i4(28)
        self.lines_max, self.users_max = self._i4(36), self._i4(40)
        self.n_slots, self.n_data_slots = self._i4(44), self._i4(48)
        self.page = self._i4(100)
        index_size, first_page, self.compression = self._i4(104), self._i4(108), self._i4(120)
        size = len(self._m)
        ok = (0 < self.chans_max < 1_000_000 and 0 < self.lines_max < 10_000_000 and self.users_max >= 0
              and self.page >= 64 and self.n_data_slots == self.lines_max * self.chans_max and first_page > 0)
        if not ok:
            raise ImportFormatError(f"{self.path.name}: the header of this Geosoft database does not fit the known "
                                    "layout. Export the database from Oasis montaj (or the free Geosoft Viewer) as "
                                    "XYZ or CSV and import that.")
        self.data_start = first_page * self.page
        # names of the four symbol tables follow one another and end 8 bytes before `index_size` + 8
        self._chan0 = index_size - (self.chans_max + self.users_max) * RECORD
        self._line0 = self._chan0 - self.lines_max * RECORD
        self._blobsym0 = DIRECTORY + 6 * self.n_slots
        if self._line0 < self._blobsym0 or self.data_start > size:
            raise ImportFormatError(f"{self.path.name}: the symbol tables of this Geosoft database are not where the "
                                    "known layout puts them, or the file is cut short.")

    def _read_channels(self) -> list[Channel]:
        out: list[Channel] = []
        seen: dict[str, int] = {}
        for k in range(self.chans_max):
            rec = self._m[self._chan0 + k * RECORD:self._chan0 + (k + 1) * RECORD]
            name = _text(rec[:64])
            if not name or not name.isprintable():
                continue
            code, fmt, width = (struct.unpack_from("<h", rec, o)[0] for o in (76, 84, 110))
            if width < 1 or not (code in TYPES or -4096 <= code < 0) or not 0 <= fmt <= 6:
                continue  # an unused slot with leftover bytes
            if name in seen:  # (rare) two channels with one name: number the later ones
                seen[name] += 1
                name = f"{name}_{seen[name]}"
            else:
                seen[name] = 1
            out.append(Channel(k, name, code, fmt, width))
        if not out:
            raise ImportFormatError(f"{self.path.name}: no channels were found in this Geosoft database.")
        return out

    def _read_lines(self) -> list[Line]:
        out = []
        for k in range(self.lines_max):
            rec = self._m[self._line0 + k * RECORD:self._line0 + (k + 1) * RECORD]
            category, kind, flight = (struct.unpack_from("<i", rec, o)[0] for o in (76, 96, 100))
            name = _text(rec[:64])
            if category in (LINE_NORMAL, LINE_GROUP) and name:
                out.append(Line(k, name, category, LINE_TYPES.get(kind, "line"), flight))
        return out

    def _index_blobs(self) -> None:
        """The file's own directory says which stored copy of each block is current."""
        raw = np.frombuffer(self._m, dtype=np.dtype([("word", "<u4"), ("pages", "<u2")]),
                            count=self.n_slots, offset=DIRECTORY)
        word = raw["word"].copy()
        self._pages = raw["pages"].copy()
        live = (word & 0x80000000) != 0
        self._dir = np.where(live, (word & 0x3FFFFFFF).astype(np.int64), -1)
        del raw
        self._walked = False
        if not live[: self.n_data_slots].any():
            self._walk_chain()

    def _walk_chain(self) -> None:
        """Without a directory, follow the blocks one after the other; the last copy wins."""
        self._walked = True
        self._dir[:] = -1
        pos, size, copies = self.data_start, len(self._m), 0
        while pos + 48 <= size:
            if self._m[pos:pos + 4] != BLOB_MAGIC:
                pos += self.page
                continue
            pages, _, index = struct.unpack_from("<iii", self._m, pos + 4)
            if pages <= 0:
                break
            if 0 <= index < self.n_slots:
                copies += self._dir[index] >= 0
                self._dir[index] = (pos - self.data_start) // self.page
                self._pages[index] = min(pages, 65535)
            pos += pages * self.page
        if copies:
            self.warnings.append(f"The database has no directory of current data and {copies} block(s) are stored more "
                                 "than once; the last copy was used. Check them against the original survey.")

    def blob(self, line: Line, channel: Channel) -> Blob | None:
        """Where the values of ``channel`` on ``line`` are, or None if it has none there."""
        index = line.slot * self.chans_max + channel.slot
        start = int(self._dir[index])
        if start < 0:
            return None
        off = self.data_start + start * self.page
        head = self._m[off:off + 72]
        if len(head) < 48 or head[:4] != BLOB_MAGIC or struct.unpack_from("<i", head, 12)[0] != index:
            raise ImportFormatError(f"Line {line.name}, channel {channel.name}: its block is not where the directory "
                                    "says. The file may be damaged or cut short.")
        pages, klass = struct.unpack_from("<i", head, 4)[0], struct.unpack_from("<i", head, 20)[0]
        n_bytes = pages * self.page
        if off + n_bytes > len(self._m):
            raise ImportFormatError(f"Line {line.name}, channel {channel.name}: the file is cut short.")
        packed = head[56:64] == CHUNK_MAGIC and klass != 200
        if klass == 202 and not packed:
            raise ImportFormatError(f"Line {line.name}, channel {channel.name}: compressed data in an unknown form.")
        fid0, step, rows, code = struct.unpack_from("<ddii", head, 32 if packed else 24)
        if code not in TYPES and code >= 0 or rows < 0:
            raise ImportFormatError(f"Line {line.name}, channel {channel.name}: written by an old version of Oasis "
                                    "montaj whose block layout is not known.")
        ok = np.isfinite(fid0) and np.isfinite(step) and abs(fid0) < 1e30 and 0 < step < 1e30
        return Blob(off, n_bytes, rows, code, fid0 if ok else None, step if ok else None, packed)

    def _payload(self, b: Blob) -> bytes:
        if not b.compressed:
            return self._m[b.offset + 48:b.offset + b.n_bytes]
        total, span = struct.unpack_from("<ii", self._m, b.offset + 24)
        subtype = self._i4(b.offset + 64)
        first, end = b.offset + 72, b.offset + b.n_bytes
        if subtype == 2:
            out = zlib.decompressobj().decompress(self._m[first:end])
        elif subtype == 1:
            pos, parts, done = first, [], 0
            while done < total:
                if pos + 12 > end:
                    raise ImportFormatError("A compressed block ends early.")
                n_out, n_chunk, marker = struct.unpack_from("<iii", self._m, pos)
                if marker not in (LZRW1_PACKED, LZRW1_STORED) or n_chunk < 12 or n_out <= 0 or pos + n_chunk > end:
                    raise ImportFormatError("A compressed block is damaged.")
                body = self._m[pos + 12:pos + n_chunk]
                parts.append(body[:n_out] if marker == LZRW1_STORED else lzrw1_decompress(body, n_out))
                done += n_out
                pos += n_chunk
            out = b"".join(parts)
        else:
            raise ImportFormatError(f"Unknown compression type {subtype}.")
        if len(out) != total:
            raise ImportFormatError(f"A compressed block unpacks to {len(out)} bytes; its header says {total}.")
        return out

    def read(self, line: Line, channel: Channel, blob: Blob | None = None) -> np.ndarray | None:
        """Values of a channel on a line: float64 with NaN for dummies, ``(rows, width)``
        for an array channel, or strings. None if the channel has no data there."""
        b = blob or self.blob(line, channel)
        if b is None:
            return None
        # older databases store array channels as rows * width values
        raw = self._payload(b)
        if channel.is_text:
            w = -channel.type_code
            n = min(b.rows, len(raw) // w)
            cells = np.frombuffer(raw, dtype=f"S{w}", count=n)
            return np.array([_text(c) for c in cells.tolist()], dtype=object)
        dtype, dummy = TYPES[channel.type_code]
        kind = np.dtype(dtype)
        if b.rows * kind.itemsize > len(raw):
            raise ImportFormatError(f"Line {line.name}, channel {channel.name}: its header announces {b.rows} values "
                                    "but the block holds fewer.")
        a = np.frombuffer(raw, dtype=kind, count=b.rows)
        bad = a <= -0.999e32 if kind.kind == "f" else a == dummy
        v = a.astype(float)
        v[bad] = np.nan
        if channel.width > 1:
            v = v[: v.size // channel.width * channel.width].reshape(-1, channel.width)
        return v

    # ------------------------------------------------------------------ coordinate systems
    def coordinate_systems(self) -> list[CoordinateSystem]:
        """The coordinate system stored for each x/y channel pair (``?|IPJ_X:Y`` objects)."""
        from magsurvey.io.crs import epsg_for_name

        out: list[CoordinateSystem] = []
        names = {c.name.lower(): c.name for c in self.channels}
        for k in range(min(self.blobs_max, self.n_slots - self.n_data_slots)):
            rec = self._blobsym0 + k * RECORD
            if rec + RECORD > self._line0:
                break
            sym = _text(self._m[rec:rec + 64])
            if "|IPJ_" not in sym:
                continue
            start = int(self._dir[self.n_data_slots + k])
            if start < 0:
                continue
            off = self.data_start + start * self.page
            rec_bytes = self._m[off:off + 8192]
            if rec_bytes[:4] != BLOB_MAGIC or rec_bytes[44:47] != b"IPJ" or len(rec_bytes) < 660:
                continue
            name, datum = _text(rec_bytes[104:168]), _text(rec_bytes[180:244])
            if not name:
                continue
            pair = sym.split("|IPJ_", 1)[1].split(":")
            x, y = (names.get(p.strip().lower(), p.strip()) for p in (pair + ["", ""])[:2])
            match = epsg_for_name(name)
            out.append(CoordinateSystem(x, y, name, datum, match[0] if match else None, match[1] if match else None))
        return out

    # ------------------------------------------------------------------ tables
    def survey_lines(self) -> tuple[list[Line], list[str]]:
        """Flight/ground lines in file order. Group lines (tables of points that Oasis
        keeps beside the survey) are left out unless there is nothing else."""
        normal = [ln for ln in self.lines if ln.category == LINE_NORMAL]
        group = [ln for ln in self.lines if ln.category == LINE_GROUP]
        if normal and group:
            return normal, [f"{len(group)} group line(s), which Oasis montaj uses for tables of points rather than "
                            f"survey lines, were not imported: {', '.join(g.name for g in group[:5])}"
                            f"{', …' if len(group) > 5 else ''}."]
        return (normal or group), []

    def table(self, columns: list[str] | None = None, *, max_rows: int | None = None, max_array: int = 16,
              anchor: list[str] | None = None, progress: Callable[[float, str], None] | None = None) -> GdbTable:
        """All lines one after the other, one column per channel.

        ``columns``: names as given by :func:`column_names` (None = all). ``anchor``:
        channels (usually x and y) whose fiducials define the records of each line;
        by default the sampling that most channels share. ``max_rows`` stops after
        the line in which it is reached.
        """
        every = self._columns(max_array)
        layout = [(n, c, j) for n, c, j in every if columns is None or n in set(columns)]
        notes: list[str] = []
        left_out = [c.name for c in self.channels if c.width > max_array]
        if left_out and columns is None:
            notes.append(f"Array channels with more than {max_array} values per record were not imported: "
                         + ", ".join(left_out) + ".")
        lines, line_notes = self.survey_lines()
        notes += line_notes
        channels = list({c.slot: c for _, c, _ in layout}.values())
        anchors = {a for a in (anchor or [])}
        warnings = list(self.warnings)

        plans, total = [], 0
        moved: dict[str, int] = {}
        sparse: dict[str, tuple[float, float]] = {}
        unreadable: dict[str, str] = {}
        empty = 0
        for ln in lines:
            blobs: dict[int, Blob] = {}
            for c in channels:
                try:
                    b = self.blob(ln, c)
                except ImportFormatError as exc:
                    unreadable.setdefault(c.name, str(exc))
                    continue
                if b is not None and b.rows:
                    blobs[c.slot] = b
            if not blobs:
                empty += 1
                continue
            n, fid0, step = self._sampling(blobs, channels, anchors)
            plans.append((ln, blobs, n, fid0, step, total))
            total += n
        if not plans:
            why = " " + next(iter(unreadable.values())) if unreadable else ""
            raise ImportFormatError(f"{self.path.name}: the chosen channels hold no data on any line.{why}")
        use = plans
        if max_rows is not None:
            use, count = [], 0
            for pl in plans:
                use.append(pl)
                count += pl[2]
                if count >= max_rows:
                    break
        n_rows = use[-1][5] + use[-1][2]

        cols: dict[str, np.ndarray] = {
            n: (np.full(n_rows, None, dtype=object) if c.is_text else np.full(n_rows, np.nan)) for n, c, _ in layout}
        by_slot: dict[int, list[tuple[str, int]]] = {}
        for n, c, j in layout:
            by_slot.setdefault(c.slot, []).append((n, j))
        fid = np.full(n_rows, np.nan)
        for k, (ln, blobs, n, fid0, step, at) in enumerate(use):
            if progress and k % 10 == 0:
                progress(k / len(use), f"Reading line {ln.name}")
            if fid0 is not None:
                fid[at:at + n] = fid0 + step * np.arange(n)
            for c in channels:
                b = blobs.get(c.slot)
                if b is None:
                    continue
                try:
                    v = self.read(ln, c, b)
                except (ImportFormatError, zlib.error) as exc:
                    unreadable.setdefault(c.name, f"line {ln.name}: {exc}")
                    continue
                rows, src, shifted, coarse = _match_rows(len(v), b, n, fid0, step)
                if shifted:
                    moved[c.name] = moved.get(c.name, 0) + 1
                if coarse:
                    sparse.setdefault(c.name, (b.fid_step, step))
                for name, j in by_slot[c.slot]:
                    cols[name][at + rows] = v[src] if v.ndim == 1 else v[src, j]
        if unreadable:
            warnings.append("Channel(s) with data that could not be read, left empty there: "
                            + "; ".join(f"{c} ({why})" for c, why in list(unreadable.items())[:5]) + ".")
        if moved:
            warnings.append("Channel(s) whose fiducials start at a different value from the positions' on some lines were "
                            "placed by fiducial, as Oasis montaj does: "
                            + ", ".join(f"{c} ({k} line(s))" for c, k in list(moved.items())[:8]) + ".")
        if sparse:
            c, (a, b) = next(iter(sparse.items()))
            warnings.append(f"Channel(s) sampled at another rate than the positions are filled only on the records they "
                            f"share; the others are empty (nothing was interpolated): {', '.join(list(sparse)[:8])} "
                            f"({c}: every {a:g} fiducial units, positions every {b:g}).")
        if empty:
            notes.append(f"{empty} line(s) without data in the chosen channels were skipped.")

        taken = {n.lower() for n, _, _ in every}  # also those not read: the names must not depend on the choice

        def free(name: str) -> str:
            return name if name.lower() not in taken else f"gdb_{name}"

        counts = [pl[2] for pl in use]
        line_col, type_col, fid_col = free("line"), free("line_type"), free("fiducial")
        head: dict[str, Any] = {
            line_col: np.repeat(np.array([pl[0].name for pl in use], dtype=object), counts),
            type_col: np.repeat(np.array([pl[0].line_type for pl in use], dtype=object), counts)}
        flight_col = None
        if any(pl[0].flight for pl in use):
            flight_col = free("flight")
            head[flight_col] = np.repeat(np.array([pl[0].flight for pl in use], dtype=np.int64), counts)
        if np.isfinite(fid).any():
            head[fid_col] = fid
        missing = {n: int(np.isnan(a).sum()) for n, a in cols.items() if a.dtype != object}
        if fid_col in head:
            missing[fid_col] = int(np.isnan(fid).sum())
        info = {}
        for n, c, _ in layout:
            d: dict[str, Any] = {"channel": c.name, "unit": None}
            if c.format_code in (FORMAT_TIME, FORMAT_DATE):
                d["stored_as"] = "decimal hours" if c.format_code == FORMAT_TIME else "decimal years"
            info[n] = d
        times = [f"'{n}' ({d['stored_as']})" for n, d in info.items() if "stored_as" in d]
        if times:
            notes.append("Time and date channels as Geosoft stores them: " + ", ".join(times) + ".")
        df = pd.DataFrame({**head, **cols}, copy=False)
        df["_source_line"] = np.arange(1, n_rows + 1, dtype=np.int64)
        return GdbTable(df, info, missing, line_col, type_col, flight_col, len(use), total, n_rows < total,
                        notes, warnings)

    @staticmethod
    def _sampling(blobs: dict[int, Blob], channels: list[Channel], anchors: set[str]):
        """(rows, first fiducial, step) that define the records of a line."""
        votes: dict[tuple, list[int]] = {}
        for rank, c in enumerate(channels):
            b = blobs.get(c.slot)
            if b is None:
                continue
            key = (b.rows // c.width, b.fid_start, b.fid_step)
            votes.setdefault(key, [0, 0, -rank])
            votes[key][0] += c.name in anchors
            votes[key][1] += 1
        (n, fid0, step), _ = max(votes.items(), key=lambda kv: (kv[1][0], kv[0][0] if not kv[1][0] else 0, kv[1][1]))
        return n, fid0, step

    def _columns(self, max_array: int) -> list[tuple[str, Channel, int]]:
        out = []
        for c in self.channels:
            if c.width == 1:
                out.append((c.name, c, 0))
            elif c.width <= max_array and not c.is_text:
                out.extend((f"{c.name}_{j + 1}", c, j) for j in range(c.width))
        return out

    def column_names(self, max_array: int = 16) -> list[str]:
        """The columns :meth:`table` can give: one per channel, one per element of a small array."""
        return [n for n, _, _ in self._columns(max_array)]


def _match_rows(n_src: int, b: Blob, n: int, fid0: float | None, step: float | None):
    """Which records (of ``n``, at ``fid0 + k*step``) the rows of a block belong to.

    Returns (records, rows, shifted, coarse). Blocks without fiducials, and blocks with
    the same fiducials as the line, are matched row by row.
    """
    m = min(n_src, n)
    same = np.arange(m)
    if fid0 is None or b.fid_start is None or not step or not b.fid_step:
        return same, same, False, False
    tol = 1e-3 * min(step, b.fid_step)
    if abs(b.fid_start - fid0) <= tol and abs(b.fid_step - step) <= 1e-9 * step:
        return same, same, False, False
    pos = (b.fid_start + b.fid_step * np.arange(n_src) - fid0) / step
    rec = np.rint(pos).astype(np.int64)
    ok = (np.abs(pos - rec) <= 1e-3) & (rec >= 0) & (rec < n)
    coarse = abs(b.fid_step - step) > 1e-9 * step
    return rec[ok], np.flatnonzero(ok), not coarse, coarse
