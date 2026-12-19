"""Next-step guidance: what would sensibly be done next with a dataset, and why.

The rules encode ordinary processing practice (QC before corrections, diurnal
and main-field corrections before gridding, RTP only at mid/high latitudes...).
They read only metadata, column roles and the processing history. They never run
or change anything; the user decides. Every suggestion states its reason, so the
guidance also teaches the processing sequence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from magsurvey.core.dataset import Corrections, FieldKind, GridDataset, SurveyDataset
from magsurvey.workflow import LEARN, STAGES

#: |inclination| below which reduction to the pole is considered unstable
#: (the default ``low_latitude_threshold`` of the RTP operation).
LOW_LATITUDE_DEG = 15.0

PRIORITY_ORDER = {"first": 0, "recommended": 1, "optional": 2}


@dataclass(frozen=True)
class Suggestion:
    """One suggested next step. ``op`` names a registry operation, ``action`` an
    interface action (dialog); ``params`` are visible, editable pre-fills."""

    title: str
    reason: str
    op: str | None = None
    action: str | None = None
    priority: str = "recommended"
    inputs: dict[str, str] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    note: str = ""


# ---------------------------------------------------------------------------- helpers
def _lineage_ids(project, dataset_id: str) -> set[str]:
    ids = {dataset_id}
    for st in project.lineage(dataset_id):
        ids.update(st.inputs.values())
        ids.update(st.outputs)
    return ids


def field_direction(project, dataset_id: str) -> dict[str, Any] | None:
    """Main-field inclination and declination already computed (IGRF-14) for the
    data a dataset was derived from, with a description of where they came from.

    Looks first for an 'IGRF field parameters' step run on any dataset in the
    lineage (survey-centre values), then for the mean values reported by an IGRF
    removal step in the lineage. Returns ``None`` when neither exists.
    """
    ids = _lineage_ids(project, dataset_id)
    history = project.history
    for n in range(len(history) - 1, -1, -1):
        st = history[n]
        if st.operation == "corrections.igrf_parameters" and set(st.inputs.values()) & ids \
                and "inclination_deg" in st.report:
            return {"inclination": float(st.report["inclination_deg"]),
                    "declination": float(st.report["declination_deg"]),
                    "intensity": st.report.get("intensity_nT"),
                    "source": f"IGRF-14 at the survey centre (history step {n + 1})"}
    for n in range(len(history) - 1, -1, -1):
        st = history[n]
        if st.operation == "corrections.igrf_removal" and set(st.outputs) & ids \
                and "mean_inclination_deg" in st.report:
            f = st.report.get("igrf_F_range_nT")
            return {"inclination": float(st.report["mean_inclination_deg"]),
                    "declination": float(st.report["mean_declination_deg"]),
                    "intensity": 0.5 * (float(f[0]) + float(f[1])) if f and None not in f else None,
                    "source": f"mean IGRF-14 over the survey (history step {n + 1})"}
    return None


def _survey_ancestor(project, dataset_id: str) -> str | None:
    """The most recent survey dataset in a grid's lineage (to compute IGRF on)."""
    for st in reversed(project.lineage(dataset_id)):
        for did in st.inputs.values():
            e = project.dataset_entries().get(did)
            if e and e["kind"] == "survey":
                return did
    return None


def _ran_on(project, operation: str, ids: set[str]) -> bool:
    return any(st.operation == operation and set(st.inputs.values()) & ids for st in project.history)


def _looks_like_base_station(ds: SurveyDataset) -> bool:
    """A time series of field readings without (or with nearly constant) positions."""
    if not (ds.has("time") and ds.has("field")):
        return False
    if not (ds.has("x") and ds.has("y")):
        return True
    x, y = ds.xy()
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 2:
        return True
    return float(np.nanmax(x[ok]) - np.nanmin(x[ok]) + np.nanmax(y[ok]) - np.nanmin(y[ok])) < 1e-6


def _base_stations(project, exclude: str) -> list[str]:
    out = []
    for did, e in project.dataset_entries().items():
        if did == exclude or e["kind"] != "survey" or e.get("role") != "import":
            continue
        try:
            ds = project.get(did)
        except Exception:  # noqa: BLE001 - a missing file must not break guidance
            continue
        if isinstance(ds, SurveyDataset) and _looks_like_base_station(ds):
            out.append(did)
    return out


def _lattice(ds: SurveyDataset) -> dict | None:
    if not (ds.has("x") and ds.has("y")) or ds.n_records < 50 or ds.n_records > 3_000_000:
        return None
    from magsurvey.gridding.lattice import looks_like_grid_export, regular_lattice

    x, y = ds.xy()
    lat = regular_lattice(x, y)
    return lat if looks_like_grid_export(lat) else None


# ---------------------------------------------------------------------------- rules
def _survey_suggestions(project, ds: SurveyDataset) -> list[Suggestion]:
    s: list[Suggestion] = []
    m = ds.meta
    kind = m.field_kind
    inp = {"survey": ds.id}
    ids = _lineage_ids(project, ds.id)
    has_xy = ds.has("x") and ds.has("y")
    lonlat_only = not has_xy and ds.has("lon") and ds.has("lat")
    made_by = m.provenance.operation if m.provenance else ""
    if made_by == "modelling.profile_model":
        return [Suggestion("Change the model", "Open it in the Section tab. Try another depth or dip and fit again: what "
                           "else fits as well shows how little the data decide.", op="modelling.profile_model",
                           priority="recommended", inputs=inp),
                Suggestion("Report and export", "Save the section as a figure, or write the processing report.",
                           action="report_html", priority="optional")]
    if made_by == "analysis.profile" and kind in (FieldKind.ANOMALY, FieldKind.RESIDUAL) and m.xy_unit != "degree":
        return [Suggestion("Model this profile", "Draw bodies in a section under the profile and compare their anomaly "
                           "with it. Works best where the profile crosses a long structure at right angles.",
                           op="modelling.profile_model", priority="recommended", inputs=inp)]

    if kind is FieldKind.UNKNOWN:
        s.append(Suggestion("Declare what the values are", "The field kind is 'unknown', so corrections and "
                            "transforms that depend on it are refused.", op="io.declare_metadata",
                            priority="first", inputs={"dataset": ds.id}))
    if has_xy and not m.crs:
        s.append(Suggestion("Declare the coordinate reference system", "No CRS is declared: IGRF removal, "
                            "longitude/latitude grid lines and georeferenced export need one.",
                            op="io.declare_metadata", priority="first", inputs={"dataset": ds.id}))
    if lonlat_only or m.xy_unit == "degree":
        s.append(Suggestion("Project the coordinates to metres", "Positions are in degrees. Gridding, "
                            "derivatives and filters need distances in metres; 'auto_utm' chooses the UTM zone "
                            "of the data centre.", op="io.project_coordinates", priority="first", inputs=inp,
                            params={"target_crs": "auto_utm"}))
    if _looks_like_base_station(ds) and not has_xy:
        s.append(Suggestion("Use as the base station", "This looks like a base-station time series (time and "
                            "field, no positions). Select the survey and run the diurnal correction with this "
                            "dataset as the base.", op="corrections.diurnal", priority="optional",
                            inputs={"base": ds.id}))
        return s

    qc_done = any(c.startswith("qc_") for c in ds.data.columns) or _ran_on(project, "qc.run_checks", ids)
    if not qc_done and has_xy:
        s.append(Suggestion("Check the data quality", "Not yet checked for spikes, gaps, duplicate positions "
                            "and implausible speeds. Checks only add flags.", op="qc.run_checks",
                            priority="recommended", inputs=inp))
    if "qc_any" in ds.data.columns and Corrections.QC_EDIT not in m.corrections:
        n = int(np.asarray(ds.data["qc_any"].fillna(False), bool).sum())
        if n:
            s.append(Suggestion("Review the flagged records", f"{n:,} record(s) are flagged. Inspect them on the "
                                "Profile tab; edit only those you judge to be errors.", op="qc.apply_flags",
                                priority="optional", inputs=inp))

    if kind is FieldKind.TOTAL_FIELD:
        if not any(c in m.corrections for c in Corrections.TIME_VARIATION):
            bases = _base_stations(project, ds.id) if ds.has("time") else []
            if bases:
                s.append(Suggestion("Correct for diurnal variation", "A base-station dataset is in the project; "
                                    "the external field varies during the survey.", op="corrections.diurnal",
                                    priority="recommended", inputs={"survey": ds.id, "base": bases[0]}))
            elif ds.has("time"):
                s.append(Suggestion("Import base-station readings", "Diurnal correction needs base-station "
                                    "readings (time and field) covering the survey period.",
                                    action="import_table", priority="optional"))
        if Corrections.MAIN_FIELD not in m.corrections:
            need = []
            if not (m.crs or ds.has("lon")):
                need.append("a CRS")
            if not ds.has("time"):
                need.append("a survey date (enter it as 'fixed_date')")
            reason = ("The values still contain the main (core) field of about "
                      f"{np.nanmedian(ds.field_values()):,.0f} nT. Removing IGRF-14 gives the total-field anomaly.")
            if need:
                reason += " Needs " + " and ".join(need) + "."
            params = {} if ds.has("time") else {"date_source": "fixed_date"}
            s.append(Suggestion("Remove the main field (IGRF-14)", reason, op="corrections.igrf_removal",
                                priority="recommended", inputs=inp, params=params))

    if kind in (FieldKind.ANOMALY, FieldKind.RESIDUAL, FieldKind.TOTAL_FIELD) and ds.has("line") \
            and Corrections.TIE_LINE_LEVELLING not in m.corrections and has_xy:
        if ds.has("line_type"):
            s.append(Suggestion("Level the lines with the tie lines", "Line and line-type columns are mapped: "
                                "crossover misfits between lines and ties can be removed.",
                                op="corrections.tie_line_levelling", priority="optional", inputs=inp))
        else:
            s.append(Suggestion("Level the lines (if there are tie lines)", "Line numbers are mapped. If the "
                                "survey has tie lines, they can be recognised by direction.",
                                op="corrections.tie_line_levelling", priority="optional", inputs=inp,
                                params={"tie_source": "direction"}))
    if has_xy and not ds.has("line") and ds.n_records < 2_000_000 and _lattice(ds) is None:
        s.append(Suggestion("Identify the survey lines", "No line numbers are mapped. Lines are needed for "
                            "levelling and line profiles (skip this for scattered data).",
                            op="qc.identify_lines", priority="optional", inputs=inp))

    if has_xy and m.xy_unit != "degree":
        lat = _lattice(ds)
        if lat is not None:
            s.append(Suggestion("Grid the points exactly", f"The points lie on a regular {lat['dx']:g} × "
                                f"{lat['dy']:g} lattice ({lat['nx']} × {lat['ny']} nodes): this is a grid "
                                "delivered as points, so place the values on nodes without interpolating.",
                                op="gridding.from_lattice", priority="recommended", inputs=inp))
        else:
            pending = kind is FieldKind.TOTAL_FIELD and Corrections.MAIN_FIELD not in m.corrections
            s.append(Suggestion("Grid the survey", "Grid after the corrections above." if pending else
                                "Interpolate the readings onto a regular grid for maps and transforms; "
                                "minimum curvature is the usual choice.", op="gridding.grid",
                                priority="optional" if pending else "recommended", inputs=inp))
        if kind in (FieldKind.ANOMALY, FieldKind.RESIDUAL) and ds.has("line") and m.field_unit == "nT":
            s.append(Suggestion("Model a line", "Draw bodies in a section under one line and compare their anomaly with "
                                "the readings.", op="modelling.profile_model", priority="optional", inputs=inp))
    return s


def _grid_suggestions(project, g: GridDataset) -> list[Suggestion]:
    s: list[Suggestion] = []
    m = g.meta
    kind = m.field_kind
    inp = {"grid": g.id}
    q = (m.quantity or "").lower()
    if kind is FieldKind.UNKNOWN:
        s.append(Suggestion("Declare what the values are", "The field kind is 'unknown'.", op="io.declare_metadata",
                            priority="first", inputs={"dataset": g.id}))
        return s
    if m.xy_unit == "degree":
        s.append(Suggestion("Re-grid in metres", "This grid is in degrees. Transforms and filters need metres: "
                            "project the source points and grid them again.", priority="first"))
        return s
    if kind is FieldKind.TOTAL_FIELD:
        s.append(Suggestion("Remove a regional trend", "This grid still contains the main field. Remove IGRF from "
                            "the survey points before gridding; over a small area a first-degree polynomial "
                            "regional is a common approximation.", op="separation.polynomial",
                            priority="recommended", inputs=inp, params={"degree": 1}))
        return s
    reduced = "rtp" in m.extra or "reduced to pole" in q or "reduced to equator" in q
    if kind in (FieldKind.ANOMALY, FieldKind.RESIDUAL, FieldKind.REGIONAL) and not reduced:
        fd = field_direction(project, g.id)
        if fd is None:
            src = _survey_ancestor(project, g.id)
            s.append(Suggestion("Get the field direction (I, D)", "Reduction to the pole or equator needs the "
                                "main-field inclination and declination at the survey; IGRF-14 gives them.",
                                op="corrections.igrf_parameters", priority="recommended",
                                inputs={"survey": src} if src else {}))
        else:
            inc, dec = fd["inclination"], fd["declination"]
            pre = {"inclination": round(inc, 2), "declination": round(dec, 2)}
            if abs(inc) < LOW_LATITUDE_DEG:
                s.append(Suggestion("Reduce to the equator", f"Inclination {inc:.1f}° is low: reduction to the "
                                    "pole would be unstable here. RTE is stable.", op="transforms.reduce_to_equator",
                                    priority="recommended", inputs=inp, params=pre, note=f"I and D from {fd['source']}."))
                s.append(Suggestion("Analytic signal", "At low latitude the analytic signal locates sources "
                                    "independently of the magnetisation direction.",
                                    op="enhancement.analytic_signal", priority="recommended", inputs=inp))
            else:
                s.append(Suggestion("Reduce to the pole", f"Inclination {inc:.1f}°: RTP moves anomalies over "
                                    "their sources and makes them symmetric.", op="transforms.reduce_to_pole",
                                    priority="recommended", inputs=inp, params=pre,
                                    note=f"I and D from {fd['source']}."))
        s.append(Suggestion("Estimate depths from the spectrum", "The radially averaged power spectrum gives "
                            "ensemble depths and helps choose filter cut-offs.", op="analysis.power_spectrum",
                            priority="optional", inputs=inp))
        s.append(Suggestion("First vertical derivative", "Sharpens anomalies and separates neighbouring "
                            "sources (amplifies noise).", op="transforms.vertical_derivative",
                            priority="optional", inputs=inp, params={"order": 1}))
        if kind is not FieldKind.REGIONAL and fd is not None:
            s.append(Suggestion("Invert for susceptibility", "A 3-D model of where magnetic rock could lie. Remove the "
                                "regional first, and give the sensor height.", op="modelling.invert_susceptibility",
                                priority="optional", inputs=inp, params={
                                    "field_inclination": round(fd["inclination"], 2),
                                    "field_declination": round(fd["declination"], 2),
                                    **({"field_intensity": round(fd["intensity"])} if fd.get("intensity") else {})},
                                note=f"Main field from {fd['source']}."))
        return s
    if kind in (FieldKind.ANOMALY, FieldKind.RESIDUAL, FieldKind.REGIONAL) and reduced:
        s.append(Suggestion("Tilt derivative", "On reduced data the tilt zero contour approximates vertical "
                            "contacts, and weak anomalies are balanced against strong ones.",
                            op="enhancement.tilt_derivative", priority="recommended", inputs=inp))
        s.append(Suggestion("Edges (THD maxima)", "On reduced data, maxima of the horizontal gradient lie over "
                            "steep source edges.", op="interpretation.edges", priority="recommended", inputs=inp))
        s.append(Suggestion("Euler depth estimates", "Positions and depths for an assumed structural index.",
                            op="interpretation.euler", priority="optional", inputs=inp))
        s.append(Suggestion("First vertical derivative", "Sharpens anomalies.", op="transforms.vertical_derivative",
                            priority="optional", inputs=inp, params={"order": 1}))
        return s
    if kind is FieldKind.MODEL:
        return [Suggestion("Report and export", "Export this layer, or write the processing report.",
                           action="report_html", priority="optional")]
    # derived quantities (derivatives, tilt, analytic signal...)
    s.append(Suggestion("Compare with the input grid", "Use Map ▸ Compare to see the input and this result side "
                        "by side with linked zoom.", action="compare", priority="optional"))
    s.append(Suggestion("Report and export", "Export the map or grid, or write the processing report.",
                        action="report_html", priority="optional"))
    return s


def _volume_suggestions(project, vol) -> list[Suggestion]:
    inputs = vol.meta.provenance.parents if vol.meta.provenance else ()
    made = [i for i, e in project.dataset_entries().items() if e.get("step_id") == vol.meta.provenance.step_id] \
        if vol.meta.provenance else []
    s = [Suggestion("Look at the misfit first", "Select 'model misfit' in the list: it should look like noise. A "
                    "leftover anomaly means that the model does not explain the data there.", priority="first")] if made else []
    s.append(Suggestion("Map one layer", "Extract the layer at a depth as a grid, to compare it with other maps or to "
                        "export it.", op="modelling.depth_slice", priority="optional", inputs={"volume": vol.id},
                        params={"depth": round(float(vol.layer_depths[vol.strongest()[0]]), 1)}))
    prov = vol.meta.provenance
    if inputs and prov.parameters.get("min_susceptibility") == 0 and any("remanence" in w for w in prov.warnings):
        s.insert(len(s) - 1, Suggestion(
            "Allow reversed magnetisation", "The anomaly's lows do not have the size that rock magnetised along today's field "
            "gives. Let susceptibility go below 0 and compare: where it comes out negative, the rock may be magnetised "
            "against the field.", op="modelling.invert_susceptibility", priority="first", inputs={"grid": inputs[0]},
            params={**{k: v for k, v in prov.parameters.items() if v is not None}, "min_susceptibility": -1.0}))
    used = {k: v for k, v in prov.parameters.items() if v is not None} if prov else {}
    error = vol.meta.extra.get("data_error_nT")
    if inputs and error and any("misfit still has a pattern" in w for w in prov.warnings):
        s.insert(len(s) - 1, Suggestion(
            "Use a smaller data error", f"The misfit still holds part of the anomaly: {error:.3g} nT is probably more than "
            "the grid's real error, which makes the model too blurred and too deep. Halve it, and repeat until the "
            "misfit looks like noise.", op="modelling.invert_susceptibility", priority="first", inputs={"grid": inputs[0]},
            params={**used, "noise": float(f"{error / 2:.3g}")}))
    if inputs:
        s.append(Suggestion("Invert again with another data error", "Run it with half and with twice the data error: only "
                            "what appears in every version is worth interpreting.", op="modelling.invert_susceptibility",
                            priority="recommended", inputs={"grid": inputs[0]},
                            params={k: v for k, v in vol.meta.provenance.parameters.items() if v is not None}))
    s.append(Suggestion("Report and export", "Export the model (UBC-GIF, CSV or VTK), or write the processing report.",
                        action="report_html", priority="optional"))
    return s


def suggest_next_steps(project, dataset_id: str | None = None) -> list[Suggestion]:
    """Ordered suggestions for a dataset (or for the project when ``dataset_id`` is None)."""
    if project is None:
        return []
    if dataset_id is None:
        if not project.dataset_entries():
            return [Suggestion("Import a survey table", "Start by importing your readings (CSV, TXT or XYZ); "
                               "column roles are suggested from names, units and values.", action="import_table",
                               priority="first"),
                    Suggestion("Import a grid", "Or import an existing grid (GeoTIFF, ESRI ASCII, Surfer, Geosoft).",
                               action="import_grid", priority="optional")]
        return [Suggestion("Select a dataset", "Choose a dataset in the list to see what to do next.",
                           priority="optional")]
    ds = project.get(dataset_id)
    if ds.kind == "volume":
        rules = _volume_suggestions
    else:
        rules = _grid_suggestions if isinstance(ds, GridDataset) else _survey_suggestions
    out = rules(project, ds)
    return sorted(out, key=lambda x: PRIORITY_ORDER.get(x.priority, 3))


def input_notes(operation: str, ds) -> list[str]:
    """Soft checks shown before an operation runs (the operation itself enforces
    hard preconditions). Empty when nothing looks wrong."""
    notes = []
    learn = LEARN.get(operation)
    kind = ds.meta.field_kind.value
    if learn and learn.expects and kind not in learn.expects:
        want = " or ".join(k.replace("_", " ") for k in learn.expects)
        notes.append(f"Expects {want} values; '{ds.name}' is declared as {kind.replace('_', ' ')}.")
    if operation == "gridding.grid" and kind == "total_field" and Corrections.MAIN_FIELD not in ds.meta.corrections:
        notes.append("These are absolute total-field values: correct them (diurnal, IGRF) before gridding, unless "
                     "this grid is only for checking.")
    if getattr(ds.meta, "xy_unit", "") == "degree" and operation.split(".")[0] in (
            "transforms", "enhancement", "filters", "separation", "interpretation", "gridding"):
        notes.append("Coordinates are in degrees; this operation needs metres (project the coordinates first).")
    return notes


@dataclass(frozen=True)
class StageState:
    key: str
    steps_run: int
    available: bool
    note: str


def stage_states(project) -> dict[str, StageState]:
    """How far the project has progressed through each stage of the chain."""
    entries = project.dataset_entries() if project else {}
    kinds = {e["kind"] for e in entries.values()}
    out = {}
    for st in STAGES:
        ops = set(st.operations)
        if st.key == "import":
            ops |= {"io.import_table", "io.import_grid"}
        n = sum(1 for h in (project.history if project else []) if h.operation in ops)
        available = project is not None and (not st.needs or st.needs in kinds)
        note = "" if available or project is None else f"needs a {st.needs} dataset"
        if st.key == "report":
            available = bool(entries)
            note = "" if available else "import data first"
        out[st.key] = StageState(st.key, n, available, note)
    return out
