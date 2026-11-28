"""Export of survey datasets: CSV (+ JSON metadata sidecar), Geosoft-style XYZ,
and GeoPackage points (optional ``pyogrio``)."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np
import pandas as pd

from magsurvey.core.dataset import SurveyDataset
from magsurvey.core.errors import MetadataError


def write_sidecar(ds, path: Path) -> Path:
    side = Path(str(path) + ".json")
    meta = ds.meta.to_dict()
    if hasattr(ds, "roles"):
        meta["column_roles"] = ds.roles.mapped()
    side.write_text(json.dumps(meta, indent=2, default=str))
    return side


def write_csv(ds: SurveyDataset, path: str | Path, *, sidecar: bool = True) -> Path:
    """CSV with ISO-8601 times; a ``.json`` sidecar preserves metadata/provenance."""
    path = Path(path)
    ds.data.to_csv(path, index=False, date_format="%Y-%m-%dT%H:%M:%S.%f%z", na_rep="")
    if sidecar:
        write_sidecar(ds, path)
    return path


def write_xyz(ds: SurveyDataset, path: str | Path, *, columns: list[str] | None = None,
              dummy: str = "*") -> Path:
    """Geosoft-style ASCII XYZ: ``/`` comment header, ``Line``/``Tie`` tags, ``*`` dummies."""
    path = Path(path)
    cols = columns or [c for c in ds.data.columns if pd.api.types.is_numeric_dtype(ds.data[c])
                       and c != "_source_line"]
    lines = [f"/ {ds.meta.name}", f"/ field kind: {ds.meta.field_kind.value}; unit: {ds.meta.field_unit}; "
             f"CRS: {ds.meta.crs or 'undeclared'}"]
    if ds.meta.is_synthetic:
        lines.append("/ SYNTHETIC DATA - not observed")
    lines.append("/ " + "  ".join(cols))

    def fmt_block(block: pd.DataFrame) -> list[str]:
        arr = block[cols].to_numpy(dtype=float)
        out = []
        for row in arr:
            out.append("  ".join(dummy if not np.isfinite(v) else f"{v:.6f}".rstrip("0").rstrip(".")
                                 for v in row))
        return out

    if ds.has("line"):
        lc = ds.column_name("line")
        types = ds.data[ds.column_name("line_type")] if ds.has("line_type") else None
        for lid, block in ds.data.groupby(lc, sort=False):
            kind = "Tie" if types is not None and str(types.loc[block.index[0]]).lower() == "tie" else "Line"
            lines.append(f"{kind} {lid}")
            lines.extend(fmt_block(block))
    else:
        lines.extend(fmt_block(ds.data))
    path.write_text("\n".join(lines) + "\n")
    return path


def _wkb_points(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.array([struct.pack("<BIdd", 1, 1, float(a), float(b)) for a, b in zip(x, y)], dtype=object)


def write_geopackage(ds: SurveyDataset, path: str | Path, layer: str | None = None) -> Path:
    """Point layer in a GeoPackage (requires ``pyogrio``). Needs a declared CRS."""
    try:
        from pyogrio.raw import write
    except ImportError as exc:  # pragma: no cover
        raise ImportError("GeoPackage export needs the optional dependency 'pyogrio'.") from exc
    if not ds.meta.crs:
        raise MetadataError("GeoPackage export requires a declared CRS.")
    path = Path(path)
    x, y = ds.xy()
    ok = np.isfinite(x) & np.isfinite(y)
    df = ds.data.loc[ok]
    fields, arrays = [], []
    for c in df.columns:
        s = df[c]
        name = f"{c}_src" if c.lower() in ("fid", "geom") else c  # reserved in GeoPackage
        if pd.api.types.is_numeric_dtype(s):
            arrays.append(s.to_numpy())
        elif isinstance(s.dtype, pd.DatetimeTZDtype) or pd.api.types.is_datetime64_any_dtype(s):
            arrays.append(s.astype("string").fillna("").to_numpy(dtype=object))
        else:
            arrays.append(s.astype("string").fillna("").to_numpy(dtype=object))
        fields.append(name)
    write(str(path), _wkb_points(x[ok], y[ok]), arrays, fields, layer=layer or ds.name,
          driver="GPKG", geometry_type="Point", crs=ds.meta.crs)
    return path
