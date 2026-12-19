"""Grid import/export.

* Native: ``.npz`` (exact float64 values) + JSON metadata — used inside projects.
* GeoTIFF, ESRI ASCII (``.asc``) and Surfer ASCII (``.grd``, DSAA) through GDAL
  via the optional ``rasterio`` dependency, read and written. Surfer 6 and 7
  binary grids (``.grd``) are read; the tests build them from the format
  description, not with GDAL. Geosoft binary ``.grd`` is read by
  :mod:`magsurvey.io.geosoft_grd`. GXF can be *read* through GDAL's GXF
  driver but is marked experimental because it has not been tested here against
  files from commercial software.

Registration: toolkit grids are node registered (values at nodes, row 0 south).
Raster formats are pixel-is-area with the first row at the *north*. On export the
rows are flipped and the raster origin is placed half a cell outside the first
node, so each pixel centre coincides with a grid node. Import does the inverse.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from magsurvey.core.dataset import DatasetMeta, FieldKind, GridDataset, Provenance
from magsurvey.core.errors import ImportFormatError, MetadataError

RASTER_DRIVERS = {".tif": "GTiff", ".tiff": "GTiff", ".asc": "AAIGrid", ".grd": "GSAG"}
TESTED_RASTER_READ = (".tif", ".tiff", ".asc", ".grd")
EXPERIMENTAL_READ = (".gxf",)
#: GDAL's GXF driver returns blank nodes (``!`` in compressed GXF) as this value
#: without reporting a no-data value (seen with the USGS OFR 2006-1170 grids).
GDAL_GXF_DUMMY = -1.0e12
#: No magnetic quantity reaches this magnitude; such values are undeclared no-data markers.
IMPLAUSIBLE_MAGNITUDE = 1.0e10


def save_grid_npz(grid: GridDataset, path: str | Path) -> None:
    path = Path(path)
    np.savez_compressed(path, values=np.asarray(grid.values),
                        geometry=np.array([grid.x0, grid.y0, grid.dx, grid.dy]))
    path.with_suffix(".json").write_text(json.dumps(grid.meta.to_dict(), indent=2))


def load_grid_npz(path: str | Path) -> GridDataset:
    path = Path(path)
    with np.load(path) as z:
        values = z["values"]
        x0, y0, dx, dy = z["geometry"]
    meta = DatasetMeta.from_dict(json.loads(path.with_suffix(".json").read_text()))
    return GridDataset(values=values, x0=x0, y0=y0, dx=dx, dy=dy, meta=meta)


def _require_rasterio():
    try:
        import rasterio  # noqa: F401
        return rasterio
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise ImportError("Raster import/export needs the optional dependency 'rasterio' "
                          "(pip install magsurvey[geo]).") from exc


def write_raster(grid: GridDataset, path: str | Path) -> Path:
    """Write a grid to GeoTIFF / ESRI ASCII / Surfer ASCII (by extension)."""
    rasterio = _require_rasterio()
    from rasterio.transform import from_origin

    path = Path(path)
    driver = RASTER_DRIVERS.get(path.suffix.lower())
    if driver is None:
        raise ValueError(f"Unsupported raster extension {path.suffix}; use one of {list(RASTER_DRIVERS)}")
    if driver == "AAIGrid" and not np.isclose(grid.dx, grid.dy):
        raise ValueError("ESRI ASCII grids require square cells (dx == dy)")
    data = np.flipud(np.asarray(grid.values, dtype=np.float64))
    ymax = grid.y0 + grid.dy * (grid.ny - 1)
    transform = from_origin(grid.x0 - grid.dx / 2, ymax + grid.dy / 2, grid.dx, grid.dy)
    nodata = -1.0e30 if driver != "GTiff" else np.nan
    if driver != "GTiff":
        data = np.where(np.isfinite(data), data, nodata)
    profile = dict(driver=driver, height=grid.ny, width=grid.nx, count=1, dtype="float64",
                   transform=transform, nodata=nodata)
    if grid.meta.crs:
        profile["crs"] = grid.meta.crs
    if driver == "GTiff":
        profile.update(compress="deflate")
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data, 1)
        if driver == "GTiff":
            dst.update_tags(
                MAGSURVEY_NAME=grid.meta.name,
                MAGSURVEY_FIELD_KIND=grid.meta.field_kind.value,
                MAGSURVEY_UNIT=grid.meta.field_unit,
                MAGSURVEY_QUANTITY=grid.meta.quantity,
                MAGSURVEY_SYNTHETIC=str(grid.meta.is_synthetic),
                MAGSURVEY_METADATA=json.dumps(grid.meta.to_dict()),
            )
            dst.update_tags(1, UNITS=grid.meta.field_unit)
    return path


def read_raster(path: str | Path, *, field_kind: str = "unknown", unit: str = "nT",
                name: str | None = None) -> tuple[GridDataset, list[str]]:
    """Read a single-band raster grid. Returns (grid, notes)."""
    from magsurvey.io import geosoft_grd

    path = Path(path)
    if path.suffix.lower() == ".grd" and path.is_file() and geosoft_grd.is_geosoft_grd(path):
        return _read_geosoft(path, field_kind, unit, name)
    rasterio = _require_rasterio()
    notes: list[str] = []
    if path.suffix.lower() in EXPERIMENTAL_READ:
        notes.append(f"{path.suffix} import is EXPERIMENTAL (via GDAL; not validated against "
                     "files from commercial software). Check values and georeferencing.")
    try:
        src = rasterio.open(path)
    except Exception as exc:
        hint = ""
        if path.suffix.lower() == ".grd":
            hint = (" It is neither a Surfer grid (ASCII, Surfer 6 or 7) nor a Geosoft version-2 grid. Export it from "
                    "the program that wrote it as GeoTIFF, ESRI ASCII or GXF and import that.")
        raise ImportFormatError(f"Could not open raster {path}: {exc}.{hint}") from exc
    with src:
        if src.count != 1:
            notes.append(f"Raster has {src.count} bands; only band 1 was read.")
        data = src.read(1).astype(float)
        notes.extend(_mask_nodata(data, src.driver, src.nodata))
        t = src.transform
        if not (np.isclose(t.b, 0) and np.isclose(t.d, 0)):
            raise ImportFormatError("Rotated rasters are not supported")
        dx, dy = t.a, -t.e
        if dy < 0:  # south-up raster
            dy = -dy
            data_n = data
            y_first = t.f + t.e / 2
            y0 = y_first
        else:
            data_n = np.flipud(data)
            y0 = t.f - dy * (src.height - 1) - dy / 2
        x0 = t.c + dx / 2
        crs = src.crs.to_string() if src.crs else None
        tags = src.tags()
    meta_json = tags.get("MAGSURVEY_METADATA")
    if meta_json:
        md = json.loads(meta_json)
        md["id"] = DatasetMeta(name="tmp").id  # fresh id for the imported copy
        meta = DatasetMeta.from_dict(md)
        notes.append("Toolkit metadata restored from GeoTIFF tags.")
    else:
        if crs is None:
            notes.append("Raster has no CRS; coordinates treated as local.")
        meta = DatasetMeta(name=name or path.stem, field_kind=FieldKind(field_kind), field_unit=unit,
                           quantity=FieldKind(field_kind).description, crs=crs,
                           xy_unit="unknown" if crs is None else _xy_unit(crs))
        if field_kind == "unknown":
            notes.append("Declare what the grid values are (field kind) before processing.")
    from dataclasses import replace
    meta = replace(meta, provenance=Provenance(operation="io.import_grid",
                                               parameters={"path": str(path), "field_kind": field_kind,
                                                           "unit": unit}))
    if not np.isfinite(data_n).any():
        raise MetadataError("Raster contains no valid values")
    return GridDataset(values=data_n, x0=x0, y0=y0, dx=dx, dy=dy, meta=meta), notes


def _read_geosoft(path: Path, field_kind: str, unit: str, name: str | None) -> tuple[GridDataset, list[str]]:
    from magsurvey.io import geosoft_grd
    from magsurvey.io.crs import epsg_for_name

    g = geosoft_grd.read_geosoft_grd(path)
    notes = list(g.notes)
    crs = None
    if g.crs_name:
        match = (f"EPSG:{g.crs_name}", g.crs_name) if g.crs_name.isdigit() else epsg_for_name(g.crs_name)
        if match:
            crs = match[0]
            notes.append(f"Coordinate system from the file beside the grid: '{g.crs_name}' = {crs}.")
        else:
            notes.append(f"The file beside the grid names the coordinate system '{g.crs_name}', which has no exact EPSG "
                         "match. Declare it with 'Declare / correct metadata'.")
    if crs is None and not g.crs_name:
        notes.append("No coordinate system was found (Oasis montaj keeps it in a .grd.gi or .grd.xml file beside the "
                     "grid); coordinates treated as local until you declare it.")
    if not np.isfinite(g.values).any():
        raise MetadataError("The grid contains no valid values")
    if field_kind == "unknown":
        notes.append("Declare what the grid values are (field kind) before processing.")
    meta = DatasetMeta(name=name or path.stem, field_kind=FieldKind(field_kind), field_unit=unit,
                       quantity=FieldKind(field_kind).description, crs=crs,
                       xy_unit="unknown" if crs is None else _xy_unit(crs),
                       provenance=Provenance(operation="io.import_grid", parameters={
                           "path": str(path), "field_kind": field_kind, "unit": unit}))
    return GridDataset(values=g.values, x0=g.x0, y0=g.y0, dx=g.dx, dy=g.dy, meta=meta), notes


def _mask_nodata(data: np.ndarray, driver: str, nodata: float | None) -> list[str]:
    """Set declared blank nodes to NaN in place; report values that look like undeclared ones."""
    notes: list[str] = []
    if nodata is not None and np.isfinite(nodata):
        data[data == nodata] = np.nan
    elif driver == "GXF":
        blank = np.isclose(data, GDAL_GXF_DUMMY, rtol=1e-6, atol=0.0)
        if blank.any():
            data[blank] = np.nan
            notes.append(f"{int(blank.sum())} blank node(s) of the GXF grid (returned by GDAL as {GDAL_GXF_DUMMY:g}, "
                         "its GXF dummy value) set to no-data.")
    huge = np.isfinite(data) & (np.abs(data) >= IMPLAUSIBLE_MAGNITUDE)
    if huge.any():
        vals = ", ".join(f"{v:g}" for v in np.unique(data[huge])[:3])
        notes.append(f"WARNING: {int(huge.sum())} node(s) have values of magnitude 1e10 or more ({vals}). No magnetic "
                     "quantity is that large: they are probably no-data markers that the file does not declare. They "
                     "were NOT changed; re-export the grid with its no-data value declared.")
    return notes


def _xy_unit(crs: str) -> str:
    from magsurvey.io.crs import xy_unit
    return xy_unit(crs)
