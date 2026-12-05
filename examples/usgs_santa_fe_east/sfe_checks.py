"""Follow-up checks on the Santa Fe East run (reads the project built by sfe_pipeline.py).

Usage:  python sfe_checks.py <work dir>

1. How the USGS residual channel relates to the contractor's channels.
2. Microlevelling on the SAME input (the USGS levelled channel resmag_int):
   the toolkit's Minty-style filter (across high-pass x along low-pass) and the
   procedure the USGS report describes (across high-pass only, limited to 2 nT),
   each compared with what the USGS removed (resmag_int - miclev).
3. The QC noise estimate against the rounding of the values.
Writes <work dir>/checks.json.
"""

import json
import sys
from pathlib import Path

import numpy as np

if len(sys.argv) != 2:
    sys.exit(__doc__)
OUT = Path(sys.argv[1])
R0 = json.loads((OUT / "results.json").read_text())

from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, SurveyDataset  # noqa: E402
from magsurvey.project import Project  # noqa: E402

p = Project.open(OUT / "proj")
lev = p.get(R0["ids"]["levelled"])
d = lev.data
C: dict = {}


def stats(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return {"n": int(v.size), "mean": float(v.mean()), "std": float(v.std()), "median": float(np.median(v)),
            "min": float(v.min()), "max": float(v.max()), "rms": float(np.sqrt(np.mean(v ** 2)))}


# 1 ------------------------------------------------------------------ the USGS residual channel
placed = np.isfinite(d["nad27_x"].to_numpy(float)) & np.isfinite(d["nad27_y"].to_numpy(float))
r = (d["resmag_int"] - (d["magdh"] - d["igrf"])).to_numpy(float)[placed]
C["resmag_int_minus_(magdh-igrf)"] = stats(r)
C["resmag_int_minus_(magdh-igrf)_fraction_within_0.02"] = float(np.mean(np.abs(r[np.isfinite(r)]) <= 0.02 + 1e-9))

# 2 ------------------------------------------------------------------ microlevelling on the same input
GRID_P = {"method": "minimum_curvature", "cell_size": 50.0, "blank_distance": 300.0, "exclude_tie_lines": True}
ds = SurveyDataset(
    d.copy(), ColumnRoles(x="nad27_x", y="nad27_y", line="line", line_type="line_type", field="resmag_int"),
    DatasetMeta(name="USGS channel resmag_int", field_kind=FieldKind.ANOMALY, crs="EPSG:26713", xy_unit="metre",
                description="The USGS levelled residual channel, to compare microlevelling on the same input."))
sid = p.add_external(ds)
g = p.run("gridding.grid", {"survey": sid}, GRID_P)
theirs_all = (d["resmag_int"] - d["miclev"]).to_numpy(float)
C["usgs_removed_at_points"] = stats(theirs_all)
for label, extra in (("minty_along_lowpass_2000m", {}),
                     ("across_highpass_only_as_usgs_report", {"along_wavelength": 1.0})):
    params = {"line_azimuth": 90.0, "line_spacing": 200.0, "across_factor": 4.0, "amplitude_limit": 2.0, **extra}
    ml = p.run("corrections.microlevelling", {"grid": g.output.id}, params)
    noise = ml.outputs[1]
    smp = p.run("analysis.sample_grid", {"survey": sid, "grid": noise.id}, {"column_name": "ml_noise"})
    ours = smp.output.data["ml_noise"].to_numpy(float)
    m = np.isfinite(ours) & np.isfinite(theirs_all)
    C[f"microlevel_{label}"] = {
        "params": params, "n": int(m.sum()), "corr_with_usgs_removed": float(np.corrcoef(ours[m], theirs_all[m])[0, 1]),
        "ours_removed": stats(ours[m]), "ours_minus_usgs_removed": stats(ours[m] - theirs_all[m]),
        "fraction_clipped": float(np.mean(np.abs(ours[m]) >= 2.0 - 1e-9))}

# 3 ------------------------------------------------------------------ QC noise against the 0.01 nT rounding
q = 0.01
C["rounding_step_nT"] = q
C["rounding_sigma_q_over_sqrt12"] = q / np.sqrt(12)
C["qc_report_noise_keys"] = {k: v for k, v in R0["qc"]["report"].items() if "noise" in k.lower()}
(OUT / "checks.json").write_text(json.dumps(C, indent=2, default=str))
print(json.dumps(C, indent=1, default=str)[:6000])
