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
    "io.import_table", title="Import table (CSV/TXT/XYZ)", category="Data",
    params=(Param("spec", "text", None, label="Import specification (JSON)",
                  help="Serialized ImportSpec: path, delimiter, header, column roles, CRS, units, field kind, time."),),
    description="""
Reads a delimited text file into a survey dataset. The raw file is not modified;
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
    ds, report = read_table(ImportSpec.from_dict(d))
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
    "io.import_grid", title="Import grid (GeoTIFF/ASCII)", category="Data",
    params=(
        Param("path", "str", None, help="GeoTIFF (.tif), ESRI ASCII (.asc) or Surfer ASCII (.grd) grid."),
        Param("field_kind", "choice", "unknown", choices=FIELD_KINDS, help="What the grid values represent."),
        Param("unit", "str", "nT", help="Unit of the grid values."),
    ),
    description="Reads a single-band raster grid through GDAL (rasterio). Toolkit metadata is restored from "
                "GeoTIFF tags when present.",
)
def _import_grid(*, ctx, path, field_kind, unit):
    from magsurvey.io.grids import read_raster

    g, notes = read_raster(ctx.resolve_path(path), field_kind=field_kind, unit=unit)
    for n in notes:
        ctx.warn(n)
    g = GridDataset(values=g.values, x0=g.x0, y0=g.y0, dx=g.dx, dy=g.dy, meta=replace(g.meta, provenance=ctx.provenance))
    return OperationOutput([g], report={"notes": notes, **g.summary()})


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
the survey and base (questionable at > ~100 km distance, near the equatorial
electrojet, in auroral zones and during storms).
""",
    references=("Luyendyk1997", "Reeves2005"),
)
def _diurnal(*, ctx, survey, base, datum, datum_value, max_gap_s, smoothing_s, confirm_same_clock):
    from magsurvey.corrections.diurnal import diurnal_correction, times_to_seconds

    if Corrections.DIURNAL in survey.meta.corrections:
        raise PreconditionError(f"'{survey.name}' has already been diurnally corrected.")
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
    if Corrections.DIURNAL not in survey.meta.corrections:
        ctx.warn("No diurnal correction recorded for this dataset; the anomaly will contain time variations.")
    lon, lat = _positions_lonlat(survey, ctx)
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


@operation(
    "corrections.tie_line_levelling", title="Tie-line levelling", category="Corrections",
    inputs=(SURVEY,),
    params=(
        Param("method", "choice", "ties_fixed_constant",
              choices=("ties_fixed_constant", "ties_fixed_linear", "network_least_squares")),
        Param("tie_source", "choice", "line_type_column", choices=("line_type_column", "direction"),
              help="Identify tie lines from the line-type column, or by line direction."),
        Param("direction_tolerance", "float", 30.0, minimum=1.0, maximum=45.0, unit="deg"),
    ),
    description="""
Finds crossovers between traverse and tie lines, computes misfits (tie − line)
and removes level differences (constant or linear per line with ties fixed, or a
network least-squares adjustment). The crossover table and before/after misfit
statistics are reported. Relative levels only; absolute level is not recoverable.
""",
    references=("Luyendyk1997", "Yarger1978"),
)
def _tie_levelling(*, ctx, survey, method, tie_source, direction_tolerance):
    from magsurvey.corrections.levelling import level_lines
    from magsurvey.qc.lines import classify_lines

    if not survey.has("line"):
        raise MetadataError("Tie-line levelling needs a line identifier column.")
    x, y = survey.xy()
    lines = survey.line_ids()
    if tie_source == "line_type_column":
        if not survey.has("line_type"):
            raise MetadataError("No line-type column mapped; use tie_source='direction'.")
        lt = pd.Series(survey.column("line_type")).astype(str).str.lower()
        types = {k: ("tie" if v == "tie" else "line") for k, v in zip(lines, lt)}
    else:
        types = classify_lines(x, y, lines, direction_tolerance)
    if not any(v == "tie" for v in types.values()):
        raise PreconditionError("No tie lines identified.")
    lev, xo, table, rep = level_lines(x, y, survey.field_values(), lines, types, method)
    if rep.get("lines_without_crossovers"):
        ctx.warn(f"{len(rep['lines_without_crossovers'])} line(s) have no crossovers and were not levelled.")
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
    ),
    description="""
Interpolates the survey field onto a regular grid with the chosen method, then
BLANKS nodes far from data so that extrapolation is never presented as data.
Minimum curvature (thin-plate with tension) is the usual choice for magnetic data.
""",
    references=("Briggs1974", "SmithWessel1990", "Reeves2005"),
)
def _grid(*, ctx, survey, method, cell_size, blank_distance, margin, aggregate, smoothing, tension,
          idw_power, idw_neighbours):
    from magsurvey.gridding.core import GridSpec, grid_data, suggest_cell_size

    _require_cartesian(survey, ctx)
    x, y = survey.xy()
    v = survey.field_values()
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(v)
    if ok.sum() < 3:
        raise PreconditionError("Fewer than three valid observations.")
    from magsurvey.gridding.lattice import looks_like_grid_export, regular_lattice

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
    meta = survey.meta.derived(name=f"{survey.name} | grid {method}", provenance=ctx.provenance,
                               extra={"gridding": info})
    return OperationOutput([GridDataset(g, spec.x0, spec.y0, spec.dx, spec.dy, meta)], report=info)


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
                       "and observed values.")
def _sample(*, ctx, survey, grid, column_name):
    x, y = survey.xy()
    df = survey.data.copy()
    df[column_name] = grid.sample(x, y)
    out = survey.derive(data=df, name=f"{survey.name} | sampled", provenance=ctx.provenance)
    return OperationOutput([out], report={"nan_samples": int(np.isnan(df[column_name]).sum())})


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
