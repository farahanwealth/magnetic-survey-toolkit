"""Geoscience Australia's Yathong survey (P5023, 24 million records) processed with magsurvey.

Usage:  python yathong_pipeline.py <data dir> <work dir> [igrf13coeffs.txt]

<data dir> holds P5023_magnetic_gradient_reduced.dat and .dfn (and .des), unzipped
from the Geoscience Australia delivery (see README.md). They are read, never
modified. The script builds a project in <work dir>/proj and writes every
comparison to <work dir>/results.json.

The optional IGRF-13 coefficient table (from NOAA, see README.md) adds a test of
which main-field model the contractor's `igrf` channel is.

The file holds no raw total field: its channels are the anomaly after the
contractor's diurnal and main-field corrections (mag_1_diur_igrf), the same after
tie-line levelling (_tie) and after microlevelling (_tie_micro). The toolkit levels
and microlevels the first, and every stage is compared with the contractor's.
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

if len(sys.argv) not in (3, 4):
    sys.exit(__doc__)
DATA, OUT = Path(sys.argv[1]), Path(sys.argv[2])
IGRF13 = Path(sys.argv[3]) if len(sys.argv) == 4 else None
STEM = "P5023_magnetic_gradient_reduced"
DAT = DATA / f"{STEM}.dat"
for f in (DAT, DATA / f"{STEM}.dfn"):
    if not f.is_file():
        sys.exit(f"{f} not found: unzip the Geoscience Australia delivery into {DATA} (see README.md).")
if IGRF13 is not None and not IGRF13.is_file():
    sys.exit(f"{IGRF13} not found.")
OUT.mkdir(parents=True, exist_ok=True)
PROJ = OUT / "proj"
if PROJ.exists():
    if not (PROJ / "project.json").is_file():
        sys.exit(f"{PROJ} exists and is not a magsurvey project: choose another work directory.")
    shutil.rmtree(PROJ)  # the project of an earlier run of this script

from magsurvey import __version__  # noqa: E402
from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, SurveyDataset  # noqa: E402
from magsurvey.core.operations import run_operation  # noqa: E402
from magsurvey.corrections import igrf as igrf_mod  # noqa: E402
from magsurvey.corrections.levelling import find_crossovers  # noqa: E402
from magsurvey.io import ImportSpec  # noqa: E402
from magsurvey.ops import tie_mask  # noqa: E402
from magsurvey.project import Project  # noqa: E402
from magsurvey.qc.lines import classify_lines  # noqa: E402

R: dict = {"toolkit_version": __version__, "machine": {"cpu_count": os.cpu_count(), "processor": platform.processor(),
                                                       "python": platform.python_version()}}
TIMES: dict = {}
RAW, TIE, MICRO = "mag_1_diur_igrf", "mag_1_diur_igrf_tie", "mag_1_diur_igrf_tie_micro"
TIE_CODE = "4"  # line_type: 2 = traverse line, 4 = tie line (checked against the line directions below)
GRID_P = {"method": "minimum_curvature", "cell_size": 100.0, "blank_distance": 400.0, "exclude_tie_lines": True,
          "tie_values": TIE_CODE}
ML_P = {"line_azimuth": 90.0, "line_spacing": 200.0, "across_factor": 4.0, "amplitude_limit": 2.0}


def stats(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    if not v.size:
        return {"n": 0}
    return {"n": int(v.size), "mean": float(v.mean()), "std": float(v.std()), "rms": float(np.sqrt(np.mean(v ** 2))),
            "min": float(v.min()), "max": float(v.max()), "median": float(np.median(v)),
            "p01": float(np.percentile(v, 1)), "p99": float(np.percentile(v, 99)),
            "max_abs": float(np.abs(v).max())}


def current_memory_gb() -> float | None:
    """Memory in use by this process now (working set on Windows, resident set on Linux), in GB."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("rest", ctypes.c_size_t * 6)]

            k32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            c = Counters()
            c.cb = ctypes.sizeof(c)
            psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
            return c.WorkingSetSize / 2**30
        with open("/proc/self/statm") as fh:
            return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2**30
    except Exception:  # noqa: BLE001 - only a measurement
        return None


PEAKS: dict = {}


class step:
    """Times a step and records the most memory in use during it (sampled every 0.2 s)."""

    def __init__(self, name):
        self.name = name

    def __enter__(self):
        import threading

        self.t = time.perf_counter()
        self.top = current_memory_gb() or 0.0
        self.stop = threading.Event()

        def sample():
            while not self.stop.wait(0.2):
                self.top = max(self.top, current_memory_gb() or 0.0)

        self.thread = threading.Thread(target=sample, daemon=True)
        self.thread.start()
        print(f"--> {self.name} ...", flush=True)

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()
        TIMES[self.name] = round(time.perf_counter() - self.t, 2)
        PEAKS[self.name] = round(max(self.top, current_memory_gb() or 0.0), 2)
        print(f"    {self.name}: {TIMES[self.name]} s, up to {PEAKS[self.name]} GB", flush=True)


def peak_memory_gb() -> float | None:
    """Peak memory of this process so far (working set on Windows, max RSS elsewhere), in GB."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t)]

            k32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            c = Counters()
            c.cb = ctypes.sizeof(c)
            psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
            return round(c.PeakWorkingSetSize / 2**30, 2)
        import resource

        kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # kilobytes (bytes on macOS)
        return round(kb / (2**30 if sys.platform == "darwin" else 2**20), 2)
    except Exception:  # noqa: BLE001 - only a measurement
        return None


def save():
    R["peak_memory_gb"] = peak_memory_gb()
    R["memory_gb_by_step"] = PEAKS
    R["timings_s"] = TIMES
    (OUT / "results.json").write_text(json.dumps(R, indent=2, default=str))


def xo_stats(xo):
    m = xo["misfit"].to_numpy(float)
    return {"crossovers": int(m.size), "rms": float(np.sqrt(np.mean(m ** 2))), "median_abs": float(np.median(np.abs(m)))}


# 1 ---------------------------------------------------------------- import (only the columns used here)
with step("import"):
    p = Project.create(PROJ, "Yathong (Geoscience Australia P5023)")
    spec = ImportSpec(
        path=str(DAT), roles={"x": "EASTING", "y": "NORTHING", "lon": "longitude", "lat": "latitude", "line": "line",
                              "line_type": "line_type", "field": RAW, "elevation": "gnss_height_geoid"},
        columns=["DATE", "igrf", TIE, MICRO], crs="EPSG:7855", field_kind="anomaly", field_unit="nT",
        name="Yathong P5023", description="Geoscience Australia P5023 Yathong, magnetic line data - reduced (2023)")
    imp = p.import_table(spec)
raw = imp.output
irep = raw.meta.extra["import_report"]
d = raw.data
R["import"] = {
    "records": irep["n_records"], "file_lines": irep["n_lines_total"], "malformed": irep["n_malformed"],
    "columns": [c for c in d.columns if c != "_source_line"], "missing_by_column": irep["missing_by_column"],
    "duplicate_rows": irep["duplicate_rows"], "duplicate_coordinates": irep["duplicate_coordinates"],
    "possible_sentinels": irep["possible_sentinels"], "warnings": imp.warnings, "notes": irep["notes"],
    "crs": raw.meta.crs, "crs_check": irep["crs_check"], "crs_hint": raw.meta.extra["gdf_crs_hint"],
    "sha256": raw.meta.extra["source_sha256"],
}
save()

# 2 ---------------------------------------------------------------- line types: the code against the directions
x, y = raw.xy()
lines = raw.line_ids()
is_tie = tie_mask(raw.column("line_type"), TIE_CODE)
by_code = {k: ("tie" if t else "line") for k, t in zip(lines, is_tie)}
by_dir = classify_lines(x, y, lines)
R["line_types"] = {"traverse_lines": sum(v == "line" for v in by_code.values()),
                   "tie_lines": sum(v == "tie" for v in by_code.values()),
                   "code_disagrees_with_direction": sorted(int(k) for k in by_code if by_code[k] != by_dir.get(k))}
save()

# Every 200th record for the main-field check; then the large frames are let go (the
# project reads datasets from disk again when a step needs them).
sub = np.arange(0, len(d), 200)
lo, la, hh = (d[c].to_numpy(float)[sub] for c in ("longitude", "latitude", "gnss_height_geoid"))
xs, ys = x[sub], y[sub]
theirs = d["igrf"].to_numpy(float)[sub]
dates = pd.to_datetime(d["DATE"].to_numpy(np.int64)[sub].astype(str), format="%Y%m%d")
raw_id = raw.id
del d, raw, imp, x, y, lines, is_tie

# 3 ---------------------------------------------------------------- QC (flags only; nothing removed)
with step("qc"):
    qc = p.run("qc.run_checks", {"survey": raw_id}, {})
R["qc"] = {"flag_counts": qc.report.get("flag_counts"), "value_rounding_step": qc.report.get("value_rounding_step"),
           "noise_sigma_median": float(np.median(list(qc.report["fourth_difference_noise_sigma"].values()))),
           "warnings": qc.warnings}
qc_id = qc.output.id
del qc
save()

# 4 ---------------------------------------------------------------- which main-field model is the `igrf` channel?
with step("igrf_check"):
    rec_year = igrf_mod.decimal_year(dates + pd.Timedelta(hours=12))

    def compare_model(F):
        dv = F - theirs
        A = np.c_[np.ones(dv.size), (xs - xs.mean()) / 1e3, (ys - ys.mean()) / 1e3]
        c, *_ = np.linalg.lstsq(A, dv, rcond=None)
        return {"mean": float(dv.mean()), "std": float(dv.std()), "plane_nT_per_km": [float(c[1]), float(c[2])],
                "residual_std_after_plane": float((dv - A @ c).std())}

    def models():
        yield "IGRF-14", igrf_mod.load_coefficients
        if IGRF13 is not None:
            text = IGRF13.read_text(encoding="latin-1")
            rows = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
            epochs = np.array([float(v) for v in rows[1].split()[3:-1]])
            tab = [r.split() for r in rows[2:]]
            nmax = max(int(r[1]) for r in tab)
            g = np.zeros((epochs.size, nmax + 1, nmax + 1))
            h = np.zeros_like(g)
            sg, sh = np.zeros((nmax + 1, nmax + 1)), np.zeros((nmax + 1, nmax + 1))
            for r in tab:
                n, m = int(r[1]), int(r[2])
                (g if r[0] == "g" else h)[:, n, m] = [float(v) for v in r[3:3 + epochs.size]]
                (sg if r[0] == "g" else sh)[n, m] = float(r[3 + epochs.size])
            c13 = igrf_mod.IGRFCoefficients(epochs, g, h, sg, sh, nmax)
            yield "IGRF-13", (lambda: c13)

    R["igrf_check"] = {"points": int(sub.size), "height": "gnss_height_geoid (geoid undulation ignored)"}
    original = igrf_mod.load_coefficients
    try:
        for name, loader in models():
            igrf_mod.load_coefficients = loader
            R["igrf_check"][name] = {
                "each_record_date": compare_model(igrf_mod.igrf(lo, la, hh, rec_year)["F"]),
                **{f"fixed_{ep}": compare_model(igrf_mod.igrf(lo, la, hh, np.full_like(hh, ep))["F"])
                   for ep in (2023.0, 2023.5)},
                "change_2023.0_to_2024.0_at_centre_nT": float(
                    np.diff([igrf_mod.igrf(lo[:1] * 0 + np.median(lo), la[:1] * 0 + np.median(la), hh[:1] * 0 + 250,
                                           np.array([t]))["F"][0] for t in (2023.0, 2024.0)])[0]),
            }
    finally:
        igrf_mod.load_coefficients = original
save()

# 5 ---------------------------------------------------------------- tie-line levelling, compared with the contractor's
LEV_P = {"method": "network_robust", "tie_source": "line_type_column", "tie_values": TIE_CODE}
with step("levelling"):
    lev = p.run("corrections.tie_line_levelling", {"survey": qc_id}, LEV_P)
ld = lev.output.data
OURS = f"{RAW}_lev"
with step("crossovers_contractor"):
    xo_tie = find_crossovers(ld["EASTING"], ld["NORTHING"], ld[TIE], ld["line"], by_code)
    xo_micro = find_crossovers(ld["EASTING"], ld["NORTHING"], ld[MICRO], ld["line"], by_code)
lt_line = ld["line"].to_numpy()


def per_line(frame, col):
    """Per-line median of (col - contractor's tie-levelled channel), centred on the survey median."""
    dv = pd.Series(frame[col].to_numpy(float) - frame[TIE].to_numpy(float)).groupby(lt_line).median()
    return dv - dv.median()


ours_vs = per_line(ld, OURS)
ours_corr = pd.Series(ld[OURS].to_numpy(float) - ld[RAW].to_numpy(float)).groupby(lt_line).median()
their_corr = pd.Series(ld[TIE].to_numpy(float) - ld[RAW].to_numpy(float)).groupby(lt_line).median()
within = pd.Series(ld[TIE].to_numpy(float) - ld[RAW].to_numpy(float)).groupby(lt_line).agg(lambda s: s.max() - s.min())
types = pd.Series(by_code)
tie_ids = [k for k in ours_corr.index if by_code.get(k) == "tie"]
oc, cc = ours_corr[tie_ids] - ours_corr[tie_ids].mean(), their_corr[tie_ids] - their_corr[tie_ids].mean()
R["levelling"] = {
    "tie_corrections_relative": {"ours_std": float(oc.std()), "contractor_std": float(cc.std()),
                                 "contractor_range": [float(cc.min()), float(cc.max())],
                                 "corr": float(np.corrcoef(oc, cc)[0, 1])},
    "params": LEV_P, "report": lev.report, "warnings": lev.warnings,
    "contractor_tie_channel_crossovers": xo_stats(xo_tie), "contractor_micro_channel_crossovers": xo_stats(xo_micro),
    "ours_minus_contractor_per_line_centred": stats(ours_vs),
    "ours_minus_contractor_per_line_centred_traverse": stats(ours_vs[types.reindex(ours_vs.index) == "line"]),
    "ours_minus_contractor_per_line_centred_ties": stats(ours_vs[types.reindex(ours_vs.index) == "tie"]),
    "lines_over_1nT": int((ours_vs.abs() > 1).sum()), "lines_over_2nT": int((ours_vs.abs() > 2).sum()),
    "correction_correlation_ours_vs_contractor": float(np.corrcoef(ours_corr, their_corr.reindex(ours_corr.index))[0, 1]),
    "contractor_correction_range_within_a_line": stats(within),
    "contractor_corrections_constant_lines_fraction": float((within < 0.01).mean()),
    "worst_lines": {str(int(k)): round(float(v), 2) for k, v in ours_vs.abs().sort_values(ascending=False).head(8).items()},
}
save()
lev_id = lev.output.id
del lev


def channel_dataset(frame, col, name):
    return SurveyDataset(
        frame[["EASTING", "NORTHING", "line", "line_type", col]].copy(),
        ColumnRoles(x="EASTING", y="NORTHING", line="line", line_type="line_type", field=col),
        DatasetMeta(name=name, field_kind=FieldKind.ANOMALY, crs="EPSG:7855", xy_unit="metre",
                    description="A contractor's channel, gridded here only to compare with the toolkit's processing."))


# What is still needed from the levelled table is taken now, and the table let go (memory).
tie_ds = channel_dataset(ld, TIE, "contractor tie-levelled")
micro_ds = channel_dataset(ld, MICRO, "contractor microlevelled")
scan = np.flatnonzero(~tie_mask(ld["line_type"], TIE_CODE))[::20]  # every 20th traverse-line record
scan_x, scan_y = ld["EASTING"].to_numpy(float)[scan], ld["NORTHING"].to_numpy(float)[scan]
scan_removed = (ld[TIE].to_numpy(float) - ld[MICRO].to_numpy(float))[scan]  # what the contractor removed
del ld

# 6 ---------------------------------------------------------------- gridding, microlevelling, the contractor's channels
with step("gridding"):
    g = p.run("gridding.grid", {"survey": lev_id}, GRID_P)
R["gridding"] = {"report": g.report, "warnings": g.warnings, "params": GRID_P}
save()
with step("microlevelling"):
    ml = p.run("corrections.microlevelling", {"grid": g.output.id}, ML_P)
final, noise = ml.outputs
R["microlevelling"] = {"report": ml.report, "warnings": ml.warnings, "params": ML_P}
save()
with step("grid_contractor_channels"):
    gt = p.run("gridding.grid", {"survey": p.add_external(tie_ds)}, GRID_P)
    del tie_ds
    gm = p.run("gridding.grid", {"survey": p.add_external(micro_ds)}, GRID_P)
    del micro_ds


def compare(a, b):
    """a - b at the nodes both grids have (the same lattice: same points, same parameters)."""
    assert (a.nx, a.ny, a.x0, a.y0, a.dx) == (b.nx, b.ny, b.x0, b.y0, b.dx), "grids not on the same lattice"
    both = np.isfinite(a.values) & np.isfinite(b.values)
    dv = (a.values - b.values)[both]
    out = stats(dv)
    out["corr"] = float(np.corrcoef(a.values[both], b.values[both])[0, 1])
    out["nodes_compared"] = int(both.sum())
    out["mean_removed_rms"] = float(np.sqrt(np.mean((dv - dv.mean()) ** 2)))
    return out


R["compare_levelled_grid_vs_contractor_tie_grid"] = compare(g.output, gt.output)
R["compare_final_grid_vs_contractor_micro_grid"] = compare(final, gm.output)
R["compare_contractor_micro_vs_tie_grids"] = compare(gm.output, gt.output)
with step("sample_noise"):
    smp = p.run("analysis.sample_grid", {"survey": lev_id, "grid": noise.id}, {"column_name": "ml_noise"})
sd = smp.output.data
trav = ~tie_mask(sd["line_type"], TIE_CODE)
theirs_ml = (sd[TIE].to_numpy(float) - sd[MICRO].to_numpy(float))[trav]  # what the contractor removed
ours_ml = sd["ml_noise"].to_numpy(float)[trav]
mm = np.isfinite(theirs_ml) & np.isfinite(ours_ml)
R["microlevelling"]["compare_removed_at_points"] = {
    "n": int(mm.sum()), "corr": float(np.corrcoef(theirs_ml[mm], ours_ml[mm])[0, 1]),
    "contractor_removed": stats(theirs_ml[mm]), "ours_removed": stats(ours_ml[mm])}
del sd, smp
save()

# Other microlevelling parameters against what the contractor removed (its method is not documented)
with step("microlevelling_scan"):
    grid = g.output
    fx, fy = (scan_x - grid.x0) / grid.dx, (scan_y - grid.y0) / grid.dy
    j0 = np.clip(np.floor(fx).astype(int), 0, grid.nx - 2)
    i0 = np.clip(np.floor(fy).astype(int), 0, grid.ny - 2)
    tx, ty = fx - j0, fy - i0

    def at_points(v):
        return ((1 - tx) * (1 - ty) * v[i0, j0] + tx * (1 - ty) * v[i0, j0 + 1] + (1 - tx) * ty * v[i0 + 1, j0]
                + tx * ty * v[i0 + 1, j0 + 1])

    variants = {}
    for factor in (2.0, 3.0, 4.0, 6.0):
        for limit in (None, 2.0):
            res = run_operation("corrections.microlevelling", {"grid": grid},
                                {**ML_P, "across_factor": factor, "amplitude_limit": limit})
            ours = at_points(res.outputs[1].values)
            m = np.isfinite(ours) & np.isfinite(scan_removed)
            variants[f"factor {factor:g}, limit {limit}"] = {
                "corr": float(np.corrcoef(ours[m], scan_removed[m])[0, 1]),
                "ours_rms": float(np.sqrt(np.mean(ours[m] ** 2))), "ours_max_abs": float(np.abs(ours[m]).max()),
                "rms_of_difference": float(np.sqrt(np.mean((ours[m] - scan_removed[m]) ** 2)))}
R["microlevelling"]["scan"] = {"points": int(scan.size),
                               "contractor_removed_rms": float(np.sqrt(np.nanmean(scan_removed ** 2))),
                               "variants": variants}
save()

# the same data levelled with the ties held fixed, for comparison
with step("levelling_ties_fixed_constant"):
    alt = run_operation("corrections.tie_line_levelling", {"survey": p.get(qc_id)},
                        {**LEV_P, "method": "ties_fixed_constant"})
R["levelling_ties_fixed_constant"] = {"report": alt.report, "warnings": alt.warnings}
del alt
save()

with step("recipe"):
    rp = p.save_recipe(OUT / "yathong_recipe.json", [final.id, noise.id])
R["recipe_steps"] = [s["operation"] for s in json.loads(rp.read_text())["steps"]]
R["raw_files_verified"] = p.verify_raw_files()
R["ids"] = {"raw": raw_id, "levelled": lev_id, "grid": g.output.id, "final": final.id, "noise": noise.id,
            "contractor_tie_grid": gt.output.id, "contractor_micro_grid": gm.output.id}
save()
print(json.dumps({"timings_s": TIMES}, indent=1))
print("done")
