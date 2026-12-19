"""Invert a real helicopter survey over a mined, mapped orebody and judge the result.

Usage:  python pr_pipeline.py <survey csv> <work dir>

<survey csv> is USA-Southeast-Missouri-Region-AirborneMagnetics.csv from the USGS data
release (see README.md). It is read, never modified. The script builds a project in
<work dir>/proj and writes every number to <work dir>/results.json.

The success criteria (CRITERIA below) were written down before the first inversion was
run, and they are applied here as they were written, also where the result fails them.
"""

import json
import os
import shutil
import sys
import time
import warnings
from pathlib import Path

import numpy as np

if len(sys.argv) != 3:
    sys.exit(__doc__)
CSV, OUT = Path(sys.argv[1]), Path(sys.argv[2])
if not CSV.is_file():
    sys.exit(f"{CSV} not found: download it from the USGS data release (see README.md).")
OUT.mkdir(parents=True, exist_ok=True)
PROJ = OUT / "proj"
if PROJ.exists():
    if not (PROJ / "project.json").is_file():
        sys.exit(f"{PROJ} exists and is not a magsurvey project: choose another work directory.")
    shutil.rmtree(PROJ)  # the project of an earlier run of this script

from magsurvey import __version__  # noqa: E402
from magsurvey.core.operations import run_operation  # noqa: E402
from magsurvey.guidance import suggest_next_steps  # noqa: E402
from magsurvey.io import ImportSpec  # noqa: E402
from magsurvey.project import Project  # noqa: E402

warnings.simplefilter("ignore")  # the toolkit's own warnings are stored in results.json

# ---- what is known of the ore, none of it from this survey (sources: README.md) -----------------
#: Centre of the magnetite mapped in the mine 754 m below ground. Good to about 150 m: it rests on the
#: position of the shaft, and two public records of the mine lie 120 m apart.
ORE = np.array([670787.0, 4221392.0])
ORE_LENGTH, ORE_WIDTH, ORE_STRIKE = 979.0, 96.0, 70.4
#: The two public records (USGS MRDS) of the first criterion. The second is the settlement, not the mine.
MRDS = np.array([[671223.0, 4221682.0], [671641.0, 4221502.0]])
CRITERIA = {
    "1 map, as first written": "strongest cell within 400 m (one line spacing) of the nearest MRDS point",
    "1b map, better reference": "strongest cell within 400 m of the centre of the mapped ore",
    "2a depth of the strongest cell": "400-1500 m (top of the ore to the base of the published 2.5-D model)",
    "2b weighted top": "the depth above which 10 % of the model's magnetisation lies is not less than 250 m",
    "3 strike": "within 25 degrees of N 60 E at 400-1000 m depth",
    "4a profile model, top": "within 20 % of 400-500 m (320-600 m)",
    "4b profile model, susceptibility": "0.2-0.7 SI if the body is 50-180 m wide",
}
R: dict = {"toolkit_version": __version__, "cpu_count": os.cpu_count(), "criteria": CRITERIA}
T0 = time.time()


def say(*a):
    print(f"[{time.time() - T0:5.0f} s]", *a, flush=True)


# ================================================================== survey -> anomaly grid
p = Project.create(PROJ, "Pea Ridge")
r = p.import_table(ImportSpec(
    path=str(CSV), roles={"x": "X_wgs84", "y": "Y_wgs84", "lon": "lon_wgs84", "lat": "lat_wgs84", "field": "MAG_LEV",
                          "time": "UTC_TIME", "line": "Line", "elevation": "GPSZ"},
    crs="EPSG:32615", field_kind="total_field", time_kind="seconds_of_day", date_column="DATE", time_zone="UTC",
    name="levelled total field"))
raw = r.output
R["import"] = {"records": raw.n_records, "warnings": r.warnings}
say("imported", raw.n_records, "records")

an = p.run("corrections.igrf_removal", {"survey": raw.id}, {"height_reference": "ellipsoid"}).output
field = p.run("corrections.igrf_parameters", {"survey": an.id}).report
MAIN = {"field_intensity": field["intensity_nT"], "field_inclination": field["inclination_deg"],
        "field_declination": field["declination_deg"]}
d = an.data
theirs = d["TMF"].to_numpy(float) - 52332.0  # the contractor's own anomaly (IGRF-2010 removed, 52 332 nT added back)
diff = an.field_values() - theirs
R["main_field"] = MAIN
R["anomaly_against_contractor_nT"] = {"constant": float(np.mean(diff)), "std": float(np.std(diff))}
say("main field removed; against the contractor's anomaly:", R["anomaly_against_contractor_nT"])

r = p.run("gridding.grid", {"survey": an.id}, {"method": "minimum_curvature", "cell_size": 100.0, "blank_distance": 400.0,
                                               "exclude_tie_lines": True})
full = r.output
R["grid"] = {"nodes": [full.nx, full.ny], "warnings": r.warnings, "tie_records_excluded": r.report["tie_records_excluded"]}


def window(half):
    return p.run("gridding.window", {"grid": full.id}, {"x_min": 670800.0 - half, "x_max": 670800.0 + half,
                                                        "y_min": 4221400.0 - half, "y_max": 4221400.0 + half}).output


grid = window(5000.0)
rep = p.run("analysis.sample_grid", {"survey": an.id, "grid": grid.id}).report
ERROR = float(f"{rep['tie_line_difference_rms']:.2g}")  # what the grid misses, measured on lines it has not seen
R["grid_error_nT"] = {k: v for k, v in rep.items() if "difference" in k or k == "tie_line_readings"}
height = float(d["ALTRAD"][(np.abs(an.xy()[0] - 670800) < 5000) & (np.abs(an.xy()[1] - 4221400) < 5000)].mean())
R["sensor_height_m"] = round(height, 1)
say("gridded; error against the tie lines", round(rep["tie_line_difference_rms"], 1), "nT; sensor height", round(height, 1))


# ================================================================== 3-D inversion
def judge(vol, radius=1200.0):
    """The criteria's numbers, from the part of the model within ``radius`` of the mapped ore."""
    z, edges = vol.layer_depths, vol.depth_edges
    gx, gy = np.meshgrid(vol.x, vol.y)
    v = np.where(np.hypot(gx - ORE[0], gy - ORE[1]) <= radius, vol.values, 0.0)
    k, i, j = np.unravel_index(v.argmax(), v.shape)
    at = np.array([vol.x[j], vol.y[i]])
    per_layer = np.maximum(v, 0).sum((1, 2)) * np.diff(edges)
    part = np.r_[0, np.cumsum(per_layer)] / per_layer.sum()
    strong = np.nonzero((v >= 0.5 * v.max()).any((1, 2)))[0]
    s = np.maximum(v[(z >= 400) & (z <= 1000)], 0).sum(0)
    s = np.where(s >= 0.5 * s.max(), s, 0)
    e, w = np.linalg.eigh(np.cov(np.vstack([gx.ravel(), gy.ravel()]), aweights=s.ravel()))
    strike = float(np.degrees(np.arctan2(w[0, 1], w[1, 1])) % 180)
    out = {"strongest_cell": [float(at[0]), float(at[1]), float(z[k])], "susceptibility_SI": float(v.max()),
           "to_nearest_mrds_m": float(min(np.hypot(*(at - m)) for m in MRDS)),
           "to_ore_centre_m": float(np.hypot(*(at - ORE))), "weighted_top_m": float(np.interp(0.1, part, edges)),
           "weighted_base_m": float(np.interp(0.9, part, edges)),
           "half_maximum_from_m": float(edges[strong[0]]), "half_maximum_to_m": float(edges[strong[-1] + 1]),
           "strike_deg": strike}
    out["pass"] = {"1 map, as first written": out["to_nearest_mrds_m"] <= 400, "1b map, better reference": out["to_ore_centre_m"] <= 400,
                   "2a depth of the strongest cell": 400 <= out["strongest_cell"][2] <= 1500,
                   "2b weighted top": out["weighted_top_m"] >= 250,
                   "3 strike": abs((strike - 60 + 90) % 180 - 90) <= 25}
    return out


def invert(name, keep=False, on=None, **par):
    g = on or grid
    par = {**MAIN, "height": height, **par}
    run = (lambda: p.run("modelling.invert_susceptibility", {"grid": g.id}, par)) if keep else \
          (lambda: run_operation("modelling.invert_susceptibility", {"grid": g}, par))
    t = time.time()
    r = run()
    j = judge(r.output)
    j.update(data_error_nT=r.report["data_error_nT"], rms_misfit_nT=r.report["rms_misfit_nT"],
             target_reached=r.report["target_reached"], misfit_neighbour_correlation=r.report["misfit_neighbour_correlation"],
             seconds=round(time.time() - t, 1), cells=r.report["cells"], warnings=r.warnings)
    R.setdefault("inversions", {})[name] = j
    x = j["strongest_cell"]
    say(f"{name:28s} error {j['data_error_nT']:5.1f} pattern {j['misfit_neighbour_correlation']:.2f} | {j['to_ore_centre_m']:4.0f} m from "
        f"the ore, depth {x[2]:5.0f}, half-maximum {j['half_maximum_from_m']:4.0f}-{j['half_maximum_to_m']:4.0f}, strike "
        f"{j['strike_deg']:3.0f}, {j['susceptibility_SI']:.2f} SI | fails: "
        f"{', '.join(k.split()[0] for k, ok in j['pass'].items() if not ok) or 'none'}")
    return r


# 1. Everything left at its default.
r = invert("default", keep=True)
# 2. Follow the program's own advice until it has none: "Use a smaller data error".
for n in range(1, 6):
    tip = [t for t in suggest_next_steps(p, r.output.id) if t.title == "Use a smaller data error"]
    if not tip:
        break
    r = invert(f"advice {n}", keep=True, noise=tip[0].params["noise"])
R["advice_ends_at_nT"] = r.report["data_error_nT"]
# 3. The data error measured on the tie lines.
invert("measured error", keep=True, noise=ERROR)
# 4. How much the result depends on the choices.
invert("half the measured error", noise=ERROR / 2)
invert("twice the measured error", noise=2 * ERROR)
invert("zero level: none", noise=ERROR, background="none")
invert("zero level: fitted plane", noise=ERROR, background="fit_plane")
invert("susceptibility from -1", noise=ERROR, min_susceptibility=-1.0)
invert("model 2500 m deep", noise=ERROR, depth=2500.0)
invert("window 8 km", noise=ERROR, on=window(4000.0))
invert("window 14 km", noise=ERROR, on=window(7000.0), depth=5000.0, cell_size=200.0)

# ================================================================== model under a profile across the ore
AZ = np.deg2rad(ORE_STRIKE + 270.0)  # across the mapped strike, from south to north
step = 4000.0 * np.array([np.sin(AZ), np.cos(AZ)])
A, B = ORE - step, ORE + step
profile = p.run("analysis.profile", {"grid": grid.id}, {"x1": A[0], "y1": A[1], "x2": B[0], "y2": B[1], "n_points": 161}).output


def body(width, top, base, chi, centre=4000.0):
    h = width / 2
    return {"name": "ore", "vertices": [[centre - h, top], [centre + h, top], [centre + h, base], [centre - h, base]],
            "susceptibility": chi, "left": ORE_LENGTH / 2, "right": ORE_LENGTH / 2}


def model(name, b, fit, **par):
    r = p.run("modelling.profile_model", {"survey": profile.id}, {
        **MAIN, "height": height, "model": json.dumps({"bodies": [b]}), "fit": fit, "noise": ERROR,
        "max_susceptibility": 20.0, **par})
    b = r.output.meta.extra["section_model"]["bodies"][0]
    v = np.array(b["vertices"])
    order = np.argsort(v[:, 1])
    upper, lower = v[order[:2]], v[order[-2:]]
    run_, drop = lower[:, 0].mean() - upper[:, 0].mean(), lower[:, 1].mean() - upper[:, 1].mean()
    out = {"fit": fit, "rms_misfit_nT": r.report["rms_misfit_nT"], "susceptibility_SI": b["susceptibility"],
           "top_m": float(v[:, 1].min()), "base_m": float(v[:, 1].max()), "width_at_top_m": float(np.ptp(upper[:, 0])),
           "width_at_base_m": float(np.ptp(lower[:, 0])), "top_north_of_the_mapped_ore_m": float(upper[:, 0].mean() - 4000.0),
           "dip_deg": float(np.degrees(np.arctan2(drop, abs(run_)))), "dips_to": "north" if run_ > 0 else "south",
           "vertices": b["vertices"], "peak_of_the_body_nT": float(r.output.data["from ore"].max()), "warnings": r.warnings}
    out["pass"] = {"4a profile model, top": 320 <= out["top_m"] <= 600}
    if 50 <= out["width_at_top_m"] <= 180:
        out["pass"]["4b profile model, susceptibility"] = 0.2 <= out["susceptibility_SI"] <= 0.7
    R.setdefault("profile_models", {})[name] = out
    say(f"{name:42s} misfit {out['rms_misfit_nT']:6.1f} nT, {out['susceptibility_SI']:5.2f} SI, top {out['top_m']:4.0f}, base "
        f"{out['base_m']:5.0f}, width {out['width_at_top_m']:3.0f}/{out['width_at_base_m']:3.0f}, dip {out['dip_deg']:2.0f} {out['dips_to']}")
    return r


R["profile"] = {"A": A.tolist(), "B": B.tolist(), "observed_peak_nT": float(profile.field_values().max())}
model("ore as mapped, 0.5 SI, nothing fitted", body(ORE_WIDTH, 450, 1500, 0.5), "none")
model("ore as mapped, susceptibility fitted", body(ORE_WIDTH, 450, 1500, 0.5), "susceptibility")
model("ore as mapped, position fitted", body(ORE_WIDTH, 450, 1500, 0.5), "position")
model("parallel sides, 400 m wide, position fitted", body(400, 450, 2500, 0.5), "position")
model("parallel sides, 800 m wide, position fitted", body(800, 450, 4000, 0.5), "position")
model("shape fitted, start 180 m wide", body(180, 450, 2000, 1.0, 3800), "shape")
model("shape fitted, start 800 m wide", body(800, 450, 2000, 1.0, 3800), "shape")
model("shape fitted, at most 0.5 SI", body(400, 450, 2000, 0.4, 3800), "shape", max_susceptibility=0.5)

p.save()
R["seconds"] = round(time.time() - T0)
(OUT / "results.json").write_text(json.dumps(R, indent=1, default=str), encoding="utf-8")
say("written", OUT / "results.json")
