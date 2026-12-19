"""Registration of all user-facing operations.

Each function here is a thin, documented wrapper that:
1. checks scientific preconditions (field kind, corrections already applied, CRS,
   required columns);
2. calls the pure engine function;
3. builds output datasets with correct metadata (kind, unit, quantity,
   corrections) and records warnings/diagnostics.

The registry drives the GUI toolbox, the CLI and recipe replay.
"""

from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pandas as pd

from magsurvey.core.dataset import (
    ColumnRoles,
    Corrections,
    DatasetMeta,
    FieldKind,
    GridDataset,
    SurveyDataset,
)
from magsurvey.core.errors import MetadataError, ParameterError, PreconditionError
from magsurvey.core.operations import InputSlot, OperationOutput, Param, operation
from magsurvey.transforms.fft import DETREND_MODES, PAD_MODES

FIELD_KINDS = tuple(k.value for k in FieldKind)
ANOMALY_LIKE = (FieldKind.ANOMALY, FieldKind.RESIDUAL, FieldKind.REGIONAL)

SURVEY = InputSlot("survey", "survey", "Survey dataset")
GRID = InputSlot("grid", "grid", "Grid")

FFT_PARAMS = (
    Param("detrend", "choice", "plane", choices=DETREND_MODES, advanced=True, label="Trend removed before FFT",
          help="Mean or least-squares plane removed before the FFT (restored where meaningful)."),
    Param("pad_fraction", "float", 0.5, minimum=0.0, maximum=3.0, advanced=True, label="Padding fraction",
          help="Padding added on each side as a fraction of the grid size (reduces wrap-around edge effects)."),
    Param("pad_mode", "choice", "reflect", choices=PAD_MODES, advanced=True, label="Padding mode",
          help="'reflect' mirrors the data and tapers to zero; 'zeros' pads with zeros; 'none' disables padding."),
)


def _fft_kw(p: dict) -> dict:
    return {"detrend": p.pop("detrend"), "pad_fraction": p.pop("pad_fraction"), "pad": p.pop("pad_mode")}


def _len_unit(meta: DatasetMeta) -> str:
    return {"metre": "m", "unknown": "unit", "degree": "deg"}.get(meta.xy_unit, meta.xy_unit)


def _require_cartesian(ds, ctx) -> None:
    if ds.meta.xy_unit == "degree":
        raise PreconditionError(
            f"'{ds.name}' uses geographic coordinates (degrees). Wavenumber filters, derivatives and "
            "gridding need a projected (metric) CRS: run 'Project coordinates' first."
        )
    if ds.meta.xy_unit == "unknown":
        ctx.warn("Coordinate units are unknown: distances, wavelengths and heights are interpreted in the "
                 "dataset's own coordinate units.")


def _require_anomaly(grid, title: str) -> None:
    k = grid.meta.field_kind
    if k == FieldKind.TOTAL_FIELD:
        raise PreconditionError(
            f"{title} requires a total-field ANOMALY, but '{grid.name}' is an absolute total field that still "
            "contains the main field. Remove the main field (IGRF) first, or declare the kind if it is wrong."
        )
    if k not in ANOMALY_LIKE:
        raise PreconditionError(
            f"{title} requires a total-field anomaly (anomaly/residual/regional); '{grid.name}' is "
            f"'{k.value}'. Declare the field kind if it is wrong."
        )


def _warn_fft(diag: dict, ctx) -> None:
    ff = diag.get("filled_fraction", 0.0)
    if ff > 0.02:
        ctx.warn(f"{ff:.0%} of the grid was no-data and was filled for the FFT; results within a few cells "
                 "of gaps and edges are less reliable (gaps are masked again in the output).")


def _warn_scale(grid: GridDataset, ctx, *, height: float | None = None, wavelength: float | None = None,
                what: str = "cut-off wavelength") -> None:
    """Warn when a continuation height or filter wavelength is outside what the grid
    can resolve: the result would then reflect the removed trend and the edge
    padding (or nothing would change) rather than the data."""
    import math

    side = min(grid.nx * grid.dx, grid.ny * grid.dy)
    u = _len_unit(grid.meta)
    if height is not None and height > side / 2:
        f = math.exp(-2 * math.pi * height / side)
        ctx.warn(f"The continuation height ({height:g} {u}) is more than half the grid's shorter side ({side:.4g} {u}): "
                 f"even the longest wavelength the grid holds is reduced to {f:.1%} (factor exp(-2πh/λ)), so the "
                 "result is mostly the removed trend and the edge padding. Use a lower height or a wider grid.")
    if wavelength is not None:
        if wavelength > side:
            ctx.warn(f"The {what} ({wavelength:g} {u}) is longer than the grid's shorter side ({side:.4g} {u}). The grid "
                     "holds no full wavelength that long, so the filter acts on the removed trend and the edge padding "
                     "rather than on the data.")
        elif wavelength < 2 * max(grid.dx, grid.dy):
            ctx.warn(f"The {what} ({wavelength:g} {u}) is shorter than two grid cells "
                     f"({2 * max(grid.dx, grid.dy):g} {u}), the shortest wavelength the grid can hold: the filter "
                     "changes almost nothing.")


def _grid_out(grid: GridDataset, values, ctx, *, suffix: str, quantity: str, unit: str,
              kind: FieldKind = FieldKind.DERIVED, extra: dict | None = None) -> GridDataset:
    return grid.derive(
        values, name=f"{grid.name} | {suffix}", provenance=ctx.provenance, field_kind=kind,
        field_unit=unit, quantity=quantity, extra={**grid.meta.extra, **(extra or {})},
    )


def _points_dataset(df: pd.DataFrame, parent, ctx, *, name: str, field_col: str, quantity: str, unit: str,
                    kind: FieldKind = FieldKind.DERIVED) -> SurveyDataset:
    meta = DatasetMeta(
        name=name, field_kind=kind, field_unit=unit, quantity=quantity, crs=parent.meta.crs,
        xy_unit=parent.meta.xy_unit, is_synthetic=parent.meta.is_synthetic,
        corrections=parent.meta.corrections, provenance=ctx.provenance,
        description=f"Derived from '{parent.name}'.",
    )
    return SurveyDataset(data=df.reset_index(drop=True), roles=ColumnRoles(x="x", y="y", field=field_col), meta=meta)


# =============================================================================
# Import / metadata
# =============================================================================


@operation(
    "io.import_table", title="Import table (CSV/TXT/XYZ/GDB)", category="Data",
    params=(Param("spec", "text", None, label="Import specification (JSON)",
                  help="Serialized ImportSpec: path, delimiter, header, column roles, CRS, units, field kind, time."),),
    description="""
Reads a delimited text file, an ASEG-GDF2 file set or a Geosoft database into a
survey dataset. The raw file is not modified;
its SHA-256 hash, malformed records, missing/non-numeric values, possible no-data
sentinels and duplicate records are reported. Unit/time conversions create new
columns. Nothing about CRS, units, time zone or the nature of the values is
assumed silently.
""",
)
def _import_table(*, ctx, spec):
    from magsurvey.io.tabular import ImportSpec, read_table

    d = json.loads(spec) if isinstance(spec, str) else dict(spec)
    d["path"] = ctx.resolve_path(d["path"])
    ds, report = read_table(ImportSpec.from_dict(d), progress=ctx.progress)
    report.path = json.loads(spec)["path"] if isinstance(spec, str) else spec["path"]
    for w in report.warnings:
        ctx.warn(w)
    for a in report.assumptions:
        ctx.warn(f"Assumption: {a}")
    if report.n_malformed:
        ctx.warn(f"{report.n_malformed} malformed record(s) excluded (see import report).")
    meta = replace(ds.meta, provenance=ctx.provenance)
    return OperationOutput([SurveyDataset(ds.data, ds.roles, meta)], report=report.to_dict())


@operation(
    "io.import_grid", title="Import grid (GeoTIFF, ASCII, Surfer, Geosoft)", category="Data",
    params=(
        Param("path", "str", None, help="GeoTIFF (.tif), ESRI ASCII (.asc), Surfer (.grd: ASCII, 6 or 7 binary) or Geosoft (.grd) grid."),
        Param("field_kind", "choice", "unknown", choices=FIELD_KINDS, help="What the grid values represent."),
        Param("unit", "str", "nT", help="Unit of the grid values."),
    ),
    description="Reads a single-band raster grid through GDAL (rasterio), or a Geosoft version-2 grid directly. Toolkit "
                "metadata is restored from GeoTIFF tags when present; a Geosoft grid's coordinate system is read from the "
                ".grd.gi or .grd.xml file beside it.",
)
def _import_grid(*, ctx, path, field_kind, unit):
    from magsurvey.io.grids import read_raster

    g, notes = read_raster(ctx.resolve_path(path), field_kind=field_kind, unit=unit)
    for n in notes:
        ctx.warn(n)
    g = GridDataset(values=g.values, x0=g.x0, y0=g.y0, dx=g.dx, dy=g.dy, meta=replace(g.meta, provenance=ctx.provenance))
    return OperationOutput([g], report={"notes": notes, **g.summary()})


@operation(
    "io.import_iaga2002", title="Import observatory data (IAGA-2002)", category="Data",
    params=(
        Param("path", "str", None, label="File(s)",
              help="IAGA-2002 file(s) of ONE observatory; separate several daily files with ';'."),
        Param("time_zone", "str", "UTC",
              help="Time zone of the file's times. INTERMAGNET observatories use UTC; change it only for a "
                   "station documented to log local time."),
        Param("f_source", "choice", "auto", choices=("auto", "scalar", "vector"), label="Total field from",
              help="auto: the scalar F column (or F = F(v) - G); otherwise F from the vector components. "
                   "'vector' forces F from X, Y, Z (or H, Z), which is not absolute for variation data."),
        Param("name", "str", "", help="Dataset name (empty = station code, date and data type)."),
    ),
    description="""
Reads geomagnetic observatory data in the IAGA-2002 exchange format (the format
served by INTERMAGNET, the USGS and BGS web services) into a base-station
dataset: UTC times and the total field F, for diurnal correction. 99999
(missing) and 88888 (not observed) become no-data and are counted. The station
name, code, location and data type (variation, provisional, quasi-definitive,
definitive) are kept with the dataset; variation data and vector-derived F are
reported as such.
""",
    references=("IAGA2002", "INTERMAGNET2026"),
)
def _import_iaga2002(*, ctx, path, time_zone, f_source, name):
    from magsurvey.io.iaga2002 import read_iaga2002

    paths = [ctx.resolve_path(p.strip()) for p in str(path).split(";") if p.strip()]
    ds, rep = read_iaga2002(paths, time_zone=time_zone or "UTC", f_source=f_source, name=name or None)
    for w in rep.warnings:
        ctx.warn(w)
    if rep.n_malformed:
        ctx.warn(f"{rep.n_malformed} malformed record(s) excluded (see the report).")
    meta = replace(ds.meta, provenance=ctx.provenance)
    return OperationOutput([SurveyDataset(ds.data, ds.roles, meta)], report=rep.to_dict())


@operation(
    "io.declare_metadata", title="Declare / correct metadata", category="Data",
    inputs=(InputSlot("dataset", "any", "Dataset"),),
    params=(
        Param("field_kind", "choice", "keep", choices=("keep",) + FIELD_KINDS,
              help="Declare what the values are. Changing this does not change any values."),
        Param("crs", "str", "", label="CRS (declaration only)",
              help="Declare the CRS of the existing coordinates (no transformation). Empty = keep."),
        Param("name", "str", "", help="New name (empty = automatic)."),
    ),
    description="""
Creates a copy of a dataset with corrected metadata (e.g. the user realises the
values are already an anomaly, or declares the CRS the coordinates were recorded
in). No numbers change. The change is recorded in the processing history so
reviewers can see that a declaration — not a computation — was made.
""",
)
def _declare_metadata(*, ctx, dataset, field_kind, crs, name):
    from magsurvey.io import crs as crsmod

    from magsurvey.io.tabular import field_kind_conflict

    changes = {}
    if field_kind != "keep":
        changes["field_kind"] = FieldKind(field_kind)
        changes["quantity"] = FieldKind(field_kind).description
        vals = dataset.values if isinstance(dataset, GridDataset) else (
            dataset.field_values() if dataset.has("field") else np.array([]))
        msg = field_kind_conflict(FieldKind(field_kind), vals)
        if msg:
            ctx.warn(msg)
    if crs:
        c = crsmod.parse_crs(crs)
        changes["crs"] = crsmod.crs_to_string(c)
        changes["xy_unit"] = crsmod.xy_unit(c)
    nm = name or f"{dataset.name} | metadata"
    if isinstance(dataset, GridDataset):
        out = dataset.derive(dataset.values, name=nm, provenance=ctx.provenance, **changes)
    else:
        roles = dataset.roles
        if "crs" in changes and crsmod.is_geographic(changes["crs"]) and dataset.has("x"):
            roles = roles.with_(lon=roles.lon or roles.x, lat=roles.lat or roles.y)
        out = dataset.derive(name=nm, provenance=ctx.provenance, roles=roles, **changes)
    return OperationOutput([out], report={"changes": {k: str(v) for k, v in changes.items()}})


@operation(
    "io.project_coordinates", title="Project coordinates", category="Data",
    inputs=(SURVEY,),
    params=(Param("target_crs", "str", "auto_utm", label="Target CRS",
                  help="EPSG code such as 'EPSG:32631', or 'auto_utm' for the UTM zone of the survey centre."),),
    description="""
Transforms positions to a projected CRS with PROJ (pyproj). Source positions are
the longitude/latitude columns if mapped, otherwise x/y in the declared CRS. New
columns ``x_proj``/``y_proj`` are added; original columns are kept.
""",
)
def _project_coordinates(*, ctx, survey, target_crs):
    from magsurvey.io import crs as crsmod

    if survey.has("lon") and survey.has("lat"):
        src = survey.meta.crs if crsmod.is_geographic(survey.meta.crs) else "EPSG:4326"
        if not crsmod.is_geographic(survey.meta.crs):
            ctx.warn("Longitude/latitude columns assumed to be WGS 84 (EPSG:4326).")
        xs, ys = survey.values("lon"), survey.values("lat")
    elif survey.has("x") and survey.has("y"):
        if not survey.meta.crs:
            raise MetadataError("The dataset has no declared CRS; declare it before projecting.")
        src = survey.meta.crs
        xs, ys = survey.xy()
    else:
        raise MetadataError("No coordinate columns mapped.")
    if target_crs == "auto_utm":
        lon, lat = crsmod.transform(xs, ys, src, "EPSG:4326")
        target_crs = crsmod.suggest_utm(float(np.nanmedian(lon)), float(np.nanmedian(lat)))
        ctx.warn(f"Target CRS chosen automatically: {crsmod.crs_name(target_crs)}.")
    tc = crsmod.parse_crs(target_crs)
    if tc.is_geographic:
        raise ParameterError("Target CRS must be projected (metric).")
    xp, yp = crsmod.transform(xs, ys, src, target_crs)
    df = survey.data.copy()
    df["x_proj"], df["y_proj"] = xp, yp
    roles = survey.roles.with_(x="x_proj", y="y_proj")
    if crsmod.is_geographic(src) and not survey.has("lon"):
        roles = roles.with_(lon=survey.roles.x, lat=survey.roles.y)
    out = survey.derive(data=df, roles=roles, name=f"{survey.name} | {crsmod.crs_to_string(tc)}",
                        provenance=ctx.provenance, crs=crsmod.crs_to_string(tc), xy_unit=crsmod.xy_unit(tc))
    return OperationOutput([out], report={"source_crs": src, "target_crs": crsmod.crs_to_string(tc)})


# =============================================================================
# Quality control
# =============================================================================


@operation(
    "qc.run_checks", title="Run quality-control checks", category="Quality control",
    inputs=(SURVEY,),
    params=(
        Param("spike_method", "choice", "median3", choices=("median3", "hampel"),
              help="median3: residual from a 3-point running median vs line noise level (robust on steep flanks); "
                   "hampel: moving-window median/MAD test."),
        Param("spike_window", "int", 11, minimum=3, maximum=501, help="Window length (records) for the Hampel test."),
        Param("spike_sigma", "float", 6.0, minimum=1.0, help="Spike threshold in robust noise standard deviations."),
        Param("spike_min_deviation", "float", 0.0, minimum=0.0, unit="nT", help="Ignore deviations smaller than this."),
        Param("outlier_threshold", "float", None, allow_none=True, minimum=1.0,
              help="Modified z-score threshold for global outliers (empty = off; real anomalies are often flagged)."),
        Param("gap_factor", "float", 3.0, minimum=1.0, help="Flag gaps larger than this multiple of the median station spacing."),
        Param("duplicate_tolerance", "float", 0.0, minimum=0.0, help="Positions closer than this are duplicates (0 = identical)."),
        Param("sampling_tolerance", "float", 0.5, minimum=0.0, help="Flag sampling intervals deviating by more than this fraction of the median."),
        Param("max_speed", "float", None, allow_none=True, minimum=0.0, unit="m/s",
              help="Flag implausible platform speed (e.g. 3 for walking, 90 for aircraft). Empty = skip."),
    ),
    description="""
Flags (never deletes) missing values, spikes (median-of-3 residual by default, or a Hampel
filter), global outliers
(modified z-score), duplicate/zero positions, gaps and stationary steps along lines,
time reversals and irregular sampling, and implausible GPS speeds. Adds boolean
``qc_*`` columns and reports the fourth-difference noise estimate per line.
""",
    references=("Tukey1977", "Hampel1974", "Leys2013", "IglewiczHoaglin1993"),
)
def _qc_run(*, ctx, survey, **p):
    from magsurvey.qc.checks import QCParameters, run_qc

    res = run_qc(survey, QCParameters(**p))
    df = survey.data.drop(columns=[c for c in survey.data.columns if c.startswith("qc_")])
    df = pd.concat([df, res.flags], axis=1)
    n_any = int(res.flags["qc_any"].sum()) if "qc_any" in res.flags else 0
    if n_any:
        ctx.warn(f"{n_any} record(s) flagged for inspection. Flags mark records to inspect; they are not "
                 "automatically wrong.")
    out = survey.derive(data=df, name=f"{survey.name} | QC flags", provenance=ctx.provenance)
    return OperationOutput([out], report=res.summary)


@operation(
    "qc.apply_flags", title="Apply QC flags (edit data)", category="Quality control",
    inputs=(SURVEY,),
    params=(
        Param("flag_columns", "str", "qc_spike", help="Comma-separated flag columns to apply, e.g. 'qc_spike,qc_outlier'."),
        Param("action", "choice", "set_nan", choices=("set_nan", "interpolate", "remove_rows"),
              help="set_nan: flagged field values become no-data; interpolate: linear interpolation along the line; "
                   "remove_rows: drop flagged records."),
    ),
    description="""
The only operation that edits measurements, and only on explicit request. The
original values remain in the parent dataset; this creates a new dataset with a
new field column (``<field>_edited``) and records how many values were changed.
""",
)
def _qc_apply(*, ctx, survey, flag_columns, action):
    cols = [c.strip() for c in flag_columns.split(",") if c.strip()]
    missing = [c for c in cols if c not in survey.data.columns]
    if missing:
        raise PreconditionError(f"Flag column(s) not found: {missing}. Run the QC checks first.")
    flags = survey.data[cols].fillna(False).astype(bool).any(axis=1).to_numpy()
    df = survey.data.copy()
    fcol = survey.column_name("field")
    roles = survey.roles
    if action == "remove_rows":
        df = df.loc[~flags].reset_index(drop=True)
    else:
        new = f"{fcol}_edited"
        vals = survey.field_values().copy()
        vals[flags] = np.nan
        if action == "interpolate":
            from magsurvey.qc.lines import along_line_distance, line_groups
            x, y = survey.xy()
            lines = survey.line_ids() if survey.has("line") else np.zeros(len(vals))
            dist = along_line_distance(x, y, lines)
            for idx in line_groups(lines).values():
                seg = vals[idx]
                ok = np.isfinite(seg)
                if ok.sum() >= 2 and (~ok).any():
                    seg[~ok] = np.interp(dist[idx][~ok], dist[idx][ok], seg[ok], left=np.nan, right=np.nan)
                    vals[idx] = seg
        df[new] = vals
        roles = roles.with_(field=new)
    ctx.warn(f"{int(flags.sum())} record(s) edited by '{action}' using flags {cols}.")
    out = survey.derive(data=df, roles=roles, name=f"{survey.name} | edited", provenance=ctx.provenance,
                        corrections=survey.meta.corrections + (Corrections.QC_EDIT,))
    return OperationOutput([out], report={"edited_records": int(flags.sum()), "action": action, "flags": cols})


@operation(
    "qc.identify_lines", title="Identify survey lines from track", category="Quality control",
    inputs=(SURVEY,),
    params=(
        Param("gap_factor", "float", 5.0, minimum=1.0, help="Break where a step exceeds this multiple of the median step."),
        Param("turn_angle", "float", 45.0, minimum=1.0, maximum=180.0, unit="deg", help="Break where the heading changes by more than this."),
        Param("min_points", "int", 10, minimum=2, help="Segments with fewer records are labelled -1 (turns)."),
    ),
    description="Segments a continuous track into straight lines (heuristic; inspect the result on the map) and "
                "classifies them as traverse lines or tie lines by direction.",
)
def _qc_identify_lines(*, ctx, survey, gap_factor, turn_angle, min_points):
    from magsurvey.qc.lines import classify_lines, identify_lines

    x, y = survey.xy()
    lab = identify_lines(x, y, gap_factor=gap_factor, turn_angle=turn_angle, min_points=min_points)
    df = survey.data.copy()
    df["line_auto"] = lab
    types = classify_lines(x, y, lab)
    df["line_type_auto"] = [types.get(v, "other") if v >= 0 else "turn" for v in lab]
    ctx.warn("Line identification is heuristic: check the result on the survey map.")
    out = survey.derive(data=df, roles=survey.roles.with_(line="line_auto", line_type="line_type_auto"),
                        name=f"{survey.name} | lines", provenance=ctx.provenance)
    n_lines = len(set(lab.tolist()) - {-1})
    return OperationOutput([out], report={"lines_found": n_lines, "records_unassigned": int((lab < 0).sum()),
                                          "types": {str(k): v for k, v in types.items()}})


# =============================================================================
# Corrections
# =============================================================================


@operation(
    "corrections.diurnal", title="Diurnal correction (base station)", category="Corrections",
    inputs=(SURVEY, InputSlot("base", "survey", "Base-station dataset")),
    params=(
        Param("datum", "choice", "median", choices=("median", "mean", "first", "value"),
              help="Base datum B0 in T_corr = T_obs - (B(t) - B0)."),
        Param("datum_value", "float", None, allow_none=True, unit="nT", help="B0 when datum = 'value'."),
        Param("max_gap_s", "float", 120.0, minimum=0.0, unit="s",
              help="Readings falling in base-station gaps longer than this are not corrected."),
        Param("smoothing_s", "float", None, allow_none=True, minimum=0.0, unit="s",
              help="Optional moving-average smoothing of the base record."),
        Param("confirm_same_clock", "bool", False,
              help="Required when either time series has no declared time zone: confirm both use the same clock/zone."),
    ),
    description="""
Removes time variations of the external field recorded by a base-station
magnetometer: T_corr = T_obs − (B(t) − B0), with B(t) linearly interpolated to
the survey times. Readings outside base coverage or in long base gaps are NOT
corrected (no extrapolation) and are flagged. Assumes the variation is the same at
the survey and base: the agreement weakens with distance, and fails near the
equatorial electrojet, in auroral zones and during storms. For an observatory base
(IAGA-2002 import) the distance to the survey is reported.
""",
    references=("Luyendyk1997", "Reeves2005"),
)
def _diurnal(*, ctx, survey, base, datum, datum_value, max_gap_s, smoothing_s, confirm_same_clock):
    from magsurvey.corrections.diurnal import diurnal_correction, times_to_seconds

    _refuse_time_variation(survey)
    for ds, label in ((survey, "survey"), (base, "base station")):
        if not ds.has("time"):
            raise MetadataError(f"The {label} dataset has no time column mapped.")
        if not ds.has("field"):
            raise MetadataError(f"The {label} dataset has no field column mapped.")
    st, s_aware = times_to_seconds(survey.column("time"))
    bt, b_aware = times_to_seconds(base.column("time"))
    if s_aware != b_aware:
        raise MetadataError("One dataset has time-zone-aware (UTC) times and the other naive times. Declare the "
                            "time zone of both datasets on import.")
    if not s_aware:
        if not confirm_same_clock:
            raise MetadataError("Neither dataset has a declared time zone. Set 'confirm_same_clock' to confirm "
                                "that survey and base times use the same clock and zone.")
        ctx.warn("Time zones undeclared; correction relies on the user's confirmation that both clocks agree.")
    res = diurnal_correction(st, survey.field_values(), bt, base.field_values(), datum=datum,
                             datum_value=datum_value, max_gap_s=max_gap_s, smoothing_s=smoothing_s)
    n_bad = int((res.flag_outside_coverage | res.flag_in_gap).sum())
    if n_bad:
        ctx.warn(f"{n_bad} reading(s) could not be corrected (outside base coverage or in base gaps) and are "
                 "set to no-data in the corrected column.")
    if res.report["base_range_in_span_nT"] > 200:
        ctx.warn("Base-station range exceeds 200 nT during the survey: possible magnetic storm; spatial "
                 "uniformity of the variation is doubtful.")
    dist = _base_distance_km(survey, base, ctx)
    if dist is not None:
        res.report["base_distance_km"] = dist
        res.report["base_station"] = base.meta.survey.get("observatory_code") or base.name
    df = survey.data.copy()
    fcol = survey.column_name("field")
    df["diurnal_base_nT"] = res.base_interpolated
    df["diurnal_correction_nT"] = res.correction
    df[f"{fcol}_dc"] = res.corrected
    df["qc_diurnal_uncorrected"] = res.flag_outside_coverage | res.flag_in_gap
    out = survey.derive(data=df, roles=survey.roles.with_(field=f"{fcol}_dc"), name=f"{survey.name} | diurnal",
                        provenance=ctx.provenance, corrections=survey.meta.corrections + (Corrections.DIURNAL,),
                        quantity=(survey.meta.quantity or survey.meta.field_kind.description) + " (diurnally corrected)")
    return OperationOutput([out], report=res.report)


def _base_distance_km(survey, base, ctx) -> float | None:
    """Distance from an observatory base (IAGA-2002 metadata) to the survey's median position."""
    sv = base.meta.survey or {}
    blat, blon = sv.get("station_latitude"), sv.get("station_longitude")
    if blat is None or blon is None:
        return None
    try:
        lon, lat = _positions_lonlat(survey, ctx)
    except Exception:  # noqa: BLE001 - no CRS: the distance is simply not reported
        return None
    ok = np.isfinite(lon) & np.isfinite(lat)
    if not ok.any():
        return None
    from pyproj import Geod

    _, _, d = Geod(ellps="WGS84").inv(float(blon), float(blat), float(np.median(lon[ok])), float(np.median(lat[ok])))
    return float(d) / 1000.0


def _refuse_time_variation(survey) -> None:
    done = [c for c in Corrections.TIME_VARIATION if c in survey.meta.corrections]
    if done:
        raise PreconditionError(f"'{survey.name}' has already been corrected for time variation ({', '.join(done)}). "
                                "Correcting again would subtract the variation twice.")


@operation(
    "corrections.diurnal_column", title="Diurnal correction (base values in a column)", category="Corrections",
    inputs=(SURVEY,),
    params=(
        Param("base_column", "column", None, label="Base-station column",
              help="Column holding the base-station reading already matched to each record (contractor files "
                   "often carry one, e.g. 'bmagf', 'BASEMAG', 'DIURNAL')."),
        Param("datum", "choice", "median", choices=("median", "mean", "first", "value"),
              help="Base datum B0 in T_corr = T_obs - (B - B0)."),
        Param("datum_value", "float", None, allow_none=True, unit="nT", help="B0 when datum = 'value'."),
    ),
    description="""
Diurnal correction when the base-station reading has already been merged into
the survey file, one value per record: T_corr = T_obs − (B − B0). No time
matching is needed because the merge was done when the file was made (check its
documentation for how). Records without a base value are NOT corrected and are
flagged.
""",
    references=("Luyendyk1997", "Reeves2005"),
)
def _diurnal_column(*, ctx, survey, base_column, datum, datum_value):
    _refuse_time_variation(survey)
    if not survey.has("field"):
        raise MetadataError("The survey has no field column mapped.")
    if base_column not in survey.data.columns:
        raise ParameterError(f"Column '{base_column}' is not in '{survey.name}'.")
    if base_column == survey.column_name("field"):
        raise ParameterError("The base-station column cannot be the survey's own field column.")
    b = pd.to_numeric(survey.data[base_column], errors="coerce").to_numpy(float)
    ok = np.isfinite(b)
    if ok.sum() < 1:
        raise PreconditionError(f"Column '{base_column}' has no numeric values.")
    if datum == "median":
        b0 = float(np.median(b[ok]))
    elif datum == "mean":
        b0 = float(np.mean(b[ok]))
    elif datum == "first":
        b0 = float(b[ok][0])
    else:
        if datum_value is None:
            raise MetadataError("datum = 'value' needs datum_value.")
        b0 = float(datum_value)
    med = float(np.median(b[ok]))
    if not 15000 <= abs(med) <= 75000:
        ctx.warn(f"The median of '{base_column}' is {med:.4g} nT, not in the range of Earth's total field; check "
                 "that it holds base-station total-field readings in nT.")
    corr = b - b0
    f = survey.field_values()
    df = survey.data.copy()
    fcol = survey.column_name("field")
    df["diurnal_correction_nT"] = corr
    df[f"{fcol}_dc"] = f - corr
    df["qc_diurnal_uncorrected"] = ~ok
    if (~ok).any():
        ctx.warn(f"{int((~ok).sum())} record(s) have no base value and were not corrected (no-data in the "
                 "corrected column, flagged).")
    span = float(np.ptp(b[ok]))
    if span > 200:
        ctx.warn(f"The base readings vary by {span:.0f} nT: possible magnetic storm; check that the variation was "
                 "the same at the base and over the survey.")
    out = survey.derive(data=df, roles=survey.roles.with_(field=f"{fcol}_dc"), name=f"{survey.name} | diurnal",
                        provenance=ctx.provenance, corrections=survey.meta.corrections + (Corrections.DIURNAL,),
                        quantity=(survey.meta.quantity or survey.meta.field_kind.description) + " (diurnally corrected)")
    rep = {"base_column": base_column, "datum_mode": datum, "datum_nT": b0, "base_range_nT": span,
           "not_corrected": int((~ok).sum()), "correction_min_nT": float(np.nanmin(corr)),
           "correction_max_nT": float(np.nanmax(corr))}
    return OperationOutput([out], report=rep)


@operation(
    "corrections.loop_drift", title="Drift correction from base re-occupations (loops)", category="Corrections",
    inputs=(SURVEY,),
    params=(
        Param("base_value", "str", "BASE", label="Base station identifier",
              help="Value that marks a base-station reading in the base column (e.g. BASE, 0, 100)."),
        Param("base_column", "column", None, allow_none=True, label="Base column",
              help="Column holding station identifiers (empty = the column mapped as 'station')."),
        Param("datum", "choice", "first", choices=("first", "value"),
              help="first: corrected values are relative to the first base reading; value: to datum_value."),
        Param("datum_value", "float", None, allow_none=True, unit="nT", help="B0 when datum = 'value'."),
    ),
    description="""
For ground surveys that control time variation by returning to a base station
(loops) instead of running a recording base. The change of the base reading
between visits (diurnal variation plus instrument drift) is assumed linear in
time, interpolated to every reading and subtracted: T_corr = T_obs − (B(t) − B0).
Readings before the first or after the last base visit are not corrected and are
flagged. Base readings stay in the dataset, flagged. A table of loops gives each
loop's duration, change and drift rate.
""",
    references=("Telford1990", "MilsomEriksen2011"),
)
def _loop_drift(*, ctx, survey, base_value, base_column, datum, datum_value):
    from magsurvey.corrections.diurnal import times_to_seconds
    from magsurvey.corrections.drift import loop_drift_correction, match_base

    if Corrections.LOOP_DRIFT in survey.meta.corrections:
        raise PreconditionError(f"'{survey.name}' has already been loop-corrected.")
    if Corrections.DIURNAL in survey.meta.corrections:
        ctx.warn("A diurnal correction is already recorded: the loop correction will remove only what still "
                 "changes at the base (e.g. instrument drift). Use one method for the diurnal variation, not both.")
    col = base_column or survey.roles.station
    if not col:
        raise MetadataError("Give the base column, or map a 'station' column, to identify base readings.")
    if col not in survey.data.columns:
        raise ParameterError(f"Column '{col}' is not in '{survey.name}'.")
    for role in ("time", "field"):
        if not survey.has(role):
            raise MetadataError(f"Loop correction needs a {role} column mapped.")
    is_base = match_base(survey.data[col], base_value)
    if not is_base.any():
        raise PreconditionError(f"No reading in '{col}' equals {base_value!r}.")
    t, _aware = times_to_seconds(survey.column("time"))
    res = loop_drift_correction(t, survey.field_values(), is_base, datum=datum, datum_value=datum_value)
    n_out = int(res.flag_outside.sum())
    if n_out:
        ctx.warn(f"{n_out} reading(s) lie before the first or after the last base visit and were not corrected "
                 "(no extrapolation); they are flagged.")
    df = survey.data.copy()
    fcol = survey.column_name("field")
    df["drift_base_nT"] = res.base_interpolated
    df["drift_correction_nT"] = res.correction
    df[f"{fcol}_ldc"] = res.corrected
    df["is_base_reading"] = res.is_base
    df["qc_drift_uncorrected"] = res.flag_outside
    loops = res.loops.copy()
    if len(loops):
        t0 = pd.Timestamp("1970-01-01")
        loops.insert(1, "start", (t0 + pd.to_timedelta(loops["start_s"], unit="s")).astype(str))
        loops.insert(2, "end", (t0 + pd.to_timedelta(loops["end_s"], unit="s")).astype(str))
        loops = loops.drop(columns=["start_s", "end_s"])
    out = survey.derive(data=df, roles=survey.roles.with_(field=f"{fcol}_ldc"), name=f"{survey.name} | loop drift",
                        provenance=ctx.provenance, corrections=survey.meta.corrections + (Corrections.LOOP_DRIFT,),
                        quantity=(survey.meta.quantity or survey.meta.field_kind.description)
                        + " (drift corrected from base loops)")
    rep = {k: v for k, v in res.report.items() if not k.endswith("_visit_s")}
    rep["base_column"] = col
    rep["base_value"] = base_value
    return OperationOutput([out], report=rep, tables={"loops": loops})


@operation(
    "corrections.lag", title="Lag (parallax) correction", category="Corrections",
    inputs=(SURVEY,),
    params=(
        Param("lag", "float", None, label="Lag",
              help="How late each reading is relative to its position. Positive = move readings back along the "
                   "line."),
        Param("lag_unit", "choice", "seconds", choices=("seconds", "records", "metres"), label="Lag unit",
              help="seconds (needs time), records (fiducials; constant sampling) or metres along track."),
    ),
    description="""
Moves each reading to where it was measured: P(t) = P_GPS(t − lag). The lag
combines the magnetometer's processing delay and the antenna-to-sensor
separation divided by ground speed. Uncorrected, anomalies shift along the
direction of travel and opposite-direction lines show a herringbone pattern.
Positions are interpolated within each line only; readings whose shifted
position falls outside their line get no position and are flagged. Values are
not changed; new coordinate columns are added and the originals kept.
""",
    references=("Luyendyk1997", "Reeves2005"),
)
def _lag(*, ctx, survey, lag, lag_unit):
    from magsurvey.corrections.diurnal import times_to_seconds
    from magsurvey.corrections.lag import lag_shift

    if Corrections.LAG in survey.meta.corrections:
        raise PreconditionError(f"A lag correction is already recorded for '{survey.name}'.")
    if not survey.has("line"):
        raise MetadataError("Lag correction works line by line: map a line column (or run 'Identify lines').")
    roles = [r for r in ("x", "y", "lon", "lat") if survey.has(r)]
    if not ({"x", "y"} <= set(roles) or {"lon", "lat"} <= set(roles)):
        raise MetadataError("The survey has no coordinates (x/y or lon/lat) to correct.")
    times = None
    if survey.has("time"):
        times, _ = times_to_seconds(survey.column("time"))
    elif lag_unit == "seconds":
        raise MetadataError("A lag in seconds needs a time column; give the lag in records or metres instead.")
    x = y = None
    if survey.has("x") and survey.has("y") and survey.meta.xy_unit in ("metre", "unknown"):
        x, y = survey.xy()
    if lag_unit == "metres" and x is None:
        raise PreconditionError("A lag in metres needs projected x/y coordinates in metres; project the data first.")
    if lag_unit == "metres" and survey.meta.xy_unit == "unknown":
        ctx.warn("Coordinate units are unknown; the lag distance is taken in the coordinates' own units.")
    if lag < 0:
        ctx.warn("Negative lag: readings are moved FORWARD along each line.")
    coords = {r: survey.values(r) for r in roles}
    res = lag_shift(coords, survey.line_ids(), lag, lag_unit, times_s=times, x=x, y=y)
    df = survey.data.copy()
    new_roles = {}
    for r in roles:
        col = survey.column_name(r)
        new = f"{col}_lag"
        df[new] = res.coords[r]
        new_roles[r] = new
    df["qc_lag_no_position"] = res.flag
    if res.flag.any():
        ctx.warn(f"{int(res.flag.sum())} reading(s) at line ends have no lag-corrected position (positions are not "
                 "extrapolated); their new coordinates are no-data and they are flagged.")
    out = survey.derive(data=df, roles=survey.roles.with_(**new_roles), name=f"{survey.name} | lag",
                        provenance=ctx.provenance, corrections=survey.meta.corrections + (Corrections.LAG,))
    rep = dict(res.report)
    rep["new_columns"] = new_roles
    return OperationOutput([out], report=rep, tables={"lines": res.per_line})


def _positions_lonlat(survey, ctx):
    from magsurvey.io import crs as crsmod

    if survey.has("lon") and survey.has("lat"):
        return survey.values("lon"), survey.values("lat")
    x, y = survey.xy()
    return crsmod.to_lonlat(x, y, survey.meta.crs)


def _survey_years(survey, date_source, survey_date):
    from magsurvey.corrections.igrf import decimal_year

    if date_source == "time_column":
        if not survey.has("time"):
            raise MetadataError("No time column mapped; choose date_source='fixed_date' and give the survey date.")
        t = pd.to_datetime(pd.Series(survey.column("time")))
        if t.isna().any():
            raise MetadataError(f"{int(t.isna().sum())} record(s) have no valid time.")
        return decimal_year(t)
    if not survey_date:
        raise MetadataError("The survey date is required for the main-field model (e.g. '2024-03-15').")
    return np.full(survey.n_records, decimal_year([pd.Timestamp(survey_date)])[0])


def _survey_heights(survey, height_source, height_m):
    if height_source == "elevation_column":
        if not survey.has("elevation"):
            raise MetadataError("No elevation column mapped; choose height_source='constant'.")
        return survey.values("elevation")
    if height_m is None:
        raise MetadataError("Give the sensor height above the ellipsoid (m).")
    return np.full(survey.n_records, float(height_m))


IGRF_PARAMS = (
    Param("date_source", "choice", "time_column", choices=("time_column", "fixed_date"),
          help="Use each record's time, or a single survey date."),
    Param("survey_date", "str", "", help="Survey date (YYYY-MM-DD) when date_source = fixed_date."),
    Param("height_source", "choice", "elevation_column", choices=("elevation_column", "constant"),
          help="Sensor height from the elevation column or a constant."),
    Param("height_m", "float", None, allow_none=True, unit="m", help="Constant sensor height above the WGS84 ellipsoid."),
    Param("height_reference", "choice", "ellipsoid", choices=("ellipsoid", "mean_sea_level"),
          help="Reference of the heights. MSL heights are used as if ellipsoidal (geoid undulation ignored; "
               "error of a few nT at most)."),
)


@operation(
    "corrections.igrf_removal", title="Remove main field (IGRF-14)", category="Corrections",
    inputs=(SURVEY,), params=IGRF_PARAMS,
    description="""
Computes the IGRF-14 core-field intensity |F| at each reading (position, height,
date) and forms the total-field anomaly ΔT = T − |F_IGRF|. Requires an ABSOLUTE
total-field dataset (refused for data already reduced to an anomaly), geographic
positions (from lon/lat columns or a declared CRS), and dates. IGRF models only the
core field; the anomaly still contains any uncorrected external field and model error.
""",
    references=("Beggan2026", "Alken2021", "Blakely1995"),
)
def _igrf_removal(*, ctx, survey, date_source, survey_date, height_source, height_m, height_reference):
    from magsurvey.corrections.igrf import MODEL_NAME, igrf, model_segment

    if survey.meta.field_kind != FieldKind.TOTAL_FIELD:
        raise PreconditionError(
            f"Main-field removal needs an ABSOLUTE total-field dataset; '{survey.name}' is declared as "
            f"'{survey.meta.field_kind.value}'. If the values really are absolute, declare the field kind first."
        )
    if Corrections.MAIN_FIELD in survey.meta.corrections:
        raise PreconditionError("The main field has already been removed from this dataset.")
    if not any(c in survey.meta.corrections for c in Corrections.TIME_VARIATION):
        ctx.warn("No diurnal correction recorded for this dataset; the anomaly will contain time variations.")
    lon, lat = _positions_lonlat(survey, ctx)
    at_origin = int(np.sum((lon == 0) & (lat == 0)))
    if at_origin:
        ctx.warn(f"{at_origin} record(s) are at longitude 0, latitude 0, a common placeholder for a missing GPS fix. "
                 "Their main field was computed at 0°N 0°E and is wrong unless the survey really is there. QC flags "
                 "them (qc_zero_position): leave them out of gridding.")
    years = _survey_years(survey, date_source, survey_date)
    h = _survey_heights(survey, height_source, height_m)
    if height_reference == "mean_sea_level":
        ctx.warn("Heights above mean sea level used as ellipsoidal heights (geoid undulation ignored).")
    f = survey.field_values()
    if np.nanmedian(f) < 15000 or np.nanmedian(f) > 75000:
        ctx.warn(f"Median field value {np.nanmedian(f):.0f} nT is outside the range of Earth's total field "
                 "(~22 000–67 000 nT): check that these are absolute total-field readings in nT.")
    ig = igrf(lon, lat, h, years)
    df = survey.data.copy()
    df["igrf_F_nT"] = ig["F"]
    df["igrf_I_deg"] = ig["I"]
    df["igrf_D_deg"] = ig["D"]
    df["anomaly_nT"] = f - ig["F"]
    seg = sorted({model_segment(float(t)) for t in np.unique(np.round(years, 3))})
    out = survey.derive(data=df, roles=survey.roles.with_(field="anomaly_nT"), name=f"{survey.name} | IGRF removed",
                        provenance=ctx.provenance, field_kind=FieldKind.ANOMALY,
                        quantity=f"total-field anomaly (T − |F| {MODEL_NAME})",
                        corrections=survey.meta.corrections + (Corrections.MAIN_FIELD,))
    rep = {"model": MODEL_NAME, "segments": seg,
           "igrf_F_range_nT": [float(np.nanmin(ig["F"])), float(np.nanmax(ig["F"]))],
           "mean_inclination_deg": float(np.nanmean(ig["I"])), "mean_declination_deg": float(np.nanmean(ig["D"]))}
    return OperationOutput([out], report=rep)


@operation(
    "corrections.igrf_parameters", title="IGRF field parameters (I, D, F)", category="Corrections",
    inputs=(SURVEY,),
    params=(Param("survey_date", "str", "", help="Date (YYYY-MM-DD); empty = median time of the dataset."),
            Param("height_m", "float", 0.0, unit="m", help="Height above the ellipsoid.")),
    description="Reports the IGRF-14 inclination, declination and intensity at the survey centre — the inputs "
                "needed for reduction to the pole/equator. Produces no dataset.",
    references=("Beggan2026",),
)
def _igrf_params(*, ctx, survey, survey_date, height_m):
    from magsurvey.corrections.igrf import decimal_year, igrf

    lon, lat = _positions_lonlat(survey, ctx)
    if survey_date:
        ty = decimal_year([pd.Timestamp(survey_date)])[0]
    elif survey.has("time"):
        t = pd.to_datetime(pd.Series(survey.column("time")))
        ty = float(np.median(decimal_year(t.dropna())))
    else:
        raise MetadataError("Give a survey date.")
    lo, la = float(np.nanmedian(lon)), float(np.nanmedian(lat))
    r = igrf(lo, la, height_m, ty)
    rep = {"longitude": lo, "latitude": la, "decimal_year": float(ty), "inclination_deg": float(r["I"]),
           "declination_deg": float(r["D"]), "intensity_nT": float(r["F"])}
    if abs(rep["inclination_deg"]) < 20:
        ctx.warn(f"Low magnetic inclination ({rep['inclination_deg']:.1f}°): RTP will be unstable; consider RTE "
                 "or the analytic signal.")
    return OperationOutput([], report=rep)


def tie_mask(values, tie_values: str = "tie") -> np.ndarray:
    """Records whose line-type value is one of ``tie_values`` (comma-separated).

    Text is compared without case or surrounding spaces; numbers numerically, so
    the code '4' matches 4 and 4.0.
    """
    wanted = [t.strip().lower() for t in str(tie_values).split(",") if t.strip()]
    nums = []
    for t in wanted:
        try:
            nums.append(float(t))
        except ValueError:
            pass
    s = pd.Series(values)
    if pd.api.types.is_numeric_dtype(s.dtype) and not pd.api.types.is_bool_dtype(s.dtype):
        return np.isin(s.to_numpy(float), nums) if nums else np.zeros(len(s), dtype=bool)
    text = s.astype("string").str.strip().str.lower()
    hit = text.isin(wanted).fillna(False).to_numpy(bool)
    if nums:
        hit = hit | np.isin(pd.to_numeric(text, errors="coerce").to_numpy(float), nums)
    return hit


def _no_tie_message(values, tie_values: str, otherwise: str = "identify the ties by direction") -> str:
    seen = pd.Series(values).dropna().unique()
    shown = ", ".join(f"{v:g}" if isinstance(v, (int, float, np.number)) else str(v) for v in sorted(seen, key=str)[:10])
    more = f" and {len(seen) - 10} more" if len(seen) > 10 else ""
    return (f"the line-type column holds {shown}{more}, and none of them is a tie value ('{tie_values}'). Set "
            "'Tie-line values' to the code the survey documentation gives for tie lines, or "
            f"{otherwise}.")


@operation(
    "corrections.tie_line_levelling", title="Tie-line levelling", category="Corrections",
    inputs=(SURVEY,),
    params=(
        Param("method", "choice", "network_robust",
              choices=("ties_fixed_constant", "ties_fixed_linear", "network_least_squares", "network_robust"),
              help="Network: lines and ties are adjusted together; robust (the default) down-weights crossovers "
                   "that disagree with the rest. Ties fixed: the ties are the reference, so every error on a tie "
                   "goes into the lines that cross it; use it only if the ties are known to be right."),
        Param("tie_source", "choice", "line_type_column", choices=("line_type_column", "direction"),
              help="Identify tie lines from the line-type column, or by line direction."),
        Param("tie_values", "str", "tie", label="Tie-line values",
              help="Values of the line-type column that mark tie lines, comma-separated: 'tie', or the code "
                   "the survey documentation gives (e.g. 4)."),
        Param("direction_tolerance", "float", 30.0, minimum=1.0, maximum=45.0, unit="deg"),
    ),
    description="""
Finds crossovers between traverse and tie lines, computes misfits (tie − line)
and removes level differences: by default a network adjustment of lines and ties
together, robust with Huber weights so that a few bad crossovers cannot pull whole
lines; or least squares; or a constant or linear correction per line with the ties
held fixed. The crossover table, a per-line table with the median misfit before and
after, and before/after misfit statistics are reported. Relative levels only; the
absolute level is not recoverable.
""",
    references=("Luyendyk1997", "Yarger1978", "Huber1964"),
)
def _tie_levelling(*, ctx, survey, method, tie_source, direction_tolerance, tie_values="tie"):
    from magsurvey.corrections.levelling import MAX_GAP_STEPS, level_lines
    from magsurvey.qc.lines import classify_lines

    if not survey.has("line"):
        raise MetadataError("Tie-line levelling needs a line identifier column.")
    x, y = survey.xy()
    lines = survey.line_ids()
    if tie_source == "line_type_column":
        if not survey.has("line_type"):
            raise MetadataError("No line-type column mapped; use tie_source='direction'.")
        is_tie = tie_mask(survey.column("line_type"), tie_values)
        types = {k: ("tie" if t else "line") for k, t in zip(lines, is_tie)}
        if not any(v == "tie" for v in types.values()):
            raise PreconditionError(f"No tie lines identified: {_no_tie_message(survey.column('line_type'), tie_values)}")
    else:
        types = classify_lines(x, y, lines, direction_tolerance)
    if not any(v == "tie" for v in types.values()):
        raise PreconditionError("No tie lines identified.")
    lev, xo, table, rep = level_lines(x, y, survey.field_values(), lines, types, method)
    if rep.get("lines_without_crossovers"):
        ctx.warn(f"{len(rep['lines_without_crossovers'])} line(s) have no crossovers and were not levelled.")
    if rep.get("crossovers_skipped_in_gaps"):
        ctx.warn(f"{rep['crossovers_skipped_in_gaps']} crossover(s) were not used: the field value is missing there, "
                 f"over more than {MAX_GAP_STEPS:g} sample spacings on the line or the tie.")
    if method.startswith("network") and rep.get("network_parts", 1) > 1:
        ctx.warn(f"The crossovers form {rep['network_parts']} separate networks: no line or tie joins them. Each is "
                 "levelled within itself, but no crossover fixes their levels relative to each other, so they may "
                 "be offset by a constant. Level each part on its own, or add a tie line that crosses them.")
    before, after = rep.get("misfit_median_abs_before"), rep.get("misfit_median_abs_after")
    if before is not None and after > before:
        unit = survey.meta.field_unit
        msg = (f"Levelling made the crossover misfits worse: median |misfit| {before:.2f} {unit} before, "
               f"{after:.2f} {unit} after.")
        if not method.startswith("network"):
            ties = table[table["type"] == "tie"].dropna(subset=["median_misfit_after"])
            worst = ties.reindex(ties["median_misfit_after"].abs().sort_values(ascending=False).index).head(3)
            if len(worst):
                msg += " Median misfit left on the ties: " + ", ".join(
                    f"{r.line} {r.median_misfit_after:+.2f}" for r in worst.itertuples()) + "."
            msg += (" This method takes the tie lines as correct; if a tie has a level error of its own, every "
                    "line it crosses inherits it. The network methods (network_least_squares, network_robust) adjust "
                    "the ties as well.")
        ctx.warn(msg)
    df = survey.data.copy()
    fcol = survey.column_name("field")
    df[f"{fcol}_lev"] = lev
    out = survey.derive(data=df, roles=survey.roles.with_(field=f"{fcol}_lev"), name=f"{survey.name} | levelled",
                        provenance=ctx.provenance,
                        corrections=survey.meta.corrections + (Corrections.TIE_LINE_LEVELLING,))
    return OperationOutput([out], report=rep, tables={"crossovers": xo, "line_corrections": table})


@operation(
    "corrections.microlevelling", title="Microlevelling (grid)", category="Corrections",
    inputs=(GRID,),
    params=(
        Param("line_azimuth", "float", 0.0, minimum=0.0, maximum=180.0, unit="deg", help="Flight-line direction (from north)."),
        Param("line_spacing", "float", 100.0, minimum=0.0, help="Line spacing (grid units)."),
        Param("across_factor", "float", 4.0, minimum=1.0, help="Across-line high-pass cut-off = factor × line spacing."),
        Param("along_wavelength", "float", None, allow_none=True, help="Along-line low-pass cut-off (default 10 × line spacing)."),
        Param("order", "int", 4, minimum=1, maximum=16, help="Butterworth filter order."),
        Param("amplitude_limit", "float", None, allow_none=True, minimum=0.0, help="Clip the noise estimate to ± this value."),
    ) + FFT_PARAMS,
    description="""
Estimates residual line-parallel noise by an across-line high-pass and along-line
low-pass filter (approach of Minty, 1991) and subtracts it. Produces the corrected
grid AND the removed-noise grid, which must be inspected: microlevelling cannot
distinguish level errors from real anomalies elongated parallel to the lines.
""",
    references=("Minty1991",),
)
def _microlevel(*, ctx, grid, line_azimuth, line_spacing, across_factor, along_wavelength, order, amplitude_limit, **p):
    from magsurvey.transforms.microlevel import microlevel

    _require_cartesian(grid, ctx)
    corr, noise, diag = microlevel(grid.values, grid.dx, grid.dy, line_azimuth=line_azimuth, line_spacing=line_spacing,
                                   across_factor=across_factor, along_wavelength=along_wavelength, order=order,
                                   amplitude_limit=amplitude_limit, **_fft_kw(p))
    _warn_fft(diag, ctx)
    ctx.warn("Inspect the removed-noise grid: coherent geological features in it mean the parameters are too aggressive.")
    g1 = grid.derive(corr, name=f"{grid.name} | microlevelled", provenance=ctx.provenance,
                     corrections=grid.meta.corrections + (Corrections.MICROLEVELLING,))
    g2 = _grid_out(grid, noise, ctx, suffix="microlevelling noise removed", quantity="removed line noise",
                   unit=grid.meta.field_unit)
    return OperationOutput([g1, g2], report=diag)


# =============================================================================
# Gridding
# =============================================================================


def _ties_by_direction(x, y, lines, ok) -> tuple[np.ndarray, str]:
    """Records on lines that run across the main line direction, for a survey without
    a line-type column, and which lines those are in words ("" = none), because it is a guess."""
    from magsurvey.qc.lines import classify_lines

    lines = np.asarray(lines)
    types = classify_lines(x[ok], y[ok], lines[ok])
    ties = [k for k, t in types.items() if t == "tie"]
    if not ties:
        return np.zeros(len(lines), dtype=bool), ""
    names = ", ".join(str(k) for k in ties[:6]) + (f" and {len(ties) - 6} more" if len(ties) > 6 else "")
    return pd.Series(lines).isin(ties).to_numpy(), f"{len(ties)} of {len(types)} lines run across the others ({names})"


def _gridding_inputs(ctx, survey, cell_size, margin, exclude_tie_lines, tie_values):
    """What every gridding method needs: the usable records (mask ``ok``), the grid
    specification and the reason for its cell size. Leaves out tie lines if asked,
    and warns when the points already lie on a lattice."""
    from magsurvey.gridding.core import GridSpec, suggest_cell_size
    from magsurvey.gridding.lattice import looks_like_grid_export, regular_lattice

    _require_cartesian(survey, ctx)
    x, y = survey.xy()
    v = survey.field_values()
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(v)
    n_tie = None
    if exclude_tie_lines:
        if survey.has("line_type"):
            is_tie = tie_mask(survey.column("line_type"), tie_values)
            if not (ok & is_tie).any():
                ctx.warn("No tie-line records found, so nothing was left out: "
                         + _no_tie_message(survey.column("line_type"), tie_values, "import the file without that "
                                           "column, so that the ties are recognised by direction"))
        elif survey.has("line"):
            is_tie, which = _ties_by_direction(x, y, survey.line_ids(), ok)
            ctx.warn(f"No line-type column is mapped, so tie lines were recognised by direction: {which} and were left "
                     "out. Check them on the survey map." if which else "No line runs across the main line direction, so "
                     "no tie lines were found and nothing was left out.")
        else:
            raise MetadataError("Leaving out the tie lines needs the line names or the line-type column mapped. "
                                "'Identify survey lines from track' can make them.")
        n_tie = int((ok & is_tie).sum())
        ok &= ~is_tie
    if ok.sum() < 3:
        raise PreconditionError("Fewer than three valid observations.")
    lat = regular_lattice(x[ok], y[ok])
    if looks_like_grid_export(lat):
        ctx.warn(f"These points already lie on a regular {lat['dx']:g} {_len_unit(survey.meta)} lattice "
                 "(a gridded product?). "
                 "'Grid from regularly spaced points (exact)' places them on nodes without interpolation.")
    reason = "user-specified"
    if cell_size is None:
        cell_size, reason = suggest_cell_size(x[ok], y[ok], survey.line_ids()[ok] if survey.has("line") else None)
        ctx.warn(f"Cell size {cell_size:.4g} chosen automatically: {reason}.")
    spec = GridSpec.from_extent(x[ok].min(), x[ok].max(), y[ok].min(), y[ok].max(), cell_size, margin=margin)
    if spec.size > 4_000_000:
        raise ParameterError(f"Grid would have {spec.size:,} nodes; increase the cell size.")
    return x, y, v, ok, spec, reason, n_tie


@operation(
    "gridding.grid", title="Grid survey data", category="Gridding",
    inputs=(SURVEY,),
    params=(
        Param("method", "choice", "minimum_curvature", choices=("minimum_curvature", "linear", "cubic", "idw", "nearest")),
        Param("cell_size", "float", None, allow_none=True, minimum=0.0,
              help="Grid cell size; empty = 1/4 of the line spacing or the median station spacing."),
        Param("blank_distance", "float", None, allow_none=True, minimum=0.0,
              help="Nodes farther than this from any observation become no-data; empty = automatic."),
        Param("margin", "float", 0.0, minimum=0.0, help="Extend the grid beyond the data extent."),
        Param("aggregate", "choice", "mean", choices=("mean", "block_mean", "block_median"),
              help="'mean' merges identical positions; block options reduce to one value per cell first."),
        Param("smoothing", "float", 0.01, minimum=1e-8, advanced=True, help="Minimum curvature: smoothness weight λ."),
        Param("tension", "float", 0.25, minimum=0.0, maximum=0.99, advanced=True, help="Minimum curvature: tension T."),
        Param("idw_power", "float", 2.0, minimum=0.5, maximum=6.0, advanced=True),
        Param("idw_neighbours", "int", 12, minimum=1, maximum=200, advanced=True),
        Param("exclude_tie_lines", "bool", False, label="Grid traverse lines only",
              help="Leave the tie lines out. They serve the levelling, and a level error left on a tie shows as "
                   "a streak along it. Without a line-type column, the ties are recognised by direction."),
        Param("tie_values", "str", "tie", label="Tie-line values", advanced=True,
              help="With 'Grid traverse lines only': values of the line-type column that mark tie lines, "
                   "comma-separated ('tie', or the survey's code, e.g. 4)."),
    ),
    description="""
Interpolates the survey field onto a regular grid with the chosen method, then
BLANKS nodes far from data so that extrapolation is never presented as data.
Minimum curvature (thin-plate with tension) is the usual choice for magnetic data.
Tie lines can be left out, so that the grid is made from the traverse lines only.
""",
    references=("Briggs1974", "SmithWessel1990", "Reeves2005"),
)
def _grid(*, ctx, survey, method, cell_size, blank_distance, margin, aggregate, smoothing, tension,
          idw_power, idw_neighbours, exclude_tie_lines=False, tie_values="tie"):
    from magsurvey.gridding.core import grid_data

    x, y, v, ok, spec, reason, n_tie = _gridding_inputs(ctx, survey, cell_size, margin, exclude_tie_lines,
                                                        tie_values)
    if spec.size > 1_000_000:
        ctx.warn(f"Large grid ({spec.size:,} nodes): gridding may take minutes and use several GB of memory.")
    g, info = grid_data(x[ok], y[ok], v[ok], spec, method=method, blank_distance=blank_distance,
                        aggregate=aggregate, smoothing=smoothing, tension=tension, power=idw_power,
                        neighbours=idw_neighbours)
    if info["blanked_fraction"] > 0:
        ctx.warn(f"{info['blanked_fraction']:.0%} of nodes blanked (> {info['blank_distance']:.4g} from data).")
    if method == "cubic":
        ctx.warn("Cubic (Clough-Tocher) interpolation can overshoot near steep gradients.")
    if method == "idw":
        ctx.warn("IDW produces 'bull's-eye' artefacts around isolated observations.")
    info["cell_size_reason"] = reason
    if n_tie is not None:
        info["tie_records_excluded"] = n_tie
    meta = survey.meta.derived(name=f"{survey.name} | grid {method}", provenance=ctx.provenance,
                               extra={"gridding": info})
    return OperationOutput([GridDataset(g, spec.x0, spec.y0, spec.dx, spec.dy, meta)], report=info)


def _grid_common_params():
    return (
        Param("cell_size", "float", None, allow_none=True, minimum=0.0,
              help="Grid cell size; empty = 1/4 of the line spacing or the median station spacing."),
        Param("blank_distance", "float", None, allow_none=True, minimum=0.0,
              help="Nodes farther than this from any observation become no-data; empty = automatic."),
        Param("margin", "float", 0.0, minimum=0.0, help="Extend the grid beyond the data extent."),
    )


def _tie_params():
    return (
        Param("exclude_tie_lines", "bool", False, label="Grid traverse lines only",
              help="Leave the tie lines out. They serve the levelling, and a level error left on a tie shows as "
                   "a streak along it. Without a line-type column, the ties are recognised by direction."),
        Param("tie_values", "str", "tie", label="Tie-line values", advanced=True,
              help="With 'Grid traverse lines only': values of the line-type column that mark tie lines, "
                   "comma-separated ('tie', or the survey's code, e.g. 4)."),
    )


def _blank(ctx, spec, xa, ya, blank_distance):
    """Nodes to compute (True) and blanking report; distances are measured to the
    observations themselves, as in 'Grid survey data'."""
    from magsurvey.gridding.core import default_blank_distance, distance_to_data

    if blank_distance is None:
        blank_distance = default_blank_distance(xa, ya, spec)
    dist = distance_to_data(spec, xa, ya)
    active = dist <= blank_distance
    frac = float(1.0 - active.mean())
    if frac > 0:
        ctx.warn(f"{frac:.0%} of nodes blanked (> {blank_distance:.4g} from data).")
    return active, {"blank_distance": float(blank_distance), "blanked_fraction": frac,
                    "valid_fraction": float(active.mean())}


@operation(
    "gridding.kriging", title="Grid by kriging (with uncertainty)", category="Gridding",
    inputs=(SURVEY,),
    params=_grid_common_params() + (
        Param("variogram_model", "choice", "auto", choices=("auto", "spherical", "exponential", "gaussian"),
              help="'auto' fits all three models and keeps the one that best predicts observations left out "
                   "in turn (cross-validation)."),
        Param("nugget", "float", None, allow_none=True, minimum=0.0, advanced=True,
              help="Variogram nugget, in the field's unit squared (e.g. nT²); empty = fitted."),
        Param("sill", "float", None, allow_none=True, minimum=0.0, advanced=True,
              help="Total sill (nugget included), in the field's unit squared; empty = fitted."),
        Param("variogram_range", "float", None, allow_none=True, minimum=0.0, label="Range", advanced=True,
              help="Practical range: the distance beyond which values are about uncorrelated; empty = fitted."),
        Param("neighbours", "int", 32, minimum=3, maximum=128, advanced=True,
              help="Most observations used for each node."),
        Param("per_quadrant", "int", 8, minimum=0, maximum=64, advanced=True,
              help="Most observations from each quadrant around a node, so that neighbouring lines contribute; "
                   "0 = simply the nearest."),
        Param("aggregate", "choice", "block_mean", choices=("block_mean", "block_median", "mean"), advanced=True,
              help="Reduce the data to one value per cell first (recommended: nearly coincident points make "
                   "the kriging equations unstable and add no information)."),
    ) + _tie_params(),
    description="""
Ordinary kriging: each node is a weighted sum of nearby observations, with the
weights that minimise the estimation error for a variogram fitted to the data.
Produces the grid AND a grid of the kriging standard deviation, which shows where
the estimate is well constrained (near data) and where it is not (between lines,
in gaps). The variogram fit and a cross-validation are reported: if the model's
uncertainty is realistic, the standardised cross-validation errors have a
standard deviation near 1.
""",
    references=("Matheron1963", "Cressie1985", "IsaaksSrivastava1989"),
)
def _krige(*, ctx, survey, cell_size, blank_distance, margin, variogram_model, nugget, sill, variogram_range,
           neighbours, per_quadrant, aggregate, exclude_tie_lines=False, tie_values="tie"):
    from magsurvey.gridding.core import aggregate_points
    from magsurvey.gridding.kriging import choose_variogram, krige_nodes

    x, y, v, ok, spec, reason, n_tie = _gridding_inputs(ctx, survey, cell_size, margin, exclude_tie_lines,
                                                        tie_values)
    xa, ya, va = aggregate_points(x[ok], y[ok], v[ok], aggregate, spec=spec)
    if xa.size < 3:
        raise PreconditionError("Fewer than three observations remain after reducing to one value per cell.")
    pq = per_quadrant or None
    ctx.progress(0.02, "fitting the variogram")
    try:
        vg, vinfo, exp, models = choose_variogram(xa, ya, va, variogram_model, nugget=nugget, sill=sill,
                                                  range_=variogram_range, neighbours=neighbours, per_quadrant=pq)
    except ValueError as exc:
        raise ParameterError(f"The variogram could not be fitted: {exc}") from exc
    active, binfo = _blank(ctx, spec, x[ok], y[ok], blank_distance)
    X, Y = spec.mesh()
    est, sd = krige_nodes(X, Y, active, xa, ya, va, vg, neighbours=neighbours, per_quadrant=pq,
                          progress=lambda f: ctx.progress(0.2 + 0.78 * f, "kriging"))
    cv = vinfo["cross_validation"]
    if not vinfo["reaches_sill_within_lags"]:
        ctx.warn("The variogram does not level off within the lag range: the field varies at a scale larger than "
                 "a third of the survey (a regional trend). The local neighbourhood copes with it, but the "
                 "kriging standard deviation is less reliable; consider removing the regional field first.")
    s = cv["std_standardised_error"]
    if np.isfinite(s) and not (0.7 <= s <= 1.4):
        ctx.warn(f"The kriging standard deviation is not calibrated: in cross-validation the errors were "
                 f"{'smaller' if s < 1 else 'larger'} than it predicts (standardised errors with standard deviation "
                 f"{s:.2f}, ideal 1). Read the standard-deviation grid as relative, not absolute.")
    info = {"method": "ordinary kriging", "variogram_model": vg.model, "variogram_nugget": vg.nugget,
            "variogram_sill": vg.sill, "variogram_range": vg.range, "cv_rms_error": cv["rms_error"],
            "cv_std_standardised_error": cv["std_standardised_error"],
            "points_input": int(ok.sum()), "points_used": int(xa.size),
            "aggregate": aggregate, "neighbours": neighbours, "per_quadrant": per_quadrant,
            "cell_size_reason": reason, **binfo, "variogram": vinfo["variogram"], "variogram_fit": {
                k: vinfo[k] for k in ("fitted", "weighted_rms", "reaches_sill_within_lags", "max_lag", "chosen_by")},
            "cross_validation": cv, "kriging_sd_median": float(np.nanmedian(sd)) if active.any() else float("nan")}
    if n_tie is not None:
        info["tie_records_excluded"] = n_tie
    quantity = survey.meta.quantity or survey.meta.field_kind.description
    m1 = survey.meta.derived(name=f"{survey.name} | grid kriging", provenance=ctx.provenance,
                             extra={"gridding": info})
    m2 = survey.meta.derived(name=f"{survey.name} | kriging standard deviation", provenance=ctx.provenance,
                             field_kind=FieldKind.DERIVED, quantity=f"kriging standard deviation of {quantity}",
                             extra={"gridding": info})
    return OperationOutput([GridDataset(est, spec.x0, spec.y0, spec.dx, spec.dy, m1),
                            GridDataset(sd, spec.x0, spec.y0, spec.dx, spec.dy, m2)],
                           report=info, tables={"variogram": exp, "variogram_models": models})


@operation(
    "gridding.equivalent_sources", title="Grid by equivalent sources (uses heights)", category="Gridding",
    inputs=(SURVEY,),
    params=_grid_common_params() + (
        Param("height", "float", None, allow_none=True, label="Grid height",
              help="Height of the grid, in the vertical reference of the elevation column; empty = the median "
                   "observation height. Above the observations, the grid is upward continued."),
        Param("source_spacing", "float", None, allow_none=True, minimum=0.0, advanced=True,
              help="One source per block of this size; empty = the cell size, increased if more than "
                   "4000 sources would be needed."),
        Param("depth", "float", None, allow_none=True, minimum=0.0, advanced=True,
              help="Depth of the sources below the observations; empty = 4.5 × the source spacing."),
        Param("damping", "float", None, allow_none=True, minimum=0.0, advanced=True,
              help="Regularisation (dimensionless); empty = chosen by cross-validation."),
    ) + _tie_params(),
    description="""
Fits a layer of point sources below the observations to the data, then computes
their field on a regular grid at ONE height. The grid is a field that could
exist (it is harmonic), and readings taken at different heights (drape flying,
ground surveys over topography) are put on a common level instead of being mixed.
Needs a total-field ANOMALY and, for its full benefit, the elevation column.
""",
    references=("Dampney1969", "Cordell1992", "SolerUieda2021", "Harmonica"),
)
def _equivalent_sources(*, ctx, survey, cell_size, blank_distance, margin, height, source_spacing, depth, damping,
                        exclude_tie_lines=False, tie_values="tie"):
    from magsurvey.gridding import eqsources as eq

    kind = survey.meta.field_kind
    if kind == FieldKind.TOTAL_FIELD:
        raise PreconditionError(
            f"Equivalent sources need a total-field ANOMALY, but '{survey.name}' is an absolute total field: its "
            "main (core) field cannot be represented by sources just below the survey. Remove the main field "
            "(IGRF) first.")
    if kind not in ANOMALY_LIKE:
        ctx.warn("Equivalent sources assume a field produced by sources below the survey (an anomaly); check "
                 "what the values are.")
    x, y, v, ok, spec, reason, n_tie = _gridding_inputs(ctx, survey, cell_size, margin, exclude_tie_lines,
                                                        tie_values)
    lu = _len_unit(survey.meta)
    if survey.has("elevation"):
        z = pd.to_numeric(pd.Series(survey.column("elevation")), errors="coerce").to_numpy(float)
        if not np.isfinite(z[ok]).any():
            raise PreconditionError("The elevation column has no values for the usable records.")
        missing = int((ok & ~np.isfinite(z)).sum())
        if missing:
            ctx.warn(f"{missing} record(s) without an elevation were left out.")
        ok &= np.isfinite(z)
    else:
        z = np.zeros_like(x)
        ctx.warn("No elevation column is mapped: all readings are taken to be at the same height (0), and the grid "
                 "height is relative to them. Map the elevation column to use the method's main advantage.")
    # one value per cell (with the mean height), as in the other gridding methods
    i = np.rint((y[ok] - spec.y0) / spec.dy).astype(np.int64)
    j = np.rint((x[ok] - spec.x0) / spec.dx).astype(np.int64)
    cells = pd.DataFrame({"i": i, "j": j, "x": x[ok], "y": y[ok], "z": z[ok], "v": v[ok]}).groupby(["i", "j"]).mean()
    xa, ya, za, va = (cells[c].to_numpy() for c in ("x", "y", "z", "v"))
    if xa.size < 3:
        raise PreconditionError("Fewer than three observations remain after reducing to one value per cell.")
    spacing = float(source_spacing) if source_spacing else spec.dx
    if spacing <= 0:
        raise ParameterError("The source spacing must be positive.")
    src = eq.block_positions(xa, ya, za, spacing)
    while src[0].size > eq.MAX_SOURCES:
        spacing *= 1.25
        src = eq.block_positions(xa, ya, za, spacing)
    if spacing > (source_spacing or spec.dx) * 1.0001:
        ctx.warn(f"Source spacing increased to {spacing:.4g} {lu} to stay within {eq.MAX_SOURCES} sources: "
                 f"wavelengths shorter than about {2 * spacing:.4g} {lu} are smoothed.")
    d = float(depth) if depth else eq.default_depth(src[0], src[1])
    if d <= 0:
        raise ParameterError("The source depth must be positive.")
    src = (src[0], src[1], src[2] - d)
    h = float(np.median(za)) if height is None else float(height)
    if h <= float(src[2].max()):
        raise ParameterError(f"The grid height {h:.4g} {lu} is at or below the deepest-lying sources' level "
                             f"({src[2].max():.4g} {lu}); choose a height above the observations.")
    if h < float(za.min()) - 1e-9:
        ctx.warn(f"The grid height {h:.4g} {lu} is below the lowest observation ({za.min():.4g} {lu}): that is "
                 "downward continuation, which amplifies noise.")
    coefs, finfo, cvt = eq.fit(xa, ya, za, va, src, damping, cv_block=2.0 * spacing,
                               progress=lambda f, m="": ctx.progress(0.9 * f, m))
    active, binfo = _blank(ctx, spec, x[ok], y[ok], blank_distance)
    X, Y = spec.mesh()
    g = np.full(X.shape, np.nan)
    if active.any():
        ctx.progress(0.92, "computing the grid")
        g[active] = eq.predict(X[active], Y[active], np.full(int(active.sum()), h), src, coefs)
    info = {"method": "equivalent sources", "points_input": int(ok.sum()), "points_used": int(xa.size),
            "cell_size_reason": reason, "grid_height": h, "observation_height_min": float(za.min()),
            "observation_height_max": float(za.max()), "source_spacing": spacing, "source_depth": d, **finfo, **binfo}
    if n_tie is not None:
        info["tie_records_excluded"] = n_tie
    quantity = survey.meta.quantity or kind.description
    meta = survey.meta.derived(name=f"{survey.name} | grid equivalent sources {h:g} {lu}", provenance=ctx.provenance,
                               quantity=f"{quantity} at height {h:g} {lu} (equivalent sources)",
                               extra={"gridding": info})
    tables = {"damping_cross_validation": cvt} if cvt is not None else {}
    return OperationOutput([GridDataset(g, spec.x0, spec.y0, spec.dx, spec.dy, meta)], report=info, tables=tables)


@operation(
    "gridding.from_lattice", title="Grid from regularly spaced points (exact)", category="Gridding",
    inputs=(SURVEY,),
    params=(Param("tolerance", "float", 0.01, minimum=1e-6, maximum=0.25,
                  help="Allowed offset of a point from its lattice node, as a fraction of the spacing."),),
    description="""
For data that already lie on a regular grid — typically a gridded product
delivered as X, Y, Z text. Each value is placed on its node EXACTLY: no
interpolation and no smoothing. Nodes without a value remain no-data; duplicate
positions are averaged. Refused if the points are not on a regular lattice (use
'Grid survey data' for line or scattered data).
""",
)
def _grid_lattice(*, ctx, survey, tolerance):
    from magsurvey.gridding.lattice import lattice_to_grid, regular_lattice

    _require_cartesian(survey, ctx)
    x, y = survey.xy()
    v = survey.field_values()
    ok = np.isfinite(x) & np.isfinite(y)
    lat = regular_lattice(x[ok], y[ok], tolerance)
    if lat is None:
        raise PreconditionError(
            f"The points of '{survey.name}' are not on a regular lattice (within {tolerance:g} of the spacing). "
            "Use 'Grid survey data' (interpolation) instead.")
    if lat["nx"] * lat["ny"] > 25_000_000:
        raise ParameterError(f"Lattice of {lat['nx']} x {lat['ny']} nodes is too large.")
    g, dup = lattice_to_grid(lat["i"], lat["j"], v[ok], lat["nx"], lat["ny"])
    ratio = max(lat["dx"], lat["dy"]) / min(lat["dx"], lat["dy"])
    if ratio > 2:
        ctx.warn(f"Lattice cells are anisotropic ({lat['dx']:g} x {lat['dy']:g}): this looks like line data, for "
                 "which interpolation to square cells ('Grid survey data') is usually more appropriate.")
    if dup:
        ctx.warn(f"{dup} node(s) had several points; their values were averaged.")
    info = {k: lat[k] for k in ("x0", "y0", "dx", "dy", "nx", "ny", "filled_fraction", "max_offset", "n_points")}
    info.update(method="exact lattice placement", duplicate_nodes=dup, valid_fraction=float(np.isfinite(g).mean()))
    meta = survey.meta.derived(name=f"{survey.name} | grid (exact)", provenance=ctx.provenance,
                               extra={"gridding": info})
    return OperationOutput([GridDataset(g, lat["x0"], lat["y0"], lat["dx"], lat["dy"], meta)], report=info)


@operation(
    "gridding.window", title="Cut out part of a grid", category="Gridding",
    inputs=(GRID,),
    params=(
        Param("x_min", "float", None, allow_none=True, label="West edge (x)", help="Empty = keep the grid's own edge."),
        Param("x_max", "float", None, allow_none=True, label="East edge (x)", help="Empty = keep the grid's own edge."),
        Param("y_min", "float", None, allow_none=True, label="South edge (y)", help="Empty = keep the grid's own edge."),
        Param("y_max", "float", None, allow_none=True, label="North edge (y)", help="Empty = keep the grid's own edge."),
    ),
    description="""
Keeps the nodes inside a rectangle and leaves the rest out, for example to invert
one anomaly of a large survey. The values are copied, not interpolated: every node
keeps its position and its value.
""",
)
def _window(*, ctx, grid, x_min, x_max, y_min, y_max):
    x0, x1, y0, y1 = grid.extent
    u = _len_unit(grid.meta)
    lo_x, hi_x = (x0 if x_min is None else x_min), (x1 if x_max is None else x_max)
    lo_y, hi_y = (y0 if y_min is None else y_min), (y1 if y_max is None else y_max)
    if lo_x >= hi_x or lo_y >= hi_y:
        raise ParameterError("The west edge must be smaller than the east edge, and the south edge smaller than the "
                             "north edge.")
    tol_x, tol_y = 1e-3 * grid.dx, 1e-3 * grid.dy  # an edge typed on a node (rounded) keeps that node
    j = np.flatnonzero((grid.x >= lo_x - tol_x) & (grid.x <= hi_x + tol_x))
    i = np.flatnonzero((grid.y >= lo_y - tol_y) & (grid.y <= hi_y + tol_y))
    if j.size < 2 or i.size < 2:
        raise PreconditionError(f"The rectangle holds fewer than 2 x 2 nodes of the grid, which runs from x {x0:.10g} to "
                                f"{x1:.10g} and from y {y0:.10g} to {y1:.10g} {u}.")
    if lo_x < x0 - grid.dx or hi_x > x1 + grid.dx or lo_y < y0 - grid.dy or hi_y > y1 + grid.dy:
        ctx.warn("The rectangle reaches beyond the grid; the part outside it has no data and was left out.")
    v = grid.values[i[0]:i[-1] + 1, j[0]:j[-1] + 1]
    valid = float(np.isfinite(v).mean())
    if valid == 0:
        raise PreconditionError("The rectangle holds only nodes without data.")
    meta = grid.meta.derived(name=f"{grid.name} | window", provenance=ctx.provenance)
    out = GridDataset(v, grid.x[j[0]], grid.y[i[0]], grid.dx, grid.dy, meta)
    return OperationOutput([out], report={"nx": out.nx, "ny": out.ny, "extent": [float(e) for e in out.extent],
                                          "valid_fraction": valid,
                                          "kept_fraction": out.values.size / grid.values.size})


# =============================================================================
# Transforms
# =============================================================================


def _deriv_unit(grid, order=1):
    lu = _len_unit(grid.meta)
    return f"{grid.meta.field_unit}/{lu}" if order == 1 else f"{grid.meta.field_unit}/{lu}^{order}"


def _check_derivative_input(grid, ctx):
    _require_cartesian(grid, ctx)
    if grid.meta.field_kind == FieldKind.TOTAL_FIELD:
        ctx.warn("Input is an absolute total field; its derivatives include the (small) main-field gradient.")


HMETHOD = Param("method", "choice", "fd", choices=("fd", "fft"),
                help="Horizontal derivatives: finite differences (robust at edges) or FFT.")


@operation("transforms.derivative_x", title="Horizontal derivative ∂/∂x (east)", category="Transforms",
           inputs=(GRID,), params=(HMETHOD,) + FFT_PARAMS, references=("Blakely1995",),
           description="First derivative towards east.")
def _dx(*, ctx, grid, method, **p):
    from magsurvey.transforms.derivatives import derivative_x
    _check_derivative_input(grid, ctx)
    out, diag = derivative_x(grid.values, grid.dx, grid.dy, method, **(_fft_kw(p) if method == "fft" else {}))
    return OperationOutput([_grid_out(grid, out, ctx, suffix="dx", quantity="derivative towards east",
                                      unit=_deriv_unit(grid))], report=diag)


@operation("transforms.derivative_y", title="Horizontal derivative ∂/∂y (north)", category="Transforms",
           inputs=(GRID,), params=(HMETHOD,) + FFT_PARAMS, references=("Blakely1995",),
           description="First derivative towards north.")
def _dy(*, ctx, grid, method, **p):
    from magsurvey.transforms.derivatives import derivative_y
    _check_derivative_input(grid, ctx)
    out, diag = derivative_y(grid.values, grid.dx, grid.dy, method, **(_fft_kw(p) if method == "fft" else {}))
    return OperationOutput([_grid_out(grid, out, ctx, suffix="dy", quantity="derivative towards north",
                                      unit=_deriv_unit(grid))], report=diag)


@operation("transforms.vertical_derivative", title="Vertical derivative (nth order)", category="Transforms",
           inputs=(GRID,), params=(Param("order", "int", 1, minimum=1, maximum=4),) + FFT_PARAMS,
           references=("Blakely1995",),
           description="""
Derivative with respect to depth (z positive down; positive over positive
anomalies), computed in the wavenumber domain with operator |k|^n (valid because
the field is harmonic above its sources). Amplifies short wavelengths and noise.
""")
def _vd(*, ctx, grid, order, **p):
    from magsurvey.transforms.derivatives import derivative_z
    _check_derivative_input(grid, ctx)
    out, diag = derivative_z(grid.values, grid.dx, grid.dy, order, **_fft_kw(p))
    _warn_fft(diag, ctx)
    if order >= 2:
        ctx.warn("Second and higher vertical derivatives strongly amplify noise; consider upward continuation first.")
    return OperationOutput([_grid_out(grid, out, ctx, suffix=f"{order}VD", quantity=f"vertical derivative order {order}",
                                      unit=_deriv_unit(grid, order))], report=diag)


@operation("transforms.total_horizontal_derivative", title="Total horizontal derivative (THD)", category="Transforms",
           inputs=(GRID,), params=(HMETHOD,) + FFT_PARAMS, references=("CordellGrauch1985", "BlakelySimpson1986"),
           description="sqrt((∂T/∂x)² + (∂T/∂y)²). Maxima over steep source boundaries (exactly for RTP data and "
                       "vertical contacts).")
def _thd(*, ctx, grid, method, **p):
    from magsurvey.transforms.derivatives import total_horizontal_derivative
    _check_derivative_input(grid, ctx)
    out, diag = total_horizontal_derivative(grid.values, grid.dx, grid.dy, method,
                                            **(_fft_kw(p) if method == "fft" else {}))
    return OperationOutput([_grid_out(grid, out, ctx, suffix="THD", quantity="total horizontal derivative",
                                      unit=_deriv_unit(grid))], report=diag)


def _enh(name, title, func_name, suffix, quantity, unit_fn, description, refs):
    @operation(name, title=title, category="Enhancement", inputs=(GRID,), params=(HMETHOD,) + FFT_PARAMS,
               description=description, references=refs)
    def _f(*, ctx, grid, method, **p):
        from magsurvey.transforms import enhancement
        _check_derivative_input(grid, ctx)
        out, diag = getattr(enhancement, func_name)(grid.values, grid.dx, grid.dy, method, **_fft_kw(p))
        _warn_fft(diag, ctx)
        if func_name in ("tilt_derivative", "tilt_horizontal_derivative", "theta_map") and \
                "continuation_height" not in grid.meta.extra:
            ctx.warn("Amplitude-normalised enhancements amplify noise in low-gradient areas; consider upward "
                     "continuation (about one line spacing) before this transform.")
        return OperationOutput([_grid_out(grid, out, ctx, suffix=suffix, quantity=quantity, unit=unit_fn(grid))],
                               report=diag)
    return _f


_enh("enhancement.analytic_signal", "Analytic signal amplitude", "analytic_signal", "AS",
     "analytic signal amplitude (total gradient)", _deriv_unit,
     "sqrt(Tx² + Ty² + Tz²). Maxima over contacts/bodies; largely insensitive to magnetisation direction "
     "(exactly for 2-D sources). Useful at low latitudes and with remanence.",
     ("Nabighian1972", "Roest1992", "MacLeod1993"))
_enh("enhancement.tilt_derivative", "Tilt derivative (tilt angle)", "tilt_derivative", "tilt",
     "tilt angle", lambda g: "deg",
     "atan(Tz / THD) in degrees (±90). Equalises weak and strong anomalies; the zero contour approximates "
     "vertical contacts on RTP data. Because it normalises by the gradient, it also AMPLIFIES NOISE and gridding "
     "texture in quiet, low-gradient areas: apply a mild upward continuation (about one line spacing) first.",
     ("MillerSingh1994", "Salem2007"))
_enh("enhancement.tilt_thd", "Horizontal derivative of tilt", "tilt_horizontal_derivative", "THD tilt",
     "total horizontal derivative of tilt angle", lambda g: f"rad/{_len_unit(g.meta)}",
     "Total horizontal derivative of the tilt angle: amplitude-independent edge detector.", ("Verduzco2004",))
_enh("enhancement.theta_map", "Theta map (cos θ)", "theta_map", "theta",
     "theta map cos(theta) = THD/AS", lambda g: "dimensionless",
     "cos θ = THD / analytic signal amplitude; maxima over edges, range 0–1.", ("Wijns2005",))


@operation("transforms.upward_continuation", title="Upward continuation", category="Transforms",
           inputs=(GRID,), params=(Param("height", "float", 100.0, minimum=0.0, help="Continuation height (grid units)."),)
           + FFT_PARAMS, references=("Blakely1995",),
           description="Field as it would be measured `height` higher: stable low-pass filter exp(−|k|h). "
                       "Suppresses shallow sources and noise.")
def _uc(*, ctx, grid, height, **p):
    from magsurvey.transforms.continuation import upward_continuation
    _require_cartesian(grid, ctx)
    if height <= 0:
        raise ParameterError("height must be > 0")
    out, diag = upward_continuation(grid.values, grid.dx, grid.dy, height, **_fft_kw(p))
    _warn_fft(diag, ctx)
    _warn_scale(grid, ctx, height=height)
    kind = grid.meta.field_kind if grid.meta.field_kind != FieldKind.UNKNOWN else FieldKind.DERIVED
    return OperationOutput([_grid_out(grid, out, ctx, suffix=f"UC {height:g}", kind=kind,
                                      quantity=f"{grid.meta.quantity or grid.meta.field_kind.value} upward-continued {height:g}",
                                      unit=grid.meta.field_unit, extra={"continuation_height": height})], report=diag)


@operation("transforms.downward_continuation", title="Downward continuation (stabilised)", category="Transforms",
           inputs=(GRID,), params=(
               Param("depth", "float", 10.0, minimum=0.0, help="Continuation distance downward (grid units)."),
               Param("cutoff_wavelength", "float", None, help="Stabilising Butterworth low-pass cut-off wavelength (required)."),
               Param("order", "int", 4, minimum=1, maximum=16)) + FFT_PARAMS,
           references=("Blakely1995",),
           description="""
ILL-POSED: amplifies wavelength λ by exp(2π·depth/λ). Implemented only with a
mandatory low-pass stabiliser; the maximum gain is reported. Never continue below
the shallowest sources.
""")
def _dc(*, ctx, grid, depth, cutoff_wavelength, order, **p):
    from magsurvey.transforms.continuation import downward_continuation
    _require_cartesian(grid, ctx)
    out, diag = downward_continuation(grid.values, grid.dx, grid.dy, depth, cutoff_wavelength, order, **_fft_kw(p))
    _warn_fft(diag, ctx)
    _warn_scale(grid, ctx, wavelength=cutoff_wavelength, what="stabilising cut-off wavelength")
    g = diag["max_gain"]
    ctx.warn(f"Downward continuation is unstable; maximum filter gain used = {g:.3g}: noise of 0.1 nT at the most "
             f"amplified wavelengths can become ~{0.1 * g:.3g} nT. Increase the cut-off wavelength if the result "
             "shows short-wavelength ripple.")
    return OperationOutput([_grid_out(grid, out, ctx, suffix=f"DC {depth:g}", kind=grid.meta.field_kind,
                                      quantity=f"{grid.meta.quantity} downward-continued {depth:g}",
                                      unit=grid.meta.field_unit)], report=diag)


RTP_PARAMS = (
    Param("inclination", "float", None, minimum=-90, maximum=90, unit="deg", help="Inclination of the main field."),
    Param("declination", "float", None, minimum=-180, maximum=360, unit="deg", help="Declination of the main field."),
    Param("mag_inclination", "float", None, allow_none=True, minimum=-90, maximum=90, unit="deg",
          help="Magnetisation inclination (empty = induced, equal to the field)."),
    Param("mag_declination", "float", None, allow_none=True, minimum=-180, maximum=360, unit="deg",
          help="Magnetisation declination (empty = induced)."),
)


@operation("transforms.reduce_to_pole", title="Reduction to the pole (RTP)", category="Transforms",
           inputs=(GRID,), params=RTP_PARAMS + (
               Param("pseudo_inclination", "float", None, allow_none=True, minimum=0, maximum=90, unit="deg",
                     help="Low-latitude stabilisation: amplitude computed with this inclination (|Ia| ≥ |I|)."),
               Param("low_latitude_threshold", "float", 15.0, minimum=0, maximum=90, unit="deg",
                     help="Warn below this |inclination|."),
           ) + FFT_PARAMS,
           references=("Baranov1957", "BaranovNaudy1964", "Blakely1995", "MacLeod1993", "Li2008"),
           description="""
Transforms a total-field anomaly to what would be observed at the magnetic pole
(vertical field and magnetisation), centring anomalies over sources. Assumes the
magnetisation direction is known (induced by default). Unstable at low
inclination: gain up to 1/(sin I_f sin I_m). Remanence distorts the result.
""")
def _rtp(*, ctx, grid, inclination, declination, mag_inclination, mag_declination, pseudo_inclination,
         low_latitude_threshold, **p):
    from magsurvey.transforms.reduction import max_rtp_gain, reduce_to_pole
    _require_cartesian(grid, ctx)
    _require_anomaly(grid, "Reduction to the pole")
    mi = inclination if mag_inclination is None else mag_inclination
    if min(abs(inclination), abs(mi)) < low_latitude_threshold:
        ctx.warn(f"Low inclination ({inclination:.1f}°): RTP gain up to {max_rtp_gain(inclination, mi):.3g}; expect "
                 "north-south artefacts. Consider pseudo_inclination, RTE, or the analytic signal.")
    if mag_inclination is not None or mag_declination is not None:
        ctx.warn("Non-induced magnetisation direction specified: the result depends on this assumption.")
    out, diag = reduce_to_pole(grid.values, grid.dx, grid.dy, inclination=inclination, declination=declination,
                               mag_inclination=mag_inclination, mag_declination=mag_declination,
                               pseudo_inclination=pseudo_inclination, **_fft_kw(p))
    _warn_fft(diag, ctx)
    if pseudo_inclination is not None:
        ctx.warn(f"Pseudo-inclination {pseudo_inclination}° used: amplitudes of north-south features are approximate.")
    return OperationOutput([_grid_out(grid, out, ctx, suffix="RTP", kind=grid.meta.field_kind,
                                      quantity=f"{grid.meta.quantity or 'anomaly'} reduced to pole",
                                      unit=grid.meta.field_unit,
                                      extra={"rtp": {"I": inclination, "D": declination, "mag_I": mi,
                                                     "pseudo_I": pseudo_inclination}})], report=diag)


@operation("transforms.reduce_to_equator", title="Reduction to the equator (RTE)", category="Transforms",
           inputs=(GRID,), params=RTP_PARAMS + FFT_PARAMS, references=("Blakely1995", "MacLeod1993"),
           description="""
Transforms a total-field anomaly to horizontal field and magnetisation with the
same declinations. Stable at low latitudes (unlike RTP). Note that at the equator
induced anomalies of compact bodies are negative lows flanked by weaker highs.
""")
def _rte(*, ctx, grid, inclination, declination, mag_inclination, mag_declination, **p):
    from magsurvey.transforms.reduction import reduce_to_equator
    _require_cartesian(grid, ctx)
    _require_anomaly(grid, "Reduction to the equator")
    out, diag = reduce_to_equator(grid.values, grid.dx, grid.dy, inclination=inclination, declination=declination,
                                  mag_inclination=mag_inclination, mag_declination=mag_declination, **_fft_kw(p))
    _warn_fft(diag, ctx)
    return OperationOutput([_grid_out(grid, out, ctx, suffix="RTE", kind=grid.meta.field_kind,
                                      quantity=f"{grid.meta.quantity or 'anomaly'} reduced to equator",
                                      unit=grid.meta.field_unit)], report=diag)


# ---- filters --------------------------------------------------------------------

@operation("filters.lowpass", title="Low-pass filter", category="Filters", inputs=(GRID,), params=(
    Param("cutoff_wavelength", "float", None, minimum=0.0, help="Wavelengths shorter than this are attenuated."),
    Param("kind", "choice", "butterworth", choices=("butterworth", "gaussian")),
    Param("order", "int", 4, minimum=1, maximum=16, help="Butterworth order (sharper, more ringing)."),
) + FFT_PARAMS, references=("Blakely1995",), description="Attenuates short wavelengths (shallow sources, noise).")
def _lp(*, ctx, grid, cutoff_wavelength, kind, order, **p):
    from magsurvey.transforms.filters import lowpass
    _require_cartesian(grid, ctx)
    out, diag = lowpass(grid.values, grid.dx, grid.dy, cutoff_wavelength, order, kind, **_fft_kw(p))
    _warn_fft(diag, ctx)
    _warn_scale(grid, ctx, wavelength=cutoff_wavelength)
    return OperationOutput([_grid_out(grid, out, ctx, suffix=f"LP {cutoff_wavelength:g}", kind=grid.meta.field_kind,
                                      quantity=f"{grid.meta.quantity} low-pass {cutoff_wavelength:g}",
                                      unit=grid.meta.field_unit)], report=diag)


@operation("filters.highpass", title="High-pass filter", category="Filters", inputs=(GRID,), params=(
    Param("cutoff_wavelength", "float", None, minimum=0.0, help="Wavelengths longer than this are attenuated."),
    Param("kind", "choice", "butterworth", choices=("butterworth", "gaussian")),
    Param("order", "int", 4, minimum=1, maximum=16),
) + FFT_PARAMS, references=("Blakely1995",), description="Attenuates long wavelengths (regional field).")
def _hp(*, ctx, grid, cutoff_wavelength, kind, order, **p):
    from magsurvey.transforms.filters import highpass
    _require_cartesian(grid, ctx)
    out, diag = highpass(grid.values, grid.dx, grid.dy, cutoff_wavelength, order, kind, **_fft_kw(p))
    _warn_fft(diag, ctx)
    _warn_scale(grid, ctx, wavelength=cutoff_wavelength)
    return OperationOutput([_grid_out(grid, out, ctx, suffix=f"HP {cutoff_wavelength:g}", kind=FieldKind.RESIDUAL,
                                      quantity=f"high-pass {cutoff_wavelength:g} of {grid.meta.quantity}",
                                      unit=grid.meta.field_unit)], report=diag)


@operation("filters.bandpass", title="Band-pass filter", category="Filters", inputs=(GRID,), params=(
    Param("short_wavelength", "float", None, minimum=0.0), Param("long_wavelength", "float", None, minimum=0.0),
    Param("order", "int", 4, minimum=1, maximum=16)) + FFT_PARAMS, references=("Blakely1995",),
    description="Keeps wavelengths between the short and long cut-offs (Butterworth).")
def _bp(*, ctx, grid, short_wavelength, long_wavelength, order, **p):
    from magsurvey.transforms.filters import bandpass
    _require_cartesian(grid, ctx)
    out, diag = bandpass(grid.values, grid.dx, grid.dy, short_wavelength, long_wavelength, order, **_fft_kw(p))
    _warn_fft(diag, ctx)
    _warn_scale(grid, ctx, wavelength=short_wavelength, what="short cut-off wavelength")
    _warn_scale(grid, ctx, wavelength=long_wavelength, what="long cut-off wavelength")
    return OperationOutput([_grid_out(grid, out, ctx, suffix=f"BP {short_wavelength:g}-{long_wavelength:g}",
                                      kind=FieldKind.RESIDUAL, quantity="band-pass filtered field",
                                      unit=grid.meta.field_unit)], report=diag)


@operation("filters.directional", title="Directional (cosine) filter", category="Filters", inputs=(GRID,), params=(
    Param("strike", "float", 0.0, minimum=0.0, maximum=180.0, unit="deg", help="Azimuth of features to remove."),
    Param("exponent", "float", 2.0, minimum=0.5, maximum=64.0, help="Larger → narrower angular rejection."),
) + FFT_PARAMS, references=("Blakely1995",),
    description="Removes features striking along the given azimuth (e.g. line-parallel noise); real geology with "
                "that strike is removed too.")
def _dirf(*, ctx, grid, strike, exponent, **p):
    from magsurvey.transforms.filters import directional_filter
    _require_cartesian(grid, ctx)
    out, diag = directional_filter(grid.values, grid.dx, grid.dy, strike, exponent, **_fft_kw(p))
    _warn_fft(diag, ctx)
    ctx.warn(f"All features striking near {strike:g}° are attenuated, including geological ones.")
    return OperationOutput([_grid_out(grid, out, ctx, suffix=f"dir {strike:g}", kind=grid.meta.field_kind,
                                      quantity=f"{grid.meta.quantity} directionally filtered",
                                      unit=grid.meta.field_unit)], report=diag)


# ---- regional / residual -----------------------------------------------------------

def _separation_outputs(grid, regional, ctx, label, report):
    resid = grid.values - regional
    r = _grid_out(grid, regional, ctx, suffix=f"regional ({label})", kind=FieldKind.REGIONAL,
                  quantity=f"regional field ({label})", unit=grid.meta.field_unit)
    s = _grid_out(grid, resid, ctx, suffix=f"residual ({label})", kind=FieldKind.RESIDUAL,
                  quantity=f"residual field ({label})", unit=grid.meta.field_unit)
    return OperationOutput([s, r], report=report)


@operation("separation.polynomial", title="Regional–residual: polynomial", category="Regional–residual",
           inputs=(GRID,), params=(Param("degree", "int", 1, minimum=0, maximum=6),
                                   Param("robust", "bool", True, help="Bisquare-weighted fit that follows the background.")),
           references=("BeatonTukey1974",),
           description="Regional = least-squares polynomial surface; residual = field − regional. Outputs residual "
                       "and regional grids. The choice of degree is subjective.")
def _sep_poly(*, ctx, grid, degree, robust):
    from magsurvey.transforms.regional import polynomial_surface
    reg, info = polynomial_surface(grid.values, grid.dx, grid.dy, degree, robust)
    return _separation_outputs(grid, reg, ctx, f"poly {degree}", info)


@operation("separation.upward_continuation", title="Regional–residual: upward continuation",
           category="Regional–residual", inputs=(GRID,),
           params=(Param("height", "float", 500.0, minimum=0.0, help="Continuation height for the regional."),) + FFT_PARAMS,
           references=("Blakely1995",),
           description="Regional = field upward-continued by `height` (physically meaningful smoothing); "
                       "residual = field − regional.")
def _sep_uc(*, ctx, grid, height, **p):
    from magsurvey.transforms.continuation import upward_continuation
    _require_cartesian(grid, ctx)
    reg, diag = upward_continuation(grid.values, grid.dx, grid.dy, height, **_fft_kw(p))
    _warn_fft(diag, ctx)
    _warn_scale(grid, ctx, height=height)
    return _separation_outputs(grid, reg, ctx, f"UC {height:g}", diag)


@operation("separation.wavelength", title="Regional–residual: wavelength filter", category="Regional–residual",
           inputs=(GRID,), params=(Param("cutoff_wavelength", "float", None, minimum=0.0),
                                   Param("order", "int", 4, minimum=1, maximum=16)) + FFT_PARAMS,
           references=("SpectorGrant1970", "Blakely1995"),
           description="Regional = Butterworth low-pass at the cut-off; residual = field − regional. Choose the cut-off "
                       "from a break in slope of the radially averaged power spectrum.")
def _sep_wl(*, ctx, grid, cutoff_wavelength, order, **p):
    from magsurvey.transforms.filters import lowpass
    _require_cartesian(grid, ctx)
    reg, diag = lowpass(grid.values, grid.dx, grid.dy, cutoff_wavelength, order, "butterworth", **_fft_kw(p))
    _warn_fft(diag, ctx)
    _warn_scale(grid, ctx, wavelength=cutoff_wavelength)
    return _separation_outputs(grid, reg, ctx, f"LP {cutoff_wavelength:g}", diag)


# =============================================================================
# Analysis
# =============================================================================


@operation("analysis.power_spectrum", title="Radially averaged power spectrum", category="Analysis", inputs=(GRID,),
           params=(Param("fit_k_min", "float", None, allow_none=True, minimum=0.0, help="Lower wavenumber of depth fit (rad/unit)."),
                   Param("fit_k_max", "float", None, allow_none=True, minimum=0.0, help="Upper wavenumber of depth fit (rad/unit).")),
           references=("SpectorGrant1970",),
           description="Radially averaged power spectrum (for choosing filter cut-offs); optional ensemble depth "
                       "estimate h = −slope/2 of ln P(k) over a chosen band. Produces no grid.")
def _raps(*, ctx, grid, fit_k_min, fit_k_max):
    from magsurvey.transforms.spectrum import radial_power_spectrum, spectral_depth
    _require_cartesian(grid, ctx)
    s = radial_power_spectrum(grid.values, grid.dx, grid.dy)
    rep = {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in s.items()}
    if fit_k_min is not None and fit_k_max is not None:
        rep["depth_fit"] = spectral_depth(s["k"], s["log_power"], fit_k_min, fit_k_max)
        ctx.warn("Spectral depths are statistical ensemble estimates (typically uncertain by tens of percent), "
                 "measured from the observation level.")
    return OperationOutput([], report=rep)


@operation("analysis.grid_difference", title="Difference of two grids (A − B)", category="Analysis",
           inputs=(InputSlot("a", "grid", "Grid A"), InputSlot("b", "grid", "Grid B")), params=(),
           description="Node-by-node difference, e.g. to compare gridding methods or processing choices. Grids must "
                       "share geometry.")
def _gdiff(*, ctx, a, b):
    if a.values.shape != b.values.shape or not np.allclose([a.x0, a.y0, a.dx, a.dy], [b.x0, b.y0, b.dx, b.dy]):
        raise PreconditionError("Grids must have identical geometry (origin, spacing, size).")
    if a.meta.field_unit != b.meta.field_unit:
        ctx.warn(f"Units differ: '{a.meta.field_unit}' vs '{b.meta.field_unit}'.")
    d = a.values - b.values
    out = _grid_out(a, d, ctx, suffix=f"minus {b.name}", quantity=f"difference ({a.meta.quantity}) − ({b.meta.quantity})",
                    unit=a.meta.field_unit)
    ok = np.isfinite(d)
    return OperationOutput([out], report={"rms": float(np.sqrt(np.mean(d[ok] ** 2))) if ok.any() else None,
                                          "max_abs": float(np.max(np.abs(d[ok]))) if ok.any() else None})


@operation("analysis.profile", title="Extract profile from grid", category="Analysis", inputs=(GRID,), params=(
    Param("x1", "float", None), Param("y1", "float", None), Param("x2", "float", None), Param("y2", "float", None),
    Param("n_points", "int", 200, minimum=2, maximum=100000)),
    description="Samples the grid (bilinear interpolation) along a straight line; output is a point dataset with "
                "a 'distance' column.")
def _profile(*, ctx, grid, x1, y1, x2, y2, n_points):
    t = np.linspace(0, 1, n_points)
    xs, ys = x1 + t * (x2 - x1), y1 + t * (y2 - y1)
    vals = grid.sample(xs, ys)
    df = pd.DataFrame({"x": xs, "y": ys, "distance": t * np.hypot(x2 - x1, y2 - y1), "value": vals})
    out = _points_dataset(df, grid, ctx, name=f"{grid.name} | profile", field_col="value",
                          quantity=grid.meta.quantity, unit=grid.meta.field_unit, kind=grid.meta.field_kind)
    return OperationOutput([out], report={"length": float(np.hypot(x2 - x1, y2 - y1)),
                                          "samples_outside_or_nodata": int(np.isnan(vals).sum())})


@operation("analysis.sample_grid", title="Sample grid at survey points", category="Analysis",
           inputs=(SURVEY, GRID), params=(Param("column_name", "str", "grid_value"),),
           description="Adds a column with the grid value (bilinear) at each survey point, e.g. to compare gridded "
                       "and observed values. Reports the difference (grid minus reading), and separately on the tie "
                       "lines: if the grid was made without them, that is the grid's real error.")
def _sample(*, ctx, survey, grid, column_name):
    x, y = survey.xy()
    df = survey.data.copy()
    df[column_name] = grid.sample(x, y)
    out = survey.derive(data=df, name=f"{survey.name} | sampled", provenance=ctx.provenance)
    report = {"nan_samples": int(np.isnan(df[column_name]).sum())}
    if survey.roles.field and survey.meta.field_unit == grid.meta.field_unit:
        d = df[column_name].to_numpy(float) - survey.field_values()
        ok = np.isfinite(d) & np.isfinite(x) & np.isfinite(y)
        if ok.any():
            report.update(_differences(d[ok], "difference"))
            if survey.has("line_type"):
                ties = tie_mask(survey.column("line_type"))
            else:
                ties = _ties_by_direction(x, y, survey.line_ids(), ok)[0] if survey.has("line") else np.zeros_like(ok)
            if (ties & ok).any():
                report.update(_differences(d[ties & ok], "tie_line_difference"))
                report["tie_line_readings"] = int((ties & ok).sum())
    return OperationOutput([out], report=report)


def _differences(d, name: str) -> dict:
    return {f"{name}_rms": float(np.sqrt(np.mean(d**2))), f"{name}_median_abs": float(np.median(np.abs(d))),
            f"{name}_largest": float(np.abs(d).max())}


# =============================================================================
# Interpretation
# =============================================================================


@operation("interpretation.euler", title="Euler deconvolution", category="Interpretation", inputs=(GRID,), params=(
    Param("structural_index", "float", 1.0, minimum=0.0, maximum=3.0,
          help="0 contact, 1 dyke/sill edge, 2 pipe/cylinder, 3 sphere/dipole (total-field data)."),
    Param("window", "int", 10, minimum=3, maximum=200, help="Window size (cells)."),
    Param("observation_height", "float", 0.0, help="Sensor height above datum (grid units); depths are reported below datum."),
    Param("max_depth_error", "float", 0.15, minimum=0.01, maximum=1.0, help="Maximum relative depth uncertainty to accept."),
) + FFT_PARAMS, references=("Reid1990", "Thompson1982"),
    description="""
Least-squares solution of Euler's homogeneity equation in moving windows for
source position and depth under an assumed structural index. Solutions are
ESTIMATES: depth scales with the assumed index; scattered solutions are usually noise.
""")
def _euler(*, ctx, grid, structural_index, window, observation_height, max_depth_error, **p):
    from magsurvey.interpretation.euler import euler_deconvolution
    _require_cartesian(grid, ctx)
    if grid.meta.field_kind not in ANOMALY_LIKE:
        ctx.warn("Euler deconvolution is normally applied to a total-field anomaly; check the input.")
    df, info = euler_deconvolution(grid.values, grid.x0, grid.y0, grid.dx, grid.dy, structural_index=structural_index,
                                   window=window, observation_height=observation_height,
                                   max_depth_error=max_depth_error, **_fft_kw(p))
    acc = df[df["accepted"]] if len(df) else df
    if len(acc) == 0:
        ctx.warn("No Euler solutions met the acceptance criteria.")
    ctx.warn(f"Depths assume structural index {structural_index:g}; a different index gives different depths.")
    out = _points_dataset(acc.reset_index(drop=True) if len(acc) else pd.DataFrame(
        columns=["x", "y", "depth_below_datum"]), grid, ctx, name=f"{grid.name} | Euler SI={structural_index:g}",
        field_col="depth_below_datum", quantity=f"Euler depth estimate (SI {structural_index:g})",
        unit=_len_unit(grid.meta))
    return OperationOutput([out], report=info, tables={"all_solutions": df})


@operation("interpretation.edges", title="Edge detection (THD maxima)", category="Interpretation", inputs=(GRID,), params=(
    Param("compute_thd", "bool", True, help="Compute the THD of the input first (untick if the input already is a THD grid)."),
    Param("min_directions", "int", 2, minimum=1, maximum=4, help="Directions (of 4) in which the node must be a maximum."),
    Param("min_value_percentile", "float", 50.0, minimum=0.0, maximum=100.0, help="Ignore maxima below this percentile."),
), references=("BlakelySimpson1986", "CordellGrauch1985"),
    description="""
Locates ridges of the total horizontal derivative (Blakely & Simpson, 1986). On
RTP data these approximate the edges of steep-sided sources. They are mathematical
features; calling them faults or contacts is a geological interpretation.
""")
def _edges(*, ctx, grid, compute_thd, min_directions, min_value_percentile):
    from magsurvey.interpretation.edges import gradient_maxima
    from magsurvey.transforms.derivatives import total_horizontal_derivative
    _require_cartesian(grid, ctx)
    g = total_horizontal_derivative(grid.values, grid.dx, grid.dy, "fd")[0] if compute_thd else np.asarray(grid.values)
    thr = float(np.nanpercentile(g, min_value_percentile))
    df = gradient_maxima(g, grid.x0, grid.y0, grid.dx, grid.dy, min_directions=min_directions, min_value=thr)
    if grid.meta.field_kind in ANOMALY_LIKE and "rtp" not in grid.meta.extra:
        ctx.warn("Input does not appear to be reduced to the pole: THD maxima will be offset from source edges.")
    out = _points_dataset(df, grid, ctx, name=f"{grid.name} | THD maxima", field_col="value",
                          quantity="THD maximum amplitude", unit=_deriv_unit(grid) if compute_thd else grid.meta.field_unit)
    return OperationOutput([out], report={"maxima": int(len(df)), "threshold": thr})


# =============================================================================
# Synthetic modelling
# =============================================================================

DEFAULT_MODEL = json.dumps([
    {"type": "sphere", "east": 700.0, "north": 1300.0, "depth": 120.0, "radius": 40.0,
     "magnetization": {"susceptibility": 0.05}},
    {"type": "dyke", "east": 1300.0, "north": 900.0, "strike": 30.0, "length": 1400.0, "thickness": 25.0,
     "depth_top": 30.0, "depth_extent": 400.0, "dip": 70.0, "magnetization": {"susceptibility": 0.02}},
])

INDUCING_PARAMS = (
    Param("field_intensity", "float", 50000.0, minimum=1000.0, maximum=80000.0, unit="nT"),
    Param("field_inclination", "float", 60.0, minimum=-90.0, maximum=90.0, unit="deg"),
    Param("field_declination", "float", 0.0, minimum=-180.0, maximum=360.0, unit="deg"),
)


def _sources_from_json(model: str):
    from magsurvey.modelling.bodies import source_from_dict
    try:
        items = json.loads(model)
    except json.JSONDecodeError as exc:
        raise ParameterError(f"Model is not valid JSON: {exc}") from exc
    if isinstance(items, dict):
        items = [items]
    return [source_from_dict(d) for d in items]


@operation("modelling.synthetic_survey", title="Synthetic line survey", category="Synthetic modelling", params=(
    Param("model", "text", DEFAULT_MODEL, help="JSON list of sources (sphere, block, dyke, sill, fault_step)."),
) + INDUCING_PARAMS + (
    Param("x_min", "float", 0.0), Param("x_max", "float", 2000.0), Param("y_min", "float", 0.0), Param("y_max", "float", 2000.0),
    Param("line_spacing", "float", 50.0, minimum=0.0), Param("station_spacing", "float", 5.0, minimum=0.0),
    Param("line_direction", "choice", "NS", choices=("NS", "EW")),
    Param("tie_spacing", "float", None, allow_none=True, minimum=0.0),
    Param("height", "float", 1.0, unit="m", help="Sensor height above datum."),
    Param("noise_std", "float", 0.0, minimum=0.0, unit="nT"),
    Param("seed", "int", 0),
    Param("exact_tmi", "bool", False, help="|F+ΔB|−|F| instead of the projection f̂·ΔB."),
), references=("Blakely1995", "Bhattacharyya1964"),
    description="Computes the total-field anomaly of geological source bodies along a regular line survey. The "
                "output is clearly labelled SYNTHETIC.")
def _synth_survey(*, ctx, model, field_intensity, field_inclination, field_declination, x_min, x_max, y_min, y_max,
                  line_spacing, station_spacing, line_direction, tie_spacing, height, noise_std, seed, exact_tmi):
    from magsurvey.modelling.bodies import InducingField
    from magsurvey.modelling.synthetic import SurveyLayout, synthetic_survey
    sources = _sources_from_json(model)
    lay = SurveyLayout(x_min, x_max, y_min, y_max, line_spacing, station_spacing, line_direction, tie_spacing, height)
    ds = synthetic_survey(sources, lay, InducingField(field_intensity, field_inclination, field_declination),
                          noise_std=noise_std, seed=seed, exact=exact_tmi, provenance=ctx.provenance)
    ctx.warn("SYNTHETIC dataset: computed from a forward model, not observed.")
    return OperationOutput([ds], report={"records": ds.n_records, "sources": len(sources)})


@operation("modelling.synthetic_grid", title="Synthetic grid", category="Synthetic modelling", params=(
    Param("model", "text", DEFAULT_MODEL, help="JSON list of sources."),
) + INDUCING_PARAMS + (
    Param("x0", "float", 0.0), Param("y0", "float", 0.0), Param("nx", "int", 201, minimum=2, maximum=4000),
    Param("ny", "int", 201, minimum=2, maximum=4000), Param("cell_size", "float", 10.0, minimum=0.0),
    Param("height", "float", 1.0, unit="m"), Param("exact_tmi", "bool", False),
), references=("Blakely1995", "Bhattacharyya1964"),
    description="Total-field anomaly of source bodies evaluated directly on a regular grid (no gridding error). "
                "Ideal for studying transforms. Labelled SYNTHETIC.")
def _synth_grid(*, ctx, model, field_intensity, field_inclination, field_declination, x0, y0, nx, ny, cell_size,
                height, exact_tmi):
    from magsurvey.modelling.bodies import InducingField
    from magsurvey.modelling.synthetic import synthetic_grid
    g = synthetic_grid(_sources_from_json(model), InducingField(field_intensity, field_inclination, field_declination),
                       x0=x0, y0=y0, nx=nx, ny=ny, dx=cell_size, height=height, exact=exact_tmi,
                       provenance=ctx.provenance)
    ctx.warn("SYNTHETIC grid: computed from a forward model, not observed.")
    return OperationOutput([g], report=g.stats())


from magsurvey import ops_model as _ops_model  # noqa: E402, F401 - registers the modelling operations
