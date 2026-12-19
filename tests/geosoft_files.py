"""Writes small Geosoft databases and grids for the tests, byte by byte from the format
descriptions. Independent of the readers: only NumPy, struct and zlib."""

import struct
import zlib

import numpy as np

PAGE = 1024
BLOB = b"\xcc\xcc\x00\xff"
CHUNK = b"\x0f\x0e\xff\xfe\x12\x34\x56\x78"
CODES = {"f8": 5, "f4": 4, "i4": 3, "i2": 2, "u1": 6}
DUMMY = {"f8": -1e32, "f4": -1e32, "i4": -2147483647, "i2": -32767, "u1": 255}


def lzrw1_compress(data: bytes) -> bytes:
    """A plain LZRW1 encoder (Williams, 1991), searching a 4095-byte window."""
    out, i, last = bytearray(), 0, {}
    while i < len(data):
        control, items = 0, bytearray()
        for bit in range(16):
            if i >= len(data):
                break
            key = data[i:i + 3]
            j = last.get(key, -1) if len(key) == 3 else -1
            if len(key) == 3:
                last[key] = i
            if j >= 0 and i - j <= 4095:
                n = 3
                while n < 16 and i + n < len(data) and data[j + n] == data[i + n]:
                    n += 1
                back = i - j
                items += bytes([((back >> 4) & 0xF0) | (n - 1), back & 0xFF])
                control |= 1 << bit
                i += n
            else:
                items.append(data[i])
                i += 1
        out += struct.pack("<H", control) + items
    return bytes(out)


def _encode(values, kind) -> tuple[bytes, int, int]:
    """(bytes, type code, value count); text kinds are 'S<width>'."""
    if kind.startswith("S"):
        w = int(kind[1:])
        return b"".join(str(v).encode()[:w].ljust(w, b"\0") for v in values), -w, len(values)
    a = np.asarray(values, float)
    a = np.where(np.isfinite(a), a, DUMMY[kind]).astype("<" + kind)
    return a.tobytes(), CODES[kind], a.size


def _blob(index: int, data: bytes, code: int, rows: int, fid, mode: str) -> bytes:
    fid0, step = fid
    if mode == "none":
        head = BLOB + struct.pack("<5i", 0, 0, index, -(2**31), 200) + struct.pack("<ddii", fid0, step, rows, code)
        body = head + data
    else:
        if mode == "size":
            chunk, sub = zlib.compress(data), 2
        else:
            chunk, sub = b"", 1
            for k in range(0, len(data), 16368):
                part = data[k:k + 16368]
                packed = lzrw1_compress(part)
                stored = len(packed) >= len(part)
                chunk += struct.pack("<iii", len(part), 12 + len(part if stored else packed),
                                     -253635901 if stored else -186263865) + (part if stored else packed)
        head = BLOB + struct.pack("<5i", 0, 0, index, -(2**31), 202) + struct.pack(
            "<iiddii", len(data), 16 + len(chunk), fid0, step, rows, code)
        body = head + CHUNK + struct.pack("<ii", sub, sub - 1) + chunk
    pages = -(-len(body) // PAGE)
    body = body[:4] + struct.pack("<ii", pages, pages) + body[12:]
    return body.ljust(pages * PAGE, b"\0")


def _ipj(index: int, name: str, datum: str) -> bytes:
    b = bytearray(1024)
    b[0:4] = BLOB
    struct.pack_into("<5i", b, 4, 1, 1, index, 0, 100)
    b[44:48] = b"IPJ\0"
    b[104:104 + len(name)] = name.encode()
    b[180:180 + len(datum)] = datum.encode()
    return bytes(b)


def write_gdb(path, channels, lines, *, mode="none", stale=None, crs=None, directory=True, spare=2):
    """channels: [(name, kind, width, format code)]; lines: [(name, type, flight, {channel: values or
    (values, fid0, step)})], type None = group line; stale: {(line, channel): values} written first, as a superseded copy;
    crs: (x channel, y channel, name, datum)."""
    nc, nl, nb, nu, cache = len(channels) + spare, len(lines) + spare, 4, 1, 8
    data_slots = nl * nc
    slots = data_slots + nb + nu + cache
    blobsym = 280 + 6 * slots
    line0 = blobsym + nb * 128
    chan0 = line0 + nl * 128
    index_size = chan0 + (nc + nu) * 128
    first_page = -(-index_size // PAGE)
    names = [c[0] for c in channels]
    out, where = bytearray(), {}

    def put(index, raw, live=True):
        if live:
            where[index] = (len(out) // PAGE, len(raw) // PAGE)
        out.extend(raw)

    def one(li, cn, item, live):
        ci = names.index(cn)
        kind = channels[ci][1]
        vals, fid = (item[0], (item[1], item[2])) if isinstance(item, tuple) else (item, (0.0, 1.0))
        data, code, rows = _encode(np.asarray(vals).ravel() if not kind.startswith("S") else vals, kind)
        put(li * nc + ci, _blob(li * nc + ci, data, code, rows, fid, mode if len(data) > PAGE - 48 else "none"), live)

    for (li, cn), vals in (stale or {}).items():
        one(li, cn, vals, False)
    for li, (_, _, _, cols) in enumerate(lines):
        for cn, item in cols.items():
            one(li, cn, item, True)
    if crs:
        put(data_slots, _ipj(data_slots, crs[2], crs[3]))

    h = bytearray(first_page * PAGE)
    h[0:16] = b"!CBD" + bytes.fromhex("000000000000021008010000")
    for off, v in {24: nc, 28: nb, 32: cache, 36: nl, 40: nu, 44: slots, 48: data_slots, 52: data_slots + nb,
                   56: data_slots + nb + nu, 60: data_slots + nb + nu, 64: nb + nl + nc + nu, 72: nb, 76: nb + nl,
                   80: nb + nl + nc, 84: nb, 88: nl, 92: nc, 96: nu, 100: PAGE, 104: index_size, 108: first_page,
                   112: len(out) // PAGE, 120: {"none": 0, "speed": 1, "size": 2}[mode]}.items():
        struct.pack_into("<i", h, off, v)
    if directory:
        for index, (page, n) in where.items():
            struct.pack_into("<IH", h, 280 + 6 * index, 0x80000000 | page, n)
        for k in range(data_slots + nb + nu, slots):
            struct.pack_into("<IH", h, 280 + 6 * k, 0x40000000, 0)
    if crs:
        sym = f"?|IPJ_{crs[0]}:{crs[1]}".encode()
        h[blobsym:blobsym + len(sym)] = sym
    for k in range(nl):
        o = line0 + 128 * k
        if k < len(lines):
            name, kind, flight, _ = lines[k]
            h[o:o + len(name)] = name.encode()
            struct.pack_into("<i", h, o + 76, 200 if kind is None else 100)
            struct.pack_into("<ii", h, o + 96, {"line": 0, "tie": 2}.get(kind, 0), flight)
        else:
            struct.pack_into("<i", h, o + 76, 65536)
    for k, (name, kind, width, fmt) in enumerate(channels):
        o = chan0 + 128 * k
        h[o:o + len(name)] = name.encode()
        code = -int(kind[1:]) if kind.startswith("S") else CODES[kind]
        struct.pack_into("<h", h, o + 76, code)
        struct.pack_into("<h", h, o + 84, fmt)
        struct.pack_into("<h", h, o + 110, width)
    path.write_bytes(bytes(h) + bytes(out))


def write_grd(path, z, x0, y0, dx, dy, *, kind="f4", by_column=False, base=0.0, mult=1.0, compressed=False, rot=0.0):
    """A Geosoft version-2 grid; ``z`` has row 0 in the south, NaN = blank."""
    size = int(kind[1])
    sign = 2 if kind[0] == "f" else (0 if kind[0] == "u" else 1)
    v = z.T if by_column else z
    stored = (v - base) * mult
    if kind[0] != "f":
        stored = np.rint(stored)
    data = np.where(np.isfinite(stored), stored, DUMMY[kind]).astype("<" + kind)
    nv, ne = data.shape
    h = bytearray(512)
    struct.pack_into("<5i", h, 0, size + (1024 if compressed else 0), sign, ne, nv, -1 if by_column else 1)
    de, dv = (dy, dx) if by_column else (dx, dy)
    struct.pack_into("<7d", h, 20, de, dv, x0, y0, rot, base, mult)
    if not compressed:
        path.write_bytes(bytes(h) + data.tobytes())
        return
    per = 3  # vectors per block
    blocks = [CHUNK + struct.pack("<ii", 2, 1) + zlib.compress(data[k:k + per].tobytes()) for k in range(0, nv, per)]
    at, offs = 512 + 16 + 12 * len(blocks), []
    for b in blocks:
        offs.append(at)
        at += len(b)
    table = struct.pack("<4i", 0, 2, len(blocks), per) + struct.pack(f"<{len(blocks)}q", *offs) + struct.pack(
        f"<{len(blocks)}i", *[len(b) for b in blocks])
    path.write_bytes(bytes(h) + table + b"".join(blocks))
