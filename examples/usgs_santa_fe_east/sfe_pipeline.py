"""End-to-end processing of the USGS Santa Fe East helicopter survey (OFR 2006-1170) with magsurvey.

Usage:  python sfe_pipeline.py <data dir> <work dir>

<data dir> holds sfelinedata.xyz and sfemag.gxf, unzipped from the USGS downloads
(see README.md). They are read, never modified. The script builds a project in
<work dir>/proj and writes every comparison to <work dir>/results.json.
"""

import json
import os
import platform
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

if len(sys.argv) != 3:
    sys.exit(__doc__)
DATA, OUT = Path(sys.argv[1]), Path(sys.argv[2])
XYZ = DATA / "sfelinedata.xyz"
GXF = DATA / "sfemag.gxf"
for f in (XYZ, GXF):
    if not f.is_file():
        sys.exit(f"{f} not found: unzip the USGS downloads into {DATA} (see README.md).")
OUT.mkdir(parents=True, exist_ok=True)
PROJ = OUT / "proj"
if PROJ.exists():
    if not (PROJ / "project.json").is_file():
        sys.exit(f"{PROJ} exists and is not a magsurvey project: choose another work directory.")
    shutil.rmtree(PROJ)  # the project of an earlier run of this script

from magsurvey import __version__  # noqa: E402
from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, SurveyDataset  # noqa: E402
from magsurvey.core.operations import run_operation  # noqa: E402
from magsurvey.corrections.levelling import find_crossovers  # noqa: E402
from magsurvey.io import ImportSpec  # noqa: E402
from magsurvey.project import Project  # noqa: E402

R: dict = {"toolkit_version": __version__, "machine": {"cpu_count": os.cpu_count(), "processor": platform.processor(),
                                                       "python": platform.python_version()}}
TIMES: dict = {}


def stats(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    if not v.size:
        return {"n": 0}
    return {"n": int(v.size), "mean": float(v.mean()), "std": float(v.std()), "rms": float(np.sqrt(np.mean(v ** 2))),
            "min": float(v.min()), "max": float(v.max()), "median": float(np.median(v)),
            "p01": float(np.percentile(v, 1)), "p99": float(np.percentile(v, 99)),
            "max_abs": float(np.abs(v).max())}


class step:
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        self.t = time.perf_counter()
        print(f"--> {self.name} ...", flush=True)

    def __exit__(self, *exc):
        TIMES[self.name] = round(time.perf_counter() - self.t, 2)
        print(f"    {self.name}: {TIMES[self.name]} s", flush=True)


def save():
    R["timings_s"] = TIMES
    (OUT / "results.json").write_text(json.dumps(R, indent=2, default=str))


GRID_P = {"method": "minimum_curvature", "cell_size": 50.0, "blank_distance": 300.0, "exclude_tie_lines": True}
ML_P = {"line_azimuth": 90.0, "line_spacing": 200.0, "across_factor": 4.0, "amplitude_limit": 2.0}
NAMES = ("line fltdir longitude latitude X Y nad27_x nad27_y date GPStime balt galt raltl_trim ralt_sm bmagf "
         "airmag magd magdh igrf resmag_int miclev").split()

# 1 ---------------------------------------------------------------- import
with step("import"):
    p = Project.create(PROJ, "Santa Fe East (USGS OFR 2006-1170)")
    spec = ImportSpec(
        path=str(XYZ), delimiter="whitespace", header_line=None, column_names=NAMES,
        roles={"x": "nad27_x", "y": "nad27_y", "lon": "longitude", "lat": "latitude", "field": "airmag",
               "elevation": "galt", "line": "line", "line_type": "line_type"},
        crs="EPSG:26713", field_kind="total_field", field_unit="nT", elevation_unit="m", name="SFE raw",
        description="USGS OFR 2006-1170, Santa Fe East helicopter magnetic survey, December 2005")
    imp = p.import_table(spec)
raw = imp.output
irep = raw.meta.extra["import_report"]
d = raw.data
R["import"] = {
    "records": irep["n_records"], "file_lines": irep["n_lines_total"], "line_tags": irep["n_line_tags"],
    "comment_lines": irep["n_comment_lines"], "malformed": irep["n_malformed"],
    "missing_by_column": {k: v for k, v in irep["missing_by_column"].items() if v},
    "line_types": d["line_type"].value_counts().to_dict(), "lines": int(d["line"].nunique()),
    "warnings": imp.warnings, "notes": irep["notes"][:12], "crs": raw.meta.crs,
    "sha256": raw.meta.extra["source_sha256"],
}
save()

# 2 ---------------------------------------------------------------- do the coordinate columns match their documentation?
with step("crs_check"):
    from pyproj import Transformer

    lon, lat = d["longitude"].to_numpy(float), d["latitude"].to_numpy(float)
    xw, yw = Transformer.from_crs("EPSG:4326", "EPSG:32613", always_xy=True).transform(lon, lat)
    t27 = Transformer.from_crs("EPSG:4326", "EPSG:26713", always_xy=True)
    x27, y27 = t27.transform(lon, lat)
    # the 3-parameter shift named in the USGS grid's GXF header ("NAD27 to WGS 84 (4)", -8, 160, 176)
    t3 = Transformer.from_crs("EPSG:4326", "+proj=utm +zone=13 +ellps=clrk66 +towgs84=-8,160,176,0,0,0,0 +units=m",
                              always_xy=True)
    x3, y3 = t3.transform(lon, lat)
    R["crs_check"] = {
        "X_Y_vs_lonlat_to_EPSG32613_m": stats(np.hypot(xw - d["X"], yw - d["Y"])),
        "nad27_vs_lonlat_to_EPSG26713_m": stats(np.hypot(x27 - d["nad27_x"], y27 - d["nad27_y"])),
        "pyproj_transformation": t27.description,
        "nad27_vs_lonlat_3param_m": stats(np.hypot(x3 - d["nad27_x"], y3 - d["nad27_y"])),
    }
save()

# 3 ---------------------------------------------------------------- QC (flags only; nothing removed)
with step("qc"):
    qc = p.run("qc.run_checks", {"survey": raw.id}, {})
R["qc"] = {"report": qc.report, "warnings": qc.warnings}
save()

# 4 ---------------------------------------------------------------- diurnal correction from the base column
air, bm, magd = (d[c].to_numpy(float) for c in ("airmag", "bmagf", "magd"))
ok = np.isfinite(air) & np.isfinite(bm) & np.isfinite(magd)
R["diurnal_datum_estimate"] = stats((magd - air + bm)[ok])
with step("diurnal"):
    dc = p.run("corrections.diurnal_column", {"survey": qc.output.id},
               {"base_column": "bmagf", "datum": "value", "datum_value": 50700.0})
dd = dc.output.data
diff = dd["airmag_dc"].to_numpy(float) - dd["magd"].to_numpy(float)
fin = np.isfinite(diff)
R["diurnal"] = {"report": dc.report, "warnings": dc.warnings, "ours_minus_magd": stats(diff),
                "fraction_within_0.01": float(np.mean(np.abs(diff[fin]) <= 0.01 + 1e-9)),
                "fraction_within_0.02": float(np.mean(np.abs(diff[fin]) <= 0.02 + 1e-9))}
save()

# 5 ---------------------------------------------------------------- main field (IGRF-14 at the survey date)
with step("igrf"):
    ig = p.run("corrections.igrf_removal", {"survey": dc.output.id},
               {"date_source": "fixed_date", "survey_date": "2005-12-05", "height_source": "elevation_column",
                "height_reference": "ellipsoid"})
gd = ig.output.data
dI = gd["igrf_F_nT"].to_numpy(float) - gd["igrf"].to_numpy(float)
xx, yy = gd["nad27_x"].to_numpy(float), gd["nad27_y"].to_numpy(float)
m = np.isfinite(dI) & np.isfinite(xx) & np.isfinite(yy)
A = np.c_[np.ones(m.sum()), xx[m] - xx[m].mean(), yy[m] - yy[m].mean()]
coef, *_ = np.linalg.lstsq(A, dI[m], rcond=None)
R["igrf"] = {"report": ig.report, "warnings": ig.warnings,
             "ours_minus_contractor_igrf": stats(dI),
             "plane_fit_nT_and_nT_per_km": {"mean": float(coef[0]), "d_dx": float(coef[1] * 1000),
                                             "d_dy": float(coef[2] * 1000)},
             "residual_after_plane": stats(dI[m] - A @ coef)}
# Hypothesis: the contractor's igrf channel ("IGRF 2000 value") is the model at epoch 2000.0, not updated
# to the survey date. (Measured: it is not; see docs/VALIDATION.md.) The field changes by about 100 nT a
# year here, so the survey date is converted exactly rather than rounded.
with step("igrf_epoch_check"):
    from magsurvey.corrections.igrf import decimal_year
    from magsurvey.corrections.igrf import igrf as igrf_model

    lo, la, hh = (gd[c].to_numpy(float) for c in ("longitude", "latitude", "galt"))
    cand = np.flatnonzero(np.isfinite(lo) & np.isfinite(la) & np.isfinite(hh) & np.isfinite(gd["igrf"].to_numpy(float))
                          & (np.abs(lo) > 1) & m)
    sub = cand[:: max(1, cand.size // 5000)]
    contractor = gd["igrf"].to_numpy(float)[sub]
    R["igrf_epoch_check"] = {"points": int(sub.size)}
    survey_year = float(decimal_year(["2005-12-05"])[0])
    for label, year in (("2000.0", 2000.0), ("2005.0", 2005.0), ("survey_2005-12-05", survey_year)):
        F = igrf_model(lo[sub], la[sub], hh[sub], year)["F"]
        R["igrf_epoch_check"][f"igrf14_at_{label}_minus_contractor"] = stats(F - contractor)
save()

# 6 ---------------------------------------------------------------- tie-line levelling
LEV_P = {"method": "network_robust", "tie_source": "line_type_column"}
with step("levelling"):
    lev = p.run("corrections.tie_line_levelling", {"survey": ig.output.id}, LEV_P)
ld = lev.output.data
lc = lev.tables["line_corrections"]
types = {k: ("tie" if str(v).lower() == "tie" else "line") for k, v in zip(ld["line"], ld["line_type"])}
xo_c = find_crossovers(ld["nad27_x"], ld["nad27_y"], ld["resmag_int"], ld["line"], types)
xo_d = find_crossovers(ld["nad27_x"], ld["nad27_y"], ld["magd"] - ld["igrf"], ld["line"], types)
placed = np.isfinite(ld["nad27_x"].to_numpy(float)) & np.isfinite(ld["nad27_y"].to_numpy(float))
ours_minus = (ld["anomaly_nT_lev"].to_numpy(float) - ld["resmag_int"].to_numpy(float))[placed]
per_line = pd.Series(ours_minus).groupby(ld["line"].to_numpy()[placed]).median()
# the contractor's level corrections are magdh - magd; compare tie against tie (levels are relative)
cc = (ld["magdh"] - ld["magd"]).groupby(ld["line"]).median()
ties_t = lc[lc["type"] == "tie"].set_index("line")
tie_cmp = pd.DataFrame({"crossovers": ties_t["n_crossovers"], "ours": ties_t["correction"],
                        "contractor": cc.reindex(ties_t.index),
                        "median_misfit_before": ties_t["median_misfit_before"],
                        "median_misfit_after": ties_t["median_misfit_after"]})
tie_cmp["ours_rel"] = tie_cmp["ours"] - tie_cmp["ours"].mean()
tie_cmp["contractor_rel"] = tie_cmp["contractor"] - tie_cmp["contractor"].mean()
R["levelling"] = {
    "params": LEV_P, "report": lev.report, "warnings": lev.warnings,
    "ties": {str(k): {c: (int(v) if c == "crossovers" else round(float(v), 3)) for c, v in row.items()}
             for k, row in tie_cmp.iterrows()},
    "line_corrections": stats(lc.loc[lc["type"] == "line", "correction"]),
    "contractor_resmag_int_crossovers": int(len(xo_c)),
    "contractor_resmag_int_crossover_rms": float(np.sqrt(np.mean(xo_c["misfit"] ** 2))),
    "contractor_resmag_int_crossover_median_abs": float(np.median(np.abs(xo_c["misfit"]))),
    "contractor_magd_minus_igrf_crossovers": int(len(xo_d)),
    "contractor_magd_minus_igrf_crossover_rms": float(np.sqrt(np.mean(xo_d["misfit"] ** 2))),
    "ours_minus_resmag_int_positioned": stats(ours_minus),
    "ours_minus_resmag_int_per_line_median": stats(per_line),
}
NORTH = [1, 10, 20, 30, 40]


def north_dev(levelled):
    """Per-line median of (levelled - resmag_int) on the northern lines, minus the survey-wide median."""
    dd = (levelled.to_numpy(float) - ld["resmag_int"].to_numpy(float))[placed]
    pl = pd.Series(dd).groupby(ld["line"].to_numpy()[placed]).median()
    return {str(k): round(float(pl[k] - pl.median()), 2) for k in NORTH}


xo_r = lev.tables["crossovers"]
dw = xo_r[xo_r["weight"] < 1.0]
R["levelling"]["downweighted_by_tie"] = {str(k): int(v) for k, v in dw.groupby("tie").size().items()}
R["levelling"]["weight_lt_0.5"] = int((xo_r["weight"] < 0.5).sum())
R["levelling"]["north_lines_dev"] = north_dev(ld["anomaly_nT_lev"])
R["levelling"]["tie2712_north"] = xo_r[(xo_r["tie"] == 2712) & (xo_r["line"].isin(NORTH))][
    ["line", "misfit", "misfit_after", "weight"]].round(3).to_dict("records")
save()
# the same data levelled by the other methods, to compare and to see what the op says
for meth in ("network_least_squares", "ties_fixed_constant", "ties_fixed_linear"):
    with step(f"levelling_{meth}"):
        alt = run_operation("corrections.tie_line_levelling", {"survey": ig.output}, {"method": meth,
                            "tie_source": "line_type_column"})
    R[f"levelling_{meth}"] = {"report": alt.report, "warnings": alt.warnings,
                              "north_lines_dev": north_dev(alt.output.data["anomaly_nT_lev"])}
    if meth == "network_least_squares":
        with step("grid_and_microlevel_network_least_squares"):
            ga = run_operation("gridding.grid", {"survey": alt.output}, GRID_P)
            mla = run_operation("corrections.microlevelling", {"grid": ga.output}, ML_P)
        R["levelling_network_least_squares"]["final_grid"] = mla.outputs[0]
save()

# 7 ---------------------------------------------------------------- gridding (50 m, as the USGS grid)
with step("gridding"):
    g = p.run("gridding.grid", {"survey": lev.output.id}, GRID_P)
R["gridding"] = {"report": g.report, "warnings": g.warnings, "params": GRID_P}
save()

# 8 ---------------------------------------------------------------- microlevelling (the USGS parameters)
with step("microlevelling"):
    ml = p.run("corrections.microlevelling", {"grid": g.output.id}, ML_P)
final, noise = ml.outputs
R["microlevelling"] = {"report": ml.report, "warnings": ml.warnings, "params": ML_P}
with step("sample_noise"):
    smp = p.run("analysis.sample_grid", {"survey": lev.output.id, "grid": noise.id}, {"column_name": "ml_noise"})
sd = smp.output.data
theirs = sd["resmag_int"].to_numpy(float) - sd["miclev"].to_numpy(float)
ours = sd["ml_noise"].to_numpy(float)
mm = np.isfinite(theirs) & np.isfinite(ours)
R["microlevelling"]["compare_removed_noise_at_points"] = {
    "n": int(mm.sum()), "corr": float(np.corrcoef(theirs[mm], ours[mm])[0, 1]),
    "usgs_removed": stats(theirs[mm]), "ours_removed": stats(ours[mm]), "ours_minus_usgs": stats(ours[mm] - theirs[mm])}
save()

# 9 ---------------------------------------------------------------- the published USGS grid
with step("import_usgs_grid"):
    ug = p.import_grid(GXF, field_kind="anomaly")
usgs = ug.output
R["usgs_grid"] = {"warnings": ug.warnings, "nx": usgs.nx, "ny": usgs.ny, "x0": usgs.x0, "y0": usgs.y0, "dx": usgs.dx,
                  "crs": usgs.meta.crs, "finite": int(np.isfinite(usgs.values).sum()),
                  "range": [float(np.nanmin(usgs.values)), float(np.nanmax(usgs.values))]}


def compare(a, b):
    """Statistics of a - b at the nodes the two grids share (same cell size, nodes on the same lattice)."""
    assert abs(a.dx - b.dx) < 1e-9 and abs(a.dy - b.dy) < 1e-9
    ox, oy = (b.x0 - a.x0) / a.dx, (b.y0 - a.y0) / a.dy
    assert abs(ox - round(ox)) < 1e-6 and abs(oy - round(oy)) < 1e-6, "nodes are not on the same lattice"
    ox, oy = int(round(ox)), int(round(oy))
    ia0, ja0 = max(0, oy), max(0, ox)
    ib0, jb0 = max(0, -oy), max(0, -ox)
    ny = min(a.ny - ia0, b.ny - ib0)
    nx = min(a.nx - ja0, b.nx - jb0)
    va = a.values[ia0:ia0 + ny, ja0:ja0 + nx]
    vb = b.values[ib0:ib0 + ny, jb0:jb0 + nx]
    both = np.isfinite(va) & np.isfinite(vb)
    dv = (va - vb)[both]
    out = stats(dv)
    out["corr"] = float(np.corrcoef(va[both], vb[both])[0, 1])
    out["nodes_compared"] = int(both.sum())
    out["only_in_a"] = int((np.isfinite(va) & ~np.isfinite(vb)).sum())
    out["only_in_b"] = int((~np.isfinite(va) & np.isfinite(vb)).sum())
    out["mean_removed_rms"] = float(np.sqrt(np.mean((dv - dv.mean()) ** 2)))
    return out


R["compare_final_vs_usgs"] = compare(final, usgs)
R["compare_grid_before_microlevelling_vs_usgs"] = compare(g.output, usgs)
R["compare_final_network_least_squares_vs_usgs"] = compare(R["levelling_network_least_squares"].pop("final_grid"), usgs)
save()

# 10 --------------------------------------------------------------- same input, our gridder vs the USGS's
with step("grid_usgs_channel"):
    mic = SurveyDataset(
        ld.copy(), ColumnRoles(x="nad27_x", y="nad27_y", line="line", line_type="line_type", field="miclev"),
        DatasetMeta(name="USGS channel miclev", field_kind=FieldKind.ANOMALY, crs="EPSG:26713", xy_unit="metre",
                    description="The USGS microlevelled residual channel, gridded here only to compare gridders."))
    mid = p.add_external(mic)
    gm = p.run("gridding.grid", {"survey": mid}, GRID_P)
R["compare_our_grid_of_miclev_vs_usgs"] = compare(gm.output, usgs)
save()

# 11 --------------------------------------------------------------- reduction to the pole (USGS: I = 63, D = 11)
with step("rtp"):
    rtp = p.run("transforms.reduce_to_pole", {"grid": final.id}, {"inclination": 63.0, "declination": 11.0})
R["rtp"] = {"report": rtp.report, "warnings": rtp.warnings,
            "range": [float(np.nanmin(rtp.output.values)), float(np.nanmax(rtp.output.values))]}

with step("recipe"):
    rp = p.save_recipe(OUT / "sfe_recipe.json", [rtp.output.id, final.id, noise.id])
R["recipe_steps"] = [s["operation"] for s in json.loads(rp.read_text())["steps"]]
R["raw_files_verified"] = p.verify_raw_files()
R["ids"] = {"raw": raw.id, "levelled": lev.output.id, "grid": g.output.id, "final": final.id, "noise": noise.id,
            "usgs": usgs.id, "grid_of_miclev": gm.output.id, "rtp": rtp.output.id}
save()
print(json.dumps({k: R[k] for k in ("timings_s",)}, indent=1))
print("done")
