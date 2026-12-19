"""Reading Geosoft (Oasis montaj) binary grids, ``.grd``, version 2.

Geosoft publishes this layout ("Grid File Format (.grd)" in the Oasis montaj help): a
512-byte header, then the values row by row (or column by column), as integers or
floats, optionally compressed. The compressed form is described by the open-source
projects Loop3D/geosoft_grid and Harmonica. Results are checked against Harmonica's
reader and against published GeoTIFF copies of the same grids (docs/VALIDATION.md).

Surfer grids use the same extension; they start with ``DSAA``, ``DSBB`` or ``DSRB``.
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from magsurvey.core.errors import ImportFormatError

HEADER = 512
#: (bytes per value, sign flag) -> (numpy type, dummy value)
ELEMENTS = {(1, 0): ("<u1", 255), (1, 1): ("<i1", -127), (2, 0): ("<u2", 65535), (2, 1): ("<i2", -32767),
            (4, 0): ("<u4", 4294967295), (4, 1): ("<i4", -2147483647), (4, 2): ("<f4", -1e32), (8, 2): ("<f8", -1e32)}


@dataclass
class GeosoftGrid:
    values: np.ndarray  # row 0 = south
    x0: float
    y0: float
    dx: float
    dy: float
    crs_name: str | None = None
    notes: list[str] = field(default_factory=list)


def _header(raw: bytes) -> dict | None:
    if len(raw) < HEADER:
        return None
    es, sf, ne, nv, kx = struct.unpack_from("<5i", raw, 0)
    de, dv, x0, y0, rot, base, mult = struct.unpack_from("<7d", raw, 20)
    compressed = es > 1024
    size = es - 1024 if compressed else es
    if size not in (1, 2, 4, 8) or sf not in (0, 1, 2, 3) or ne < 1 or nv < 1 or abs(kx) != 1:
        return None
    if not (np.isfinite([de, dv, x0, y0, rot, base, mult]).all() and de > 0 and dv > 0):
        return None
    return dict(size=size, sign=sf, ne=ne, nv=nv, kx=kx, de=de, dv=dv, x0=x0, y0=y0, rot=rot, base=base, mult=mult,
                compressed=compressed)


def is_geosoft_grd(path: str | Path) -> bool:
    """True if the first 512 bytes are a valid Geosoft grid header."""
    try:
        with open(path, "rb") as fh:
            return _header(fh.read(HEADER)) is not None
    except OSError:
        return False


def _unpack(raw: bytes, name: str) -> bytes:
    """Compressed grids: a table of blocks (number, vectors per block, offsets, sizes),
    each block a 16-byte tag followed by a zlib stream."""
    sig, _kind, n_blocks, _per_block = struct.unpack_from("<4i", raw, HEADER)
    if n_blocks < 1 or HEADER + 16 + 12 * n_blocks > len(raw):
        raise ImportFormatError(f"{name}: the block table of this compressed Geosoft grid is damaged.")
    offsets = struct.unpack_from(f"<{n_blocks}q", raw, HEADER + 16)
    sizes = struct.unpack_from(f"<{n_blocks}i", raw, HEADER + 16 + 8 * n_blocks)
    parts = []
    for off, size in zip(offsets, sizes):
        if off < HEADER or off + size > len(raw):
            raise ImportFormatError(f"{name}: the file is cut short (a compressed block ends after it).")
        try:
            parts.append(zlib.decompress(raw[off + 16:off + size]))
        except zlib.error as exc:
            raise ImportFormatError(f"{name}: a compressed block cannot be unpacked ({exc}). Re-export the grid "
                                    "uncompressed, or as GeoTIFF or GXF.") from exc
    return b"".join(parts)


def sidecars(path: str | Path) -> list[Path]:
    """The files Oasis montaj keeps beside ``name.grd`` (``name.grd.xml``, ``name.grd.gi``); in a project
    they are stored as ``name.xml`` and ``name.gi``."""
    p = Path(path)
    out = []
    for suffix in (".xml", ".gi"):
        f = next((c for c in (p.with_name(p.name + suffix), p.with_suffix(suffix)) if c.is_file()), None)
        if f is not None:
            out.append(f)
    return out


def coordinate_system_name(path: str | Path) -> str | None:
    """The coordinate system named in the ``.xml`` or ``.gi`` file beside a grid."""
    files = {f.suffix.lower(): f for f in sidecars(path)}
    xml = files.get(".xml")
    if xml is not None:
        text = xml.read_bytes()[:2_000_000].decode("utf-8", "replace")
        m = re.search(r'<(?:\w+:)?projection\b[^>]*?\bname="([^"]+)"', text) or \
            re.search(r'<(?:\w+:)?projection\b[^>]*?\bwellknown_epsg="(\d+)"', text)
        if m:
            return m.group(1)
    gi = files.get(".gi")
    if gi is not None:
        raw = gi.read_bytes()[:2_000_000]
        for m in re.finditer(rb"[\x20-\x7e]{3,63} / [\x20-\x7e]{3,63}", raw):  # "datum / projection", as stored
            return m.group(0).decode("ascii").strip()
    return None


def read_geosoft_grd(path: str | Path) -> GeosoftGrid:
    path = Path(path)
    raw = path.read_bytes()
    h = _header(raw[:HEADER])
    if h is None:
        raise ImportFormatError(f"{path.name} is not a Geosoft version-2 grid.")
    if h["sign"] == 3:
        raise ImportFormatError(f"{path.name} is a Geosoft colour grid (an image), not a grid of values.")
    if h["rot"] != 0:
        raise ImportFormatError(f"{path.name} is rotated by {h['rot']:g}° from the coordinate axes. This toolkit works on "
                                "unrotated grids: re-grid the data, or export an unrotated grid from Oasis montaj.")
    key = (h["size"], 2 if h["size"] == 8 else h["sign"])
    if key not in ELEMENTS:
        raise ImportFormatError(f"{path.name}: unknown Geosoft value type (size {h['size']}, flag {h['sign']}).")
    dtype, dummy = ELEMENTS[key]
    body = _unpack(raw, path.name) if h["compressed"] else raw[HEADER:]
    n = h["ne"] * h["nv"]
    if len(body) < n * h["size"]:
        raise ImportFormatError(f"{path.name} is cut short: {n} values are announced, {len(body) // h['size']} are there.")
    a = np.frombuffer(body, dtype=dtype, count=n)
    bad = a <= -0.999e32 if np.dtype(dtype).kind == "f" else a == dummy
    v = a.astype(float)
    notes = [f"Geosoft grid: {h['size']}-byte {'real' if np.dtype(dtype).kind == 'f' else 'integer'} values"
             + (", compressed" if h["compressed"] else "") + "."]
    if h["mult"] not in (0.0, 1.0) or h["base"] != 0.0:
        v = v / (h["mult"] or 1.0) + h["base"]
        notes.append(f"Stored values rescaled as the header says: value / {h['mult'] or 1.0:g} + {h['base']:g}.")
    v[bad] = np.nan
    v = v.reshape(h["nv"], h["ne"])  # nv vectors of ne values
    if h["kx"] == 1:  # each vector is a west-east row, the first in the south
        dx, dy = h["de"], h["dv"]
    else:  # each vector is a south-north column, the first in the west
        v, dx, dy = v.T, h["dv"], h["de"]
    return GeosoftGrid(v, h["x0"], h["y0"], dx, dy, coordinate_system_name(path), notes)
