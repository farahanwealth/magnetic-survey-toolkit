"""Storage and export of 3-D models: the project's own file, CSV, UBC-GIF mesh and
model, and VTK.

The UBC-GIF format is the exchange format of 3-D potential-field inversion: a mesh file
(numbers of cells; the top south-west corner as easting, northing, elevation; the cell
widths east, north and down) and a model file with one value per line, depth changing
fastest (from the top down), then easting (from the west), then northing (from the south).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from magsurvey.core.dataset import DatasetMeta, VolumeDataset

VOLUME_EXPORTS = {".msh": "UBC-GIF mesh and model", ".csv": "cell centres and values", ".vtr": "VTK rectilinear grid"}


def save_volume_npz(vol: VolumeDataset, path: str | Path) -> None:
    path = Path(path)
    np.savez_compressed(path, values=np.asarray(vol.values), depth_edges=np.asarray(vol.depth_edges),
                        geometry=np.array([vol.x0, vol.y0, vol.dx, vol.dy]))
    path.with_suffix(".json").write_text(json.dumps(vol.meta.to_dict(), indent=2))


def load_volume_npz(path: str | Path) -> VolumeDataset:
    path = Path(path)
    with np.load(path) as z:
        values, edges = z["values"], z["depth_edges"]
        x0, y0, dx, dy = z["geometry"]
    meta = DatasetMeta.from_dict(json.loads(path.with_suffix(".json").read_text()))
    return VolumeDataset(values, x0, y0, dx, dy, edges, meta)


def volume_table(vol: VolumeDataset) -> pd.DataFrame:
    """One row per cell: centre, top and bottom depth, value."""
    k, i, j = np.indices(vol.values.shape)
    e = vol.depth_edges
    return pd.DataFrame({"x": vol.x[j.ravel()], "y": vol.y[i.ravel()], "depth": vol.layer_depths[k.ravel()],
                         "depth_top": e[k.ravel()], "depth_bottom": e[k.ravel() + 1], "value": vol.values.ravel()})


def write_ubc(vol: VolumeDataset, mesh_path: str | Path) -> tuple[Path, Path]:
    """Write ``name.msh`` and ``name.sus``. Depths become elevations relative to the datum."""
    mesh_path = Path(mesh_path).with_suffix(".msh")
    model_path = mesh_path.with_suffix(".sus")
    west, _, south, _ = vol.extent

    def widths(w):
        return " ".join(f"{v:.10g}" for v in w)

    mesh_path.write_text("\n".join([
        f"{vol.nx} {vol.ny} {vol.nz}", f"{west:.10g} {south:.10g} {-vol.depth_edges[0] + 0.0:.10g}",
        widths(np.full(vol.nx, vol.dx)), widths(np.full(vol.ny, vol.dy)), widths(np.diff(vol.depth_edges))]) + "\n")
    v = np.where(np.isfinite(vol.values), vol.values, 0.0)
    np.savetxt(model_path, v.transpose(1, 2, 0).ravel(), fmt="%.8g")  # northing slowest, depth fastest
    return mesh_path, model_path


def write_vtr(vol: VolumeDataset, path: str | Path) -> Path:
    """VTK rectilinear grid (ParaView and others); needs the ``viz3d`` extra (PyVista)."""
    try:
        import pyvista as pv
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise ImportError("Writing VTK files needs PyVista (pip install magsurvey[viz3d]).") from exc
    path = Path(path)
    west, _, south, _ = vol.extent
    g = pv.RectilinearGrid(west + vol.dx * np.arange(vol.nx + 1), south + vol.dy * np.arange(vol.ny + 1),
                           -vol.depth_edges[::-1])
    g.cell_data["susceptibility" if "uscept" in vol.meta.quantity else "value"] = vol.values[::-1].ravel()
    g.save(str(path))
    return path


def write_volume(vol: VolumeDataset, path: str | Path) -> list[Path]:
    """Export by extension (see ``VOLUME_EXPORTS``), with a JSON file of the metadata."""
    from magsurvey.io.export import write_sidecar

    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".msh":
        out = list(write_ubc(vol, path))
    elif ext == ".csv":
        volume_table(vol).to_csv(path, index=False)
        out = [path]
    elif ext == ".vtr":
        out = [write_vtr(vol, path)]
    else:
        raise ValueError(f"Unsupported extension {path.suffix} for a 3-D model; use one of {list(VOLUME_EXPORTS)}")
    return out + [write_sidecar(vol, path)]
