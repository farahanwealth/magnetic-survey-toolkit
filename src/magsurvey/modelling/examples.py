"""Generators for the example datasets shipped with the documentation.

All example data are **synthetic** (computed from forward models with known
parameters), so they carry no licensing restrictions and the true answer is
known. Each file begins with a comment header stating that it is synthetic and
how it was made.

``ground``  – walking ground survey recorded as ABSOLUTE total field in local
              time (Europe/Vienna), with a base-station file for diurnal
              correction; includes deliberate spikes, missing values and
              malformed records to exercise import and QC.
``airborne`` – fixed-wing style survey (lines + ties) delivered as a Geosoft-style
              XYZ total-field ANOMALY with per-line level errors for tie-line
              levelling and microlevelling exercises.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from magsurvey.corrections.igrf import decimal_year, igrf
from magsurvey.io import crs as crsmod
from magsurvey.modelling.bodies import Block, Dyke, FaultStep, InducingField, Magnetization, Sphere, total_field
from magsurvey.modelling.synthetic import SurveyLayout, layout_points, synthetic_diurnal

GROUND_CRS = "EPSG:32633"  # WGS 84 / UTM zone 33N
GROUND_ORIGIN = (601000.0, 5207000.0)  # ~ lon 16.3 E, lat 47.0 N
GROUND_TZ = "Europe/Vienna"
GROUND_START = pd.Timestamp("2024-07-10 08:30:00", tz=GROUND_TZ)

AIR_CRS = "EPSG:32633"
AIR_ORIGIN = (560000.0, 5180000.0)


def ground_sources() -> list:
    return [
        # Depths are >= 2x the station spacing (5 m) so anomalies are adequately sampled.
        Sphere(east=180.0, north=260.0, depth=18.0, radius=6.0, magnetization=Magnetization(0.08)),
        Dyke(east=380.0, north=200.0, strike=35.0, length=500.0, thickness=5.0, depth_top=10.0,
             depth_extent=60.0, dip=75.0, magnetization=Magnetization(0.03)),
        Block(east=470.0, north=320.0, length=60.0, width=40.0, depth_top=12.0, depth_bottom=35.0,
              strike=0.0, magnetization=Magnetization(0.01, remanent_intensity=1.5,
                                                      remanent_inclination=-30.0, remanent_declination=170.0)),
    ]


def airborne_sources() -> list:
    return [
        FaultStep(east=4000.0, north=4000.0, strike=20.0, depth_top_right=300.0, depth_top_left=900.0,
                  thickness=1500.0, length=40000.0, extent=20000.0, magnetization=Magnetization(0.01)),
        Dyke(east=6500.0, north=4500.0, strike=135.0, length=9000.0, thickness=40.0, depth_top=150.0,
             depth_extent=2000.0, dip=80.0, magnetization=Magnetization(0.04)),
        Dyke(east=3000.0, north=2500.0, strike=60.0, length=5000.0, thickness=25.0, depth_top=120.0,
             depth_extent=1500.0, dip=90.0, magnetization=Magnetization(0.03)),
        Sphere(east=7500.0, north=1800.0, depth=600.0, radius=250.0, magnetization=Magnetization(0.05)),
    ]


def _header(lines: list[str], comment: str = "#") -> str:
    return "\n".join(f"{comment} {ln}" for ln in lines) + "\n"


def make_ground_example(out_dir: str | Path, seed: int = 42) -> dict[str, Path]:
    """Write ``ground_survey_raw.csv`` and ``base_station.csv``. Returns paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    lay = SurveyLayout(0, 600, 0, 400, line_spacing=20.0, station_spacing=5.0, line_direction="NS", height=2.0)
    df = layout_points(lay)
    n = len(df)
    # Times: 5 s per reading, 60 s to walk between lines
    dt = np.full(n, 5.0)
    new_line = np.r_[False, df["line"].to_numpy()[1:] != df["line"].to_numpy()[:-1]]
    dt[new_line] = 60.0
    t_utc = GROUND_START.tz_convert("UTC") + pd.to_timedelta(np.cumsum(dt) - dt[0], unit="s")
    e = df["x"].to_numpy() + GROUND_ORIGIN[0]
    nn = df["y"].to_numpy() + GROUND_ORIGIN[1]
    lon, lat = crsmod.transform(e, nn, GROUND_CRS, "EPSG:4326")
    ground_elev = 230.0 + 0.01 * df["x"].to_numpy()  # gentle slope
    h = ground_elev + 47.0 + lay.height  # ellipsoidal height ~ elevation + geoid (~47 m)
    years = decimal_year(t_utc)
    ig = igrf(lon, lat, h, years)
    centre = igrf(float(np.mean(lon)), float(np.mean(lat)), float(np.mean(h)), float(np.mean(years)))
    inducing = InducingField(float(centre["F"]), float(centre["I"]), float(centre["D"]))
    be, bn, bu = total_field(ground_sources(), df["x"].to_numpy(), df["y"].to_numpy(),
                             np.full(n, lay.height), inducing)
    Fe, Fn, Fu = ig["Y"], ig["X"], -ig["Z"]
    t_sec = (t_utc - pd.Timestamp("1970-01-01", tz="UTC")).total_seconds().to_numpy()
    diurnal = synthetic_diurnal(t_sec, amplitude_nt=25.0, seed=seed)
    total = np.sqrt((Fe + be) ** 2 + (Fn + bn) ** 2 + (Fu + bu) ** 2) + diurnal + rng.normal(0, 0.3, n)
    anomaly_true = np.sqrt((Fe + be) ** 2 + (Fn + bn) ** 2 + (Fu + bu) ** 2) - ig["F"]
    local = t_utc.tz_convert(GROUND_TZ)
    raw = pd.DataFrame({
        "Line": df["line"], "Station": df["station"],
        "Easting": np.round(e, 2), "Northing": np.round(nn, 2), "Elev_m": np.round(ground_elev + lay.height, 2),
        "Date": local.strftime("%Y-%m-%d"), "Time": local.strftime("%H:%M:%S"),
        "TMI_nT": np.round(total, 2),
    })
    tmi = raw["TMI_nT"].astype(object)
    spike_idx = rng.choice(n, 6, replace=False)
    for i in spike_idx:
        tmi.iloc[i] = round(float(raw["TMI_nT"].iloc[i]) + rng.choice([-1, 1]) * rng.uniform(60, 150), 2)
    miss_idx = rng.choice(np.setdiff1d(np.arange(n), spike_idx), 4, replace=False)
    for i in miss_idx:
        tmi.iloc[i] = "*"
    raw["TMI_nT"] = tmi
    lines_txt = raw.to_csv(index=False).splitlines()
    # deliberately malformed records (truncated lines) after the header
    for k, pos in enumerate((400, 1300, 2100)):
        parts = lines_txt[pos].split(",")
        lines_txt[pos] = ",".join(parts[:-2])
    header = _header([
        "SYNTHETIC DATA - generated by magsurvey.modelling.examples.make_ground_example (not observed).",
        "Absolute total magnetic field in nT; IGRF-14 main field + forward-modelled sources + synthetic diurnal + noise.",
        f"Coordinates: {GROUND_CRS} (WGS 84 / UTM 33N). Times: local time {GROUND_TZ}. Elev_m: sensor elevation above MSL.",
        "Contains deliberate spikes, missing values ('*') and 3 truncated records for QC exercises.",
        "Licence: CC0 1.0 (public domain dedication).",
    ])
    gpath = out / "ground_survey_raw.csv"
    gpath.write_text(header + "\n".join(lines_txt) + "\n")

    # Base station: 10 s sampling, starts 20 min before, ends 20 min after, 5-min gap
    t0 = t_utc.min() - pd.Timedelta(minutes=20)
    t1 = t_utc.max() + pd.Timedelta(minutes=20)
    bt = pd.date_range(t0, t1, freq="10s")
    gap = (bt > t0 + pd.Timedelta(minutes=95)) & (bt < t0 + pd.Timedelta(minutes=100))
    bt = bt[~gap]
    b_lon, b_lat = crsmod.transform(GROUND_ORIGIN[0] - 50, GROUND_ORIGIN[1] - 50, GROUND_CRS, "EPSG:4326")
    bsec = (bt - pd.Timestamp("1970-01-01", tz="UTC")).total_seconds().to_numpy()
    b_ig = igrf(float(b_lon), float(b_lat), 280.0, float(np.mean(years)))
    bvals = float(b_ig["F"]) + synthetic_diurnal(bsec, amplitude_nt=25.0, seed=seed) + rng.normal(0, 0.1, bt.size)
    base = pd.DataFrame({"DateTime": bt.tz_convert(GROUND_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                         "F_nT": np.round(bvals, 2)})
    bheader = _header([
        "SYNTHETIC DATA - base station for ground_survey_raw.csv (not observed).",
        f"Absolute total field (nT), local time {GROUND_TZ}, 10 s sampling, deliberate 5-minute gap.",
        "Licence: CC0 1.0.",
    ])
    bpath = out / "base_station.csv"
    bpath.write_text(bheader + base.to_csv(index=False))

    truth = pd.DataFrame({"Line": df["line"], "Station": df["station"], "anomaly_true_nT": anomaly_true,
                          "diurnal_nT": diurnal})
    tpath = out / "ground_survey_truth.csv"
    truth.to_csv(tpath, index=False)
    (out / "ground_example_parameters.json").write_text(json.dumps({
        "crs": GROUND_CRS, "origin": GROUND_ORIGIN, "time_zone": GROUND_TZ,
        "inducing_field": {"F": inducing.intensity_nt, "I": inducing.inclination, "D": inducing.declination},
        "sources": [s.to_dict() for s in ground_sources()], "noise_std_nT": 0.3,
        "spike_rows": sorted(int(i) for i in spike_idx), "missing_rows": sorted(int(i) for i in miss_idx),
        "seed": seed,
    }, indent=2))
    return {"survey": gpath, "base": bpath, "truth": tpath}


def make_airborne_example(out_dir: str | Path, seed: int = 7) -> dict[str, Path]:
    """Write ``airborne_lines.xyz`` (Geosoft-style, anomaly with level errors)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    lay = SurveyLayout(0, 10000, 0, 8000, line_spacing=200.0, station_spacing=20.0, line_direction="EW",
                       tie_spacing=2000.0, height=80.0)
    df = layout_points(lay)
    inducing = InducingField(48500.0, 63.0, 4.0)
    be, bn, bu = total_field(airborne_sources(), df["x"].to_numpy(), df["y"].to_numpy(), df["z"].to_numpy(),
                             inducing)
    tmi = be * inducing.direction[0] + bn * inducing.direction[1] + bu * inducing.direction[2]
    level = {}
    for lid, kind in df.groupby("line")["line_type"].first().items():
        level[lid] = rng.normal(0, 4.0 if kind == "line" else 1.0)
    offs = df["line"].map(level).to_numpy()
    obs = tmi + offs + rng.normal(0, 0.15, len(df))
    df["x"] += AIR_ORIGIN[0]
    df["y"] += AIR_ORIGIN[1]
    lines = [
        "/ SYNTHETIC DATA - generated by magsurvey.modelling.examples.make_airborne_example (not observed).",
        f"/ Total-field ANOMALY (nT, main field already removed) with per-line level errors. CRS {AIR_CRS}.",
        f"/ Inducing field F={inducing.intensity_nt} nT I={inducing.inclination} D={inducing.declination}. Licence: CC0 1.0.",
        "/ X Y Z MAG FID",
    ]
    for lid, blk in df.groupby("line", sort=False):
        lines.append(f"{'Tie' if blk['line_type'].iloc[0] == 'tie' else 'Line'} {lid}")
        for xx, yy, zz, mm, ff in zip(blk["x"], blk["y"], blk["z"], obs[blk.index], blk["station"]):
            lines.append(f"{xx:.1f} {yy:.1f} {zz:.1f} {mm:.3f} {ff}")
    path = out / "airborne_lines.xyz"
    path.write_text("\n".join(lines) + "\n")
    (out / "airborne_example_parameters.json").write_text(json.dumps({
        "crs": AIR_CRS, "origin": AIR_ORIGIN,
        "inducing_field": {"F": inducing.intensity_nt, "I": inducing.inclination, "D": inducing.declination},
        "sources": [s.to_dict() for s in airborne_sources()], "level_errors_nT": {str(k): v for k, v in level.items()},
        "noise_std_nT": 0.15, "seed": seed,
    }, indent=2))
    truth = pd.DataFrame({"line": df["line"], "station": df["station"], "tmi_true": tmi})
    truth.to_csv(out / "airborne_truth.csv", index=False)
    return {"survey": path}


def make_all_examples(out_dir: str | Path) -> dict[str, Path]:
    paths = make_ground_example(out_dir)
    paths.update({"airborne": make_airborne_example(out_dir)["survey"]})
    return paths


def make_example_project(root: str | Path, name: str = "Example project (synthetic)"):
    """Create a ready-to-process project from the synthetic examples.

    The three example files are generated in a temporary folder and imported
    with their correct declarations (the ground survey and base station as
    absolute total field recorded on Europe/Vienna clocks, the airborne survey as
    a total-field anomaly in WGS 84 / UTM 33N). Raw copies are kept in the
    project's ``raw/`` folder as for any import. ``root`` must be new or empty.
    """
    import tempfile

    from magsurvey.io import ImportSpec
    from magsurvey.project import Project

    project = Project.create(root, name, description="SYNTHETIC example data with a known answer, for learning.",
                             survey={"survey_type": "SYNTHETIC ground (walking) and airborne examples",
                                     "sensor_height_m": 2.0, "line_spacing_m": 20, "station_spacing_m": 5,
                                     "instrument": "synthetic"})
    with tempfile.TemporaryDirectory() as tmp:
        paths = make_all_examples(tmp)
        project.import_table(ImportSpec(
            path=str(paths["survey"]),
            roles=dict(x="Easting", y="Northing", field="TMI_nT", time="Time", elevation="Elev_m", line="Line",
                       station="Station"),
            crs=GROUND_CRS, field_kind="total_field", time_zone="Europe/Vienna", date_column="Date",
            time_kind="time_of_day", name="ground raw"))
        project.import_table(ImportSpec(path=str(paths["base"]), roles=dict(time="DateTime", field="F_nT"),
                                        field_kind="total_field", time_zone="Europe/Vienna", time_kind="datetime",
                                        name="base station"))
        project.import_table(ImportSpec(path=str(paths["airborne"]), roles={"x": "X", "y": "Y", "field": "MAG",
                                                                            "elevation": "Z", "station": "FID"},
                                        crs=GROUND_CRS, field_kind="anomaly", name="airborne lines"))
    return project
