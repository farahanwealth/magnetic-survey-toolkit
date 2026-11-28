"""Coordinate reference system helpers (thin wrappers around pyproj/PROJ).

The toolkit never invents coordinate transformations and never assumes a CRS.
A dataset without a declared CRS is treated as *local Cartesian with unknown
units*; operations that need geographic positions (IGRF) or metric distances
refuse or warn accordingly.
"""

from __future__ import annotations

import numpy as np
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError

from magsurvey.core.errors import MetadataError

WGS84 = "EPSG:4326"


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
