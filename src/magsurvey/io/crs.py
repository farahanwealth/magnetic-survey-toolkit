"""Coordinate reference system helpers (thin wrappers around pyproj/PROJ).

The toolkit never invents coordinate transformations and never assumes a CRS.
A dataset without a declared CRS is treated as *local Cartesian with unknown
units*; operations that need geographic positions (IGRF) or metric distances
refuse or warn accordingly.
"""

from __future__ import annotations

import functools
import re
import warnings
from typing import Any

import numpy as np
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError

from magsurvey.core.errors import MetadataError

WGS84 = "EPSG:4326"

#: x/y and longitude/latitude from the same file agree if the median distance
#: between them is below this (metres). Realisations of one datum (WGS 84, GDA94,
#: NAD83, ETRS89) differ by a metre or two.
XY_LONLAT_AGREE_M = 5.0
#: Above this median distance (metres) the x/y are not in the declared CRS: a
#: wrong zone, hemisphere or false origin moves points by hundreds of kilometres.
#: In between, the two pairs of columns are probably in different datums.
XY_LONLAT_WRONG_M = 1000.0
#: An offset larger than this (and than 3 times the rounding of the lon/lat), the
#: same for every record, is reported even within XY_LONLAT_AGREE_M: it is a datum
#: difference (GDA94 and GDA2020 are about 1.5-1.8 m apart), and the EPSG datums
#: that explain it are looked for.
XY_LONLAT_OFFSET_M = 0.5
#: A datum explains the offset if, taking the lon/lat in it and transforming them,
#: the median distance falls within this (or twice the rounding, if larger).
XY_LONLAT_DATUM_MATCH_M = 0.1


def parse_crs(crs: str | int | CRS | None) -> CRS | None:
    if crs is None or (isinstance(crs, str) and not crs.strip()):
        return None
    try:
        return CRS.from_user_input(crs)
    except CRSError as exc:
        raise MetadataError(
            f"Could not interpret coordinate reference system {crs!r}. Use an authority code such "
            "as 'EPSG:32631' (WGS 84 / UTM zone 31N) or 'EPSG:4326' (WGS 84 geographic)."
        ) from exc


def crs_to_string(crs: CRS | None) -> str | None:
    """Prefer a compact authority string; fall back to WKT."""
    if crs is None:
        return None
    auth = crs.to_authority()
    if auth:
        return f"{auth[0]}:{auth[1]}"
    return crs.to_wkt()


def crs_name(crs: str | None) -> str:
    c = parse_crs(crs)
    return "undeclared (local coordinates)" if c is None else f"{c.name} ({crs_to_string(c)})"


def xy_unit(crs: str | CRS | None) -> str:
    """Unit name of the horizontal axes ('metre', 'degree', 'US survey foot', ...)."""
    c = parse_crs(crs) if not isinstance(crs, CRS) else crs
    if c is None:
        return "unknown"
    if c.is_geographic:
        return "degree"
    try:
        return c.axis_info[0].unit_name or "unknown"
    except (IndexError, AttributeError):
        return "unknown"


def metres_per_unit(crs: str | None) -> float | None:
    """Conversion factor of projected axis units to metres (None if not linear/unknown)."""
    c = parse_crs(crs)
    if c is None or c.is_geographic:
        return None
    try:
        return float(c.axis_info[0].unit_conversion_factor)
    except (IndexError, AttributeError):
        return None


def is_geographic(crs: str | None) -> bool:
    c = parse_crs(crs)
    return bool(c is not None and c.is_geographic)


def transform(x, y, src: str, dst: str) -> tuple[np.ndarray, np.ndarray]:
    t = Transformer.from_crs(parse_crs(src), parse_crs(dst), always_xy=True)
    xo, yo = t.transform(np.asarray(x, float), np.asarray(y, float))
    return np.asarray(xo, float), np.asarray(yo, float)


def to_lonlat(x, y, crs: str | None) -> tuple[np.ndarray, np.ndarray]:
    if crs is None:
        raise MetadataError(
            "Geographic coordinates are required but the dataset has no declared CRS. "
            "Declare the CRS of the x/y columns (e.g. its UTM zone EPSG code) or map "
            "longitude/latitude columns."
        )
    if is_geographic(crs):
        return transform(x, y, crs, WGS84) if crs_to_string(parse_crs(crs)) != WGS84 else (
            np.asarray(x, float), np.asarray(y, float))
    return transform(x, y, crs, WGS84)


def suggest_utm(lon: float, lat: float) -> str:
    """EPSG code of the WGS 84 / UTM zone containing (lon, lat). Standard zones
    only (the Norway/Svalbard exceptions are not applied)."""
    zone = int(np.floor((lon + 180.0) / 6.0)) % 60 + 1
    return f"EPSG:{32600 + zone if lat >= 0 else 32700 + zone}"


def looks_geographic(x: np.ndarray, y: np.ndarray) -> bool:
    """True if x/y values fall entirely within longitude/latitude ranges and span
    less than a few degrees — a hint, never used to set a CRS automatically."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    fx, fy = x[np.isfinite(x)], y[np.isfinite(y)]
    if fx.size == 0 or fy.size == 0:
        return False
    return bool(
        np.all(np.abs(fx) <= 360) and np.all(np.abs(fy) <= 90)
        and np.ptp(fx) < 20 and np.ptp(fy) < 20
    )


@functools.lru_cache(maxsize=1)
def _epsg_names() -> dict[str, str]:
    from pyproj.database import query_crs_info

    return {info.name.lower(): info.code for info in query_crs_info(auth_name="EPSG")}


def epsg_for_name(name: str) -> tuple[str, str] | None:
    """EPSG code whose registered name equals ``name`` exactly (case-insensitive).

    "Map Grid of Australia" is shortened to "MGA", the form EPSG uses. No other
    guessing is done: a name with no exact match returns None.
    """
    key = re.sub(r"\s+", " ", name.strip())
    key = re.sub(r"map grid of australia", "MGA", key, flags=re.IGNORECASE)
    if not key:
        return None
    code = _epsg_names().get(key.lower())
    return (f"EPSG:{code}", key) if code else None


def _distance_m(x, y, lon, lat, crs: CRS) -> np.ndarray:
    """Distances (metres) between x/y and lon/lat projected with ``crs``. The
    lon/lat are taken in the CRS's own geographic datum: a pure projection, no
    datum transformation."""
    xp, yp = Transformer.from_crs(crs.geodetic_crs, crs, always_xy=True).transform(lon, lat)
    d = np.hypot(np.asarray(xp, float) - x, np.asarray(yp, float) - y)
    try:
        d = d * float(crs.axis_info[0].unit_conversion_factor)
    except (IndexError, AttributeError, TypeError):
        pass
    return d


def _offsets(x, y, lon, lat, crs: CRS, source: str | CRS | None = None):
    """(east, north) offsets in metres from x/y to the lon/lat transformed into
    ``crs``, the transformation used, and its stated accuracy in metres (None if
    unknown). Without ``source`` the lon/lat are taken in the CRS's own
    geographic datum (a pure projection)."""
    with warnings.catch_warnings():  # "best transformation not available" (a grid not installed): the
        warnings.simplefilter("ignore", UserWarning)  # operation actually used is reported instead
        t = Transformer.from_crs(source if source is not None else crs.geodetic_crs, crs, always_xy=True)
        xp, yp = t.transform(lon, lat)
    try:
        f = float(crs.axis_info[0].unit_conversion_factor)
    except (IndexError, AttributeError, TypeError):
        f = 1.0
    how, acc = t.description or "", getattr(t, "accuracy", -1.0)
    if how.startswith("unavailable until"):  # PROJ chose among several operations, point by point
        try:
            op = t.get_last_used_operation()
            how, acc = op.description or how, op.accuracy
        except Exception:  # noqa: BLE001
            pass
    how = how.replace(" (with axis order normalized for visualization)", "")
    return (np.asarray(xp, float) - x) * f, (np.asarray(yp, float) - y) * f, how, (acc if acc and acc > 0 else None)


def _datum_candidates(crs: CRS, lon: float, lat: float) -> list[str]:
    """Current regional EPSG geographic 2D CRSs whose area of use contains (lon,
    lat), plus WGS 84, other than the declared CRS's own. Worldwide reference
    frames (ITRF, IGS ...) are left out: PROJ has only a zero-shift "ballpark"
    transformation from them to a regional datum, which cannot explain an offset."""
    from pyproj.aoi import AreaOfInterest
    from pyproj.database import query_crs_info
    from pyproj.enums import PJType

    infos = query_crs_info(auth_name="EPSG", pj_types=PJType.GEOGRAPHIC_2D_CRS,
                           area_of_interest=AreaOfInterest(lon, lat, lon, lat))

    def regional(i) -> bool:
        a = i.area_of_use
        return a is None or (a.east - a.west) < 359.0 or (a.north - a.south) < 179.0

    own = crs_to_string(crs.geodetic_crs)
    codes = [f"EPSG:{i.code}" for i in sorted(infos, key=lambda i: int(i.code)) if not i.deprecated and regional(i)]
    return [c for c in dict.fromkeys([*codes, WGS84]) if c != own]


def _match(x, y, lon, lat, target: CRS, source, base: float, cap: float) -> dict[str, Any] | None:
    """The lon/lat taken in ``source`` and transformed into ``target``: a match if
    the median distance to the x/y is within ``base`` or the transformation's
    stated accuracy (whichever is larger), and below ``cap``."""
    try:
        ex, ny, how, acc = _offsets(x, y, lon, lat, target, source)
    except Exception:  # noqa: BLE001 - a pair PROJ cannot transform is simply not a candidate
        return None
    if how.lower().startswith("ballpark"):
        return None
    dd = np.hypot(ex, ny)
    dd = dd[np.isfinite(dd)]
    if dd.size and float(np.median(dd)) <= min(max(base, acc or 0.0), cap):
        return {"median_m": float(np.median(dd)), "transformation": how, "accuracy_m": acc}
    return None


def _datum_search(x, y, lon, lat, crs: CRS, med: float, round_m: float,
                  sample: int = 500) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What explains a steady x/y-lon/lat offset?

    Returns (lon/lat datums, x/y CRSs). First, datums in which the lon/lat could
    be: transformed from one of them into ``crs`` they match the x/y. If none
    does, CRSs of the same zone on other datums in which the x/y could be, with
    the lon/lat in the declared CRS's datum. A match brings the median distance
    within XY_LONLAT_DATUM_MATCH_M, twice the rounding or the transformation's
    stated accuracy (the largest), and below a quarter of ``med``. The data show
    only the shift between the two pairs, so either kind of match means "these
    two datums", not which pair is right.
    """
    k = max(1, x.size // sample)
    x, y, lon, lat = x[::k], y[::k], lon[::k], lat[::k]
    base, cap = max(XY_LONLAT_DATUM_MATCH_M, 2.0 * round_m), 0.25 * med
    lon_c, lat_c = float(np.median(lon)), float(np.median(lat))
    lonlat = []
    for cand in _datum_candidates(crs, lon_c, lat_c):
        m = _match(x, y, lon, lat, crs, cand, base, cap)
        if m:
            lonlat.append({"crs": cand, "name": CRS.from_user_input(cand).name, **m})
    lonlat.sort(key=lambda f: f["median_m"])
    xy = []
    if not lonlat:
        for cand in _zone_candidates(crs, lon_c, lat_c):
            target = CRS.from_user_input(cand)
            m = _match(x, y, lon, lat, target, crs.geodetic_crs, base, cap)
            if m:
                xy.append({"crs": cand, "name": target.name, **m})
        xy.sort(key=lambda f: f["median_m"])
    return lonlat, xy


def _accuracy(match: dict[str, Any]) -> str:
    """", whose stated accuracy is 4 m" when the accuracy, not a close fit, allowed the match."""
    acc = match.get("accuracy_m")
    if acc and match["median_m"] > XY_LONLAT_DATUM_MATCH_M:
        return f" (the transformation's stated accuracy is {_format_m(acc)})"
    return ""


def _format_m(d: float) -> str:
    if d >= 1000:
        return f"{d / 1000:,.1f} km"
    return f"{d:.0f} m" if d >= 10 else (f"{d:.2f} m" if d >= 0.01 else "less than 0.01 m")


def _zone_candidates(crs: CRS, lon: float, lat: float) -> list[str]:
    """EPSG CRSs worth testing when x/y do not match.

    First the declared CRS's name with the UTM zone (and N/S) of the data, if that
    is an exact EPSG name: the same datum. Then every current EPSG projected CRS
    named "... zone <z>" (or "<z>N"/"<z>S") whose area of use contains the data:
    UTM, MGA, AMG and similar zone systems on other datums.
    """
    from pyproj.aoi import AreaOfInterest
    from pyproj.database import query_crs_info
    from pyproj.enums import PJType

    zone = int(np.floor((lon + 180.0) / 6.0)) % 60 + 1
    hemi = "N" if lat >= 0 else "S"
    out: list[str] = []
    m = re.search(r"\bzone (\d+)([NS]?)\b", crs.name)
    if m:
        hit = epsg_for_name(crs.name[:m.start(1)] + f"{zone}{hemi if m.group(2) else ''}" + crs.name[m.end(0):])
        if hit:
            out.append(hit[0])
    pattern = re.compile(rf"\bzone {zone}{hemi}?$")
    infos = query_crs_info(auth_name="EPSG", pj_types=PJType.PROJECTED_CRS,
                           area_of_interest=AreaOfInterest(lon, lat, lon, lat))
    out += [f"EPSG:{i.code}" for i in sorted(infos, key=lambda i: int(i.code)) if pattern.search(i.name)]
    own = crs_to_string(crs)
    return [c for c in dict.fromkeys(out) if c != own]


def xy_lonlat_check(x, y, lon, lat, crs: CRS | None, sample: int = 5000) -> dict[str, Any] | None:
    """Do the projected x/y and the longitude/latitude of the same records agree?

    The longitude/latitude are projected with the declared CRS, taken in its own
    datum, and compared with the x/y (up to ``sample`` records, evenly spread;
    records at (0, 0) are left out). The verdict is "agree" (median within
    XY_LONLAT_AGREE_M plus the rounding of the longitude/latitude), "wrong" (median
    above XY_LONLAT_WRONG_M: the x/y are not in this CRS) or "datum" (in between:
    the two pairs of columns are probably in different datums). For "wrong", other
    zones are tried and one that agrees is named as a candidate. Nothing is
    changed. Returns None without a projected CRS or with fewer than 3 usable
    records.
    """
    if crs is None or crs.is_geographic or not crs.is_projected:
        return None
    x, y, lon, lat = (np.asarray(a, float) for a in (x, y, lon, lat))
    ok = (np.isfinite(x) & np.isfinite(y) & np.isfinite(lon) & np.isfinite(lat)
          & (np.abs(lat) <= 90) & (np.abs(lon) <= 360) & ~((lon == 0) & (lat == 0)))
    idx = np.flatnonzero(ok)
    if idx.size < 3:
        return None
    idx = idx[:: max(1, idx.size // sample)]
    x, y, lon, lat = x[idx], y[idx], lon[idx], lat[idx]
    from magsurvey.qc.checks import rounding_step

    steps = [s for s in (rounding_step(lon), rounding_step(lat)) if s is not None]
    step = max(steps) if steps else None
    round_m = step * 111_320.0 if step else 0.0
    tol = XY_LONLAT_AGREE_M + round_m
    ex, ny, _, _ = _offsets(x, y, lon, lat, crs)
    fin = np.isfinite(ex) & np.isfinite(ny)
    d = np.hypot(ex, ny)[fin]
    if d.size == 0:
        return None
    med, mx = float(np.median(d)), float(np.max(d))
    shift_e, shift_n = float(np.median(ex[fin])), float(np.median(ny[fin]))
    shift = float(np.hypot(shift_e, shift_n))
    code, datum = crs_to_string(crs), crs.geodetic_crs.name
    out: dict[str, Any] = {"crs": code, "crs_name": crs.name, "lonlat_datum": datum, "n": int(d.size),
                           "median_m": med, "max_m": mx, "tolerance_m": tol, "lonlat_step_deg": step,
                           "offset_east_m": shift_e, "offset_north_m": shift_n, "candidates": [],
                           "datum_candidates": []}
    where = f"{code} ({crs.name})"
    # A steady offset that the rounding of the lon/lat cannot explain: the two pairs are on different datums.
    steady = (med <= XY_LONLAT_WRONG_M and med > max(XY_LONLAT_OFFSET_M, 3.0 * round_m) and shift >= 0.8 * med)
    datums, xy_crs = (_datum_search(x[fin], y[fin], lon[fin], lat[fin], crs, med, round_m) if steady
                      else ([], []))
    out["datum_candidates"] = datums
    out["xy_crs_candidates"] = xy_crs
    explained = ""
    if datums:
        b = datums[0]
        explained = (f" The longitude/latitude match the x/y (median {_format_m(b['median_m'])}) if they are "
                     f"{b['name']} ({b['crs']}), transformed with '{b['transformation']}'{_accuracy(b)}.")
        others = [f"{f['name']} ({f['crs']})" for f in datums[1:4]]
        if others:
            more = len(datums) - 1 - len(others)
            explained += (" So do " + (others[0] if len(others) == 1 else ", ".join(others[:-1]) + " and "
                                       + others[-1]) + (f", and {more} more" if more else "")
                          + ": these coordinates cannot tell them apart.")
    elif xy_crs:
        b = xy_crs[0]
        explained = (f" The two pairs match (median {_format_m(b['median_m'])}) if the x/y are in {b['crs']} "
                     f"({b['name']}) and the longitude/latitude in {datum}, as declared{_accuracy(b)}. Check the CRS "
                     "of the x/y.")
    if med <= tol:
        out["verdict"] = "agree"
        out["message"] = (f"x/y agree with the longitude/latitude columns in {where}: median distance "
                          f"{_format_m(med)}, largest {_format_m(mx)}, over {d.size:,} records.")
        if step and step * 111_320.0 >= 1.0:
            out["message"] += (f" The longitude/latitude are rounded to {step:g}° (about "
                               f"{_format_m(step * 111_320.0)}); the comparison allows for that.")
        if steady:
            out["message"] += (f" But the offset is the same for every record ({_format_m(abs(shift_e))} "
                               f"{'east' if shift_e >= 0 else 'west'}, {_format_m(abs(shift_n))} "
                               f"{'north' if shift_n >= 0 else 'south'}), far more than the rounding of the "
                               "longitude/latitude explains: the two pairs are on different datums."
                               + explained)
    elif med <= XY_LONLAT_WRONG_M:
        out["verdict"] = "datum"
        out["message"] = (f"x/y and the longitude/latitude columns are a median {_format_m(med)} apart in "
                          f"{where}: too far for one datum, too close for a wrong zone. The two pairs are probably "
                          "in different datums; check which datum each uses." + explained)
    else:
        out["verdict"] = "wrong"
        found = []
        for rank, cand in enumerate(_zone_candidates(crs, float(np.median(lon)), float(np.median(lat)))):
            c = parse_crs(cand)
            dc = _distance_m(x, y, lon, lat, c)
            dc = dc[np.isfinite(dc)]
            if dc.size and float(np.median(dc)) <= tol:
                found.append({"crs": cand, "name": c.name, "median_m": float(np.median(dc)), "rank": rank})
        # The declared datum in the data's zone first (rank 0), then the closest.
        found.sort(key=lambda f: (f["rank"] != 0, round(f["median_m"], 2), f["rank"]))
        out["candidates"] = [{k: v for k, v in f.items() if k != "rank"} for f in found]
        msg = (f"x/y do not match the longitude/latitude columns in {where}: they are a median "
               f"{_format_m(med)} apart.")
        if found:
            first, more = found[0], found[1:4]
            msg += f" They match in {first['crs']} ({first['name']}), median {_format_m(first['median_m'])}"
            if more:
                codes = [f["crs"] for f in more]
                listed = codes[0] if len(codes) == 1 else ", ".join(codes[:-1]) + " or " + codes[-1]
                msg += f"; these coordinates cannot tell it apart from {listed}, on other datums"
            msg += ". Check the survey documentation."
        else:
            msg += " Find the CRS of the x/y in the survey documentation."
        out["message"] = msg
    return out


def validate_lonlat(lon: np.ndarray, lat: np.ndarray) -> list[str]:
    issues = []
    lon = np.asarray(lon, float)
    lat = np.asarray(lat, float)
    if np.any(np.abs(lat[np.isfinite(lat)]) > 90):
        issues.append("Latitude values outside [-90, 90].")
    if np.any(np.abs(lon[np.isfinite(lon)]) > 360):
        issues.append("Longitude values outside [-360, 360].")
    zero = (lon == 0) & (lat == 0)
    if zero.any():
        issues.append(f"{int(zero.sum())} record(s) at exactly (0, 0): typical of missing GPS fixes.")
    return issues
