"""Data model: survey (point/line) datasets, grids, metadata and provenance.

Design principles
-----------------
1. **Datasets are immutable.** Operations return *new* datasets. Grid arrays are
   made read-only; tables should be treated as read-only (pandas Copy-on-Write
   prevents changes to derived frames from propagating to parents).
2. **Every dataset says what its numbers mean** through :class:`FieldKind`, a
   unit string, a free-text ``quantity`` and the tuple of corrections applied.
   This is what lets the software refuse scientifically invalid requests, such as
   removing the main field twice.
3. **Every derived dataset carries a** :class:`Provenance` record linking it to its
   parents and to the exact operation/parameters/software version that made it.

Geometry conventions (see ``docs/theory/conventions.md``)
---------------------------------------------------------
* x = easting, y = northing, z = **up** (elevation/height).
* Grids are *node registered*: ``values[i, j]`` is the value at
  ``(x0 + j*dx, y0 + i*dy)``. Row 0 is the **southern** edge (y increases with row).
* No-data is ``NaN``.
"""

from __future__ import annotations

import enum
import hashlib
import json
import uuid
from dataclasses import dataclass, field, fields, replace
from datetime import datetime, timezone
from typing import Any, ClassVar, Iterable

import numpy as np
import pandas as pd

from magsurvey._version import __version__
from magsurvey.core.errors import MetadataError, ParameterError


def new_id() -> str:
    """Return a new random dataset/step identifier (32 hex characters)."""
    return uuid.uuid4().hex


def utc_now_iso() -> str:
    """Current UTC time as an ISO-8601 string with explicit offset."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class FieldKind(str, enum.Enum):
    """What the primary values of a dataset physically represent."""

    #: Absolute scalar total-field intensity |B| as measured; includes the core
    #: (main) field, crustal anomalies and external (diurnal) variations.
    TOTAL_FIELD = "total_field"
    #: Total-field anomaly: a main-field model (e.g. IGRF) or datum has been removed.
    ANOMALY = "anomaly"
    #: Long-wavelength (regional) component from a separation method.
    REGIONAL = "regional"
    #: Short-wavelength (residual) component from a separation method.
    RESIDUAL = "residual"
    #: Any mathematical transform of a field (derivative, tilt, analytic signal,
    #: continuation...). Its unit may differ from nT.
    DERIVED = "derived"
    #: A property of the ground found by modelling or inversion (e.g. susceptibility).
    #: One possible explanation of the data, not a measurement.
    MODEL = "model"
    #: The user has not declared what the values are. Many operations refuse this.
    UNKNOWN = "unknown"

    @property
    def description(self) -> str:
        return _FIELD_KIND_DESCRIPTIONS[self]


_FIELD_KIND_DESCRIPTIONS = {
    FieldKind.TOTAL_FIELD: "Absolute total magnetic field (includes the main/core field)",
    FieldKind.ANOMALY: "Total-field anomaly (main field or datum removed)",
    FieldKind.REGIONAL: "Regional (long-wavelength) component",
    FieldKind.RESIDUAL: "Residual (short-wavelength) component",
    FieldKind.DERIVED: "Derived quantity (mathematical transform of a field)",
    FieldKind.MODEL: "Model of the ground (one possible explanation of the data, not a measurement)",
    FieldKind.UNKNOWN: "Unknown: the nature of these values has not been declared",
}


class Corrections:
    """Names of corrections recorded in :attr:`DatasetMeta.corrections`."""

    DIURNAL = "diurnal"
    #: Time variation removed from repeated base-station readings (loops) instead of a recording base.
    LOOP_DRIFT = "loop_drift"
    #: Positions moved to where each reading was measured (lag / parallax).
    LAG = "lag"
    MAIN_FIELD = "main_field"
    TIE_LINE_LEVELLING = "tie_line_levelling"
    MICROLEVELLING = "microlevelling"
    QC_EDIT = "qc_edit"
    UNIT_CONVERSION = "unit_conversion"
    #: Either of these removes the time variation of the external field.
    TIME_VARIATION = (DIURNAL, LOOP_DRIFT)


#: Semantic column roles understood by the engine.
ROLE_NAMES: tuple[str, ...] = (
    "x",
    "y",
    "lon",
    "lat",
    "field",
    "time",
    "elevation",
    "line",
    "line_type",
    "station",
)

ROLE_DESCRIPTIONS = {
    "x": "Projected easting (CRS units)",
    "y": "Projected northing (CRS units)",
    "lon": "Geographic longitude (degrees)",
    "lat": "Geographic latitude (degrees)",
    "field": "Primary magnetic value",
    "time": "Observation time (stored as UTC if a time zone was declared)",
    "elevation": "Sensor height/elevation (metres, z up)",
    "line": "Survey line identifier",
    "line_type": "Line type (e.g. 'line' or 'tie')",
    "station": "Station / fiducial identifier",
}


@dataclass(frozen=True)
class ColumnRoles:
    """Mapping from semantic roles to column names in a table."""

    x: str | None = None
    y: str | None = None
    lon: str | None = None
    lat: str | None = None
    field: str | None = None
    time: str | None = None
    elevation: str | None = None
    line: str | None = None
    line_type: str | None = None
    station: str | None = None

    def get(self, role: str) -> str | None:
        if role not in ROLE_NAMES:
            raise ParameterError(f"Unknown column role {role!r}; valid roles: {ROLE_NAMES}")
        return getattr(self, role)

    def as_dict(self) -> dict[str, str | None]:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    def mapped(self) -> dict[str, str]:
        """Only the roles that are assigned to a column."""
        return {k: v for k, v in self.as_dict().items() if v is not None}

    @classmethod
    def from_dict(cls, d: dict[str, str | None] | None) -> "ColumnRoles":
        d = dict(d or {})
        unknown = set(d) - set(ROLE_NAMES)
        if unknown:
            raise ParameterError(f"Unknown column role(s): {sorted(unknown)}")
        return cls(**d)

    def with_(self, **changes: str | None) -> "ColumnRoles":
        return replace(self, **changes)


@dataclass(frozen=True)
class Provenance:
    """How a dataset was produced."""

    operation: str
    parameters: dict[str, Any] = field(default_factory=dict)
    parents: tuple[str, ...] = ()
    operation_version: str = "1"
    timestamp_utc: str = field(default_factory=utc_now_iso)
    software_version: str = __version__
    warnings: tuple[str, ...] = ()
    step_id: str = field(default_factory=new_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "operation_version": self.operation_version,
            "parameters": _jsonable(self.parameters),
            "parents": list(self.parents),
            "timestamp_utc": self.timestamp_utc,
            "software_version": self.software_version,
            "warnings": list(self.warnings),
            "step_id": self.step_id,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Provenance":
        return cls(
            operation=d["operation"],
            parameters=dict(d.get("parameters", {})),
            parents=tuple(d.get("parents", ())),
            operation_version=str(d.get("operation_version", "1")),
            timestamp_utc=d.get("timestamp_utc", ""),
            software_version=d.get("software_version", ""),
            warnings=tuple(d.get("warnings", ())),
            step_id=d.get("step_id", new_id()),
        )


@dataclass(frozen=True)
class DatasetMeta:
    """Descriptive and scientific metadata shared by surveys and grids."""

    name: str
    field_kind: FieldKind = FieldKind.UNKNOWN
    field_unit: str = "nT"
    #: Human-readable description of what the values are, e.g.
    #: "first vertical derivative of total-field anomaly".
    quantity: str = ""
    #: CRS as an authority string ("EPSG:32631") or WKT. ``None`` = undeclared.
    crs: str | None = None
    #: Unit of x/y coordinates: "metre", "degree", "foot", ... or "unknown".
    xy_unit: str = "unknown"
    corrections: tuple[str, ...] = ()
    is_synthetic: bool = False
    description: str = ""
    #: Time zone declared on import. If set, the time column is stored in UTC.
    #: ``None`` means times are naive (zone unknown).
    time_zone: str | None = None
    #: Acquisition metadata (survey type, sensor, sensor height, line spacing...).
    survey: dict[str, Any] = field(default_factory=dict)
    provenance: Provenance | None = None
    id: str = field(default_factory=new_id)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "field_kind": self.field_kind.value,
            "field_unit": self.field_unit,
            "quantity": self.quantity,
            "crs": self.crs,
            "xy_unit": self.xy_unit,
            "corrections": list(self.corrections),
            "is_synthetic": self.is_synthetic,
            "description": self.description,
            "time_zone": self.time_zone,
            "survey": _jsonable(self.survey),
            "provenance": self.provenance.to_dict() if self.provenance else None,
            "extra": _jsonable(self.extra),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "DatasetMeta":
        prov = d.get("provenance")
        return cls(
            id=d["id"],
            name=d["name"],
            field_kind=FieldKind(d.get("field_kind", "unknown")),
            field_unit=d.get("field_unit", "nT"),
            quantity=d.get("quantity", ""),
            crs=d.get("crs"),
            xy_unit=d.get("xy_unit", "unknown"),
            corrections=tuple(d.get("corrections", ())),
            is_synthetic=bool(d.get("is_synthetic", False)),
            description=d.get("description", ""),
            time_zone=d.get("time_zone"),
            survey=dict(d.get("survey", {})),
            provenance=Provenance.from_dict(prov) if prov else None,
            extra=dict(d.get("extra", {})),
        )

    def derived(self, *, name: str, provenance: Provenance, **changes: Any) -> "DatasetMeta":
        """Metadata for a child dataset: new id, new provenance, inherited fields."""
        return replace(self, name=name, provenance=provenance, id=new_id(), **changes)


def _jsonable(obj: Any) -> Any:
    """Convert numpy/pandas scalars and containers into JSON-serialisable values."""
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return _jsonable(obj.tolist())
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return None if np.isnan(v) else v
    if isinstance(obj, float) and np.isnan(obj):
        return None
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (pd.Timestamp, datetime)):
        return obj.isoformat()
    if isinstance(obj, enum.Enum):
        return obj.value
    return obj


def jsonable(obj: Any) -> Any:
    """Public wrapper of the JSON conversion helper."""
    return _jsonable(obj)


# ---------------------------------------------------------------------------
# Survey (point / line) dataset
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SurveyDataset:
    """Point or line survey data: a table plus column roles and metadata."""

    data: pd.DataFrame
    roles: ColumnRoles
    meta: DatasetMeta
    kind: ClassVar[str] = "survey"

    def __post_init__(self) -> None:
        missing = [c for c in self.roles.mapped().values() if c not in self.data.columns]
        if missing:
            raise ParameterError(f"Column role(s) refer to missing columns: {missing}")

    # -- access ---------------------------------------------------------------
    @property
    def id(self) -> str:
        return self.meta.id

    @property
    def name(self) -> str:
        return self.meta.name

    @property
    def n_records(self) -> int:
        return len(self.data)

    def has(self, role: str) -> bool:
        return self.roles.get(role) is not None

    def column_name(self, role: str) -> str:
        col = self.roles.get(role)
        if col is None:
            raise MetadataError(
                f"Dataset '{self.name}' has no column assigned to the '{role}' role "
                f"({ROLE_DESCRIPTIONS.get(role, role)}). Assign it in the column mapping."
            )
        return col

    def column(self, role: str) -> np.ndarray:
        """Values of the column mapped to ``role`` as a NumPy array."""
        return self.data[self.column_name(role)].to_numpy()

    def values(self, role: str) -> np.ndarray:
        """Numeric values (float64) of a role column; non-numeric become NaN."""
        return pd.to_numeric(self.data[self.column_name(role)], errors="coerce").to_numpy(float)

    def xy(self) -> tuple[np.ndarray, np.ndarray]:
        return self.values("x"), self.values("y")

    def field_values(self) -> np.ndarray:
        return self.values("field")

    def line_ids(self) -> np.ndarray:
        return self.column("line")

    # -- derivation -------------------------------------------------------------
    def derive(
        self,
        *,
        data: pd.DataFrame | None = None,
        roles: ColumnRoles | None = None,
        name: str,
        provenance: Provenance,
        **meta_changes: Any,
    ) -> "SurveyDataset":
        """Create a child dataset (new id) without modifying ``self``."""
        return SurveyDataset(
            data=self.data.copy() if data is None else data,
            roles=self.roles if roles is None else roles,
            meta=self.meta.derived(name=name, provenance=provenance, **meta_changes),
        )

    def content_hash(self) -> str:
        """SHA-256 of the table content (row hashes + column names)."""
        h = hashlib.sha256()
        h.update(json.dumps(list(map(str, self.data.columns))).encode())
        if len(self.data):
            row_hash = pd.util.hash_pandas_object(self.data, index=False).to_numpy()
            h.update(row_hash.tobytes())
        return h.hexdigest()

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "type": "survey",
            "records": self.n_records,
            "field_kind": self.meta.field_kind.value,
            "field_unit": self.meta.field_unit,
            "crs": self.meta.crs,
            "corrections": list(self.meta.corrections),
            "synthetic": self.meta.is_synthetic,
        }
        if self.has("field"):
            f = self.field_values()
            if np.isfinite(f).any():
                out.update(
                    field_min=float(np.nanmin(f)),
                    field_max=float(np.nanmax(f)),
                    field_mean=float(np.nanmean(f)),
                    field_std=float(np.nanstd(f)),
                    field_missing=int(np.isnan(f).sum()),
                )
        if self.has("x") and self.has("y"):
            x, y = self.xy()
            if np.isfinite(x).any() and np.isfinite(y).any():
                out["extent"] = [
                    float(np.nanmin(x)),
                    float(np.nanmax(x)),
                    float(np.nanmin(y)),
                    float(np.nanmax(y)),
                ]
        if self.has("line"):
            out["lines"] = int(pd.Series(self.column("line")).nunique())
        return out


# ---------------------------------------------------------------------------
# Regular grid
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GridDataset:
    """A regular, node-registered 2-D grid. Row 0 is the southern edge."""

    values: np.ndarray
    x0: float
    y0: float
    dx: float
    dy: float
    meta: DatasetMeta
    kind: ClassVar[str] = "grid"

    def __post_init__(self) -> None:
        arr = np.array(self.values, dtype=float, copy=True)
        if arr.ndim != 2:
            raise ParameterError(f"Grid values must be 2-D, got shape {arr.shape}")
        if arr.shape[0] < 2 or arr.shape[1] < 2:
            raise ParameterError(f"Grid must be at least 2 x 2 nodes, got {arr.shape}")
        if not (self.dx > 0 and self.dy > 0):
            raise ParameterError(f"Grid spacing must be positive, got dx={self.dx}, dy={self.dy}")
        arr.flags.writeable = False
        object.__setattr__(self, "values", arr)
        object.__setattr__(self, "x0", float(self.x0))
        object.__setattr__(self, "y0", float(self.y0))
        object.__setattr__(self, "dx", float(self.dx))
        object.__setattr__(self, "dy", float(self.dy))

    @property
    def id(self) -> str:
        return self.meta.id

    @property
    def name(self) -> str:
        return self.meta.name

    @property
    def ny(self) -> int:
        return self.values.shape[0]

    @property
    def nx(self) -> int:
        return self.values.shape[1]

    @property
    def x(self) -> np.ndarray:
        return self.x0 + self.dx * np.arange(self.nx)

    @property
    def y(self) -> np.ndarray:
        return self.y0 + self.dy * np.arange(self.ny)

    @property
    def extent(self) -> tuple[float, float, float, float]:
        """(xmin, xmax, ymin, ymax) of the grid *nodes*."""
        return (self.x0, self.x0 + self.dx * (self.nx - 1), self.y0, self.y0 + self.dy * (self.ny - 1))

    def mesh(self) -> tuple[np.ndarray, np.ndarray]:
        return np.meshgrid(self.x, self.y)

    @property
    def valid_mask(self) -> np.ndarray:
        return np.isfinite(self.values)

    def derive(
        self, values: np.ndarray, *, name: str, provenance: Provenance, **meta_changes: Any
    ) -> "GridDataset":
        """Child grid with identical geometry and new values."""
        values = np.asarray(values, dtype=float)
        if values.shape != self.values.shape:
            raise ParameterError(
                f"Derived grid shape {values.shape} differs from parent {self.values.shape}"
            )
        return GridDataset(
            values=values,
            x0=self.x0,
            y0=self.y0,
            dx=self.dx,
            dy=self.dy,
            meta=self.meta.derived(name=name, provenance=provenance, **meta_changes),
        )

    def sample(self, x: Iterable[float], y: Iterable[float]) -> np.ndarray:
        """Bilinear interpolation at arbitrary points; NaN outside the grid or
        where any of the four surrounding nodes is no-data."""
        x = np.atleast_1d(np.asarray(x, dtype=float))
        y = np.atleast_1d(np.asarray(y, dtype=float))
        fx = (x - self.x0) / self.dx
        fy = (y - self.y0) / self.dy
        fx, fy = np.broadcast_arrays(fx, fy)
        out = np.full(fx.shape, np.nan)
        v = self.values
        flat_x, flat_y, flat_out = fx.ravel(), fy.ravel(), out.reshape(-1)
        step = 1_000_000  # points per block: keeps the temporary arrays small for surveys of millions of points
        for a in range(0, flat_x.size, step):
            bx, by = flat_x[a:a + step], flat_y[a:a + step]
            inside = (bx >= 0) & (bx <= self.nx - 1) & (by >= 0) & (by <= self.ny - 1)
            if not inside.any():
                continue
            fxi, fyi = bx[inside], by[inside]
            j0 = np.clip(np.floor(fxi).astype(int), 0, self.nx - 2)
            i0 = np.clip(np.floor(fyi).astype(int), 0, self.ny - 2)
            tx, ty = fxi - j0, fyi - i0
            total = np.zeros(fxi.shape)
            for vi, w in ((v[i0, j0], (1 - tx) * (1 - ty)), (v[i0, j0 + 1], tx * (1 - ty)),
                          (v[i0 + 1, j0], (1 - tx) * ty), (v[i0 + 1, j0 + 1], tx * ty)):
                # zero-weight neighbours must not contribute (0 * NaN would hide valid nodes next to gaps)
                total += np.where(w > 0, vi * w, 0.0)
            block = flat_out[a:a + step]
            block[inside] = total
        return out

    def content_hash(self) -> str:
        h = hashlib.sha256()
        h.update(np.ascontiguousarray(self.values).tobytes())
        h.update(np.array([self.x0, self.y0, self.dx, self.dy]).tobytes())
        return h.hexdigest()

    def stats(self) -> dict[str, float]:
        v = self.values[np.isfinite(self.values)]
        if v.size == 0:
            return {"valid_fraction": 0.0}
        return {
            "min": float(v.min()),
            "max": float(v.max()),
            "mean": float(v.mean()),
            "std": float(v.std()),
            "valid_fraction": float(v.size / self.values.size),
        }

    def summary(self) -> dict[str, Any]:
        out = {
            "name": self.name,
            "type": "grid",
            "shape": [self.ny, self.nx],
            "cell_size": [self.dx, self.dy],
            "extent": list(self.extent),
            "field_kind": self.meta.field_kind.value,
            "field_unit": self.meta.field_unit,
            "quantity": self.meta.quantity,
            "crs": self.meta.crs,
            "corrections": list(self.meta.corrections),
            "synthetic": self.meta.is_synthetic,
        }
        out.update(self.stats())
        return out


# ---------------------------------------------------------------------------
# 3-D model of the ground
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VolumeDataset:
    """A property of the ground in rectangular cells, e.g. a susceptibility model.

    ``values[k, i, j]``: layer k (0 = top), row i (0 = south), column j (0 = west).
    (x0, y0) is the **centre** of the south-west cells, so a layer lies node for node on a
    :class:`GridDataset` with the same x0, y0, dx and dy. ``depth_edges`` are the layers'
    boundaries in depth below the datum (positive down), one more than there are layers.
    """

    values: np.ndarray
    x0: float
    y0: float
    dx: float
    dy: float
    depth_edges: np.ndarray
    meta: DatasetMeta
    kind: ClassVar[str] = "volume"

    def __post_init__(self) -> None:
        arr = np.array(self.values, dtype=float, copy=True)
        edges = np.array(self.depth_edges, dtype=float, copy=True)
        if arr.ndim != 3 or min(arr.shape) < 1 or min(arr.shape[1:]) < 2:
            raise ParameterError(f"Volume values must be layers of at least 2 x 2 cells, got shape {arr.shape}")
        if edges.shape != (arr.shape[0] + 1,) or not (np.diff(edges) > 0).all():
            raise ParameterError("A volume needs one more layer boundary than layers, with increasing depth.")
        if not (self.dx > 0 and self.dy > 0):
            raise ParameterError(f"Cell sizes must be positive, got dx={self.dx}, dy={self.dy}")
        arr.flags.writeable = edges.flags.writeable = False
        object.__setattr__(self, "values", arr)
        object.__setattr__(self, "depth_edges", edges)
        for name in ("x0", "y0", "dx", "dy"):
            object.__setattr__(self, name, float(getattr(self, name)))

    @property
    def id(self) -> str:
        return self.meta.id

    @property
    def name(self) -> str:
        return self.meta.name

    @property
    def nz(self) -> int:
        return self.values.shape[0]

    @property
    def ny(self) -> int:
        return self.values.shape[1]

    @property
    def nx(self) -> int:
        return self.values.shape[2]

    @property
    def x(self) -> np.ndarray:
        return self.x0 + self.dx * np.arange(self.nx)

    @property
    def y(self) -> np.ndarray:
        return self.y0 + self.dy * np.arange(self.ny)

    @property
    def layer_depths(self) -> np.ndarray:
        """Depth of the middle of each layer."""
        return 0.5 * (self.depth_edges[1:] + self.depth_edges[:-1])

    @property
    def extent(self) -> tuple[float, float, float, float]:
        """(xmin, xmax, ymin, ymax) of the cells' outer faces."""
        return (self.x0 - self.dx / 2, self.x0 + self.dx * (self.nx - 0.5),
                self.y0 - self.dy / 2, self.y0 + self.dy * (self.ny - 0.5))

    def layer_at(self, depth: float) -> int:
        """The layer holding ``depth`` (the nearest one if it is outside the model)."""
        return int(np.clip(np.searchsorted(self.depth_edges, depth, side="right") - 1, 0, self.nz - 1))

    def strongest(self) -> tuple[int, int, int]:
        """(layer, row, column) of the value farthest from zero."""
        k, i, j = np.unravel_index(int(np.nanargmax(np.abs(self.values))), self.values.shape)
        return int(k), int(i), int(j)

    @property
    def peak(self) -> float:
        """The largest size of a value, whatever its sign."""
        return float(np.nanmax(np.abs(self.values)))

    def layer(self, k: int, *, name: str | None = None, provenance: Provenance | None = None) -> GridDataset:
        """Layer ``k`` as a grid."""
        top, bottom = self.depth_edges[k], self.depth_edges[k + 1]
        text = f"depth {top:.4g}–{bottom:.4g}"
        meta = replace(self.meta, id=new_id(), name=name or f"{self.name} | {text}",
                       quantity=f"{self.meta.quantity}, {text}", provenance=provenance or self.meta.provenance)
        return GridDataset(self.values[k], self.x0, self.y0, self.dx, self.dy, meta)

    def section(self, x: Iterable[float], y: Iterable[float]) -> np.ndarray:
        """Values (layer, point) of the cells under the points; NaN outside the model."""
        j = np.floor((np.atleast_1d(np.asarray(x, float)) - self.x0) / self.dx + 0.5).astype(int)
        i = np.floor((np.atleast_1d(np.asarray(y, float)) - self.y0) / self.dy + 0.5).astype(int)
        ok = (i >= 0) & (i < self.ny) & (j >= 0) & (j < self.nx)
        out = np.full((self.nz, ok.size), np.nan)
        out[:, ok] = self.values[:, i[ok], j[ok]]
        return out

    def content_hash(self) -> str:
        h = hashlib.sha256()
        h.update(np.ascontiguousarray(self.values).tobytes())
        h.update(np.array([self.x0, self.y0, self.dx, self.dy, *self.depth_edges]).tobytes())
        return h.hexdigest()

    def stats(self) -> dict[str, float]:
        v = self.values[np.isfinite(self.values)]
        if v.size == 0:
            return {"valid_fraction": 0.0}
        return {"min": float(v.min()), "max": float(v.max()), "mean": float(v.mean()), "std": float(v.std()),
                "valid_fraction": float(v.size / self.values.size)}

    def summary(self) -> dict[str, Any]:
        out = {"name": self.name, "type": "volume", "shape": [self.nz, self.ny, self.nx],
               "cell_size": [self.dx, self.dy], "extent": list(self.extent),
               "depth_range": [float(self.depth_edges[0]), float(self.depth_edges[-1])],
               "field_kind": self.meta.field_kind.value, "field_unit": self.meta.field_unit,
               "quantity": self.meta.quantity, "crs": self.meta.crs, "synthetic": self.meta.is_synthetic}
        out.update(self.stats())
        return out


Dataset = SurveyDataset | GridDataset | VolumeDataset
