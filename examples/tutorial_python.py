"""End-to-end tutorial: raw ground magnetic survey -> processed maps and report.

Run from the repository root:

    python examples/tutorial_python.py [output_folder]

Every step is recorded in the project history; the final recipe can be replayed.
All data are SYNTHETIC (see examples/README.md).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from magsurvey.io import ImportSpec
from magsurvey.modelling.examples import make_ground_example
from magsurvey.project import Project
from magsurvey.reporting import write_html_report

out = Path(sys.argv[1] if len(sys.argv) > 1 else "tutorial_output")
data = out / "data"
paths = make_ground_example(data)  # synthetic raw survey + base station + truth
project = Project.create(out / "project", "Tutorial ground survey",
                         survey={"survey_type": "ground (walking), SYNTHETIC", "sensor_height_m": 2.0,
                                 "line_spacing_m": 20, "station_spacing_m": 5, "instrument": "synthetic"})

# 1. Import — every declaration is explicit
survey = project.import_table(ImportSpec(
    path=str(paths["survey"]),
    roles=dict(x="Easting", y="Northing", field="TMI_nT", time="Time", elevation="Elev_m", line="Line",
               station="Station"),
    crs="EPSG:32633", field_kind="total_field", time_zone="Europe/Vienna", date_column="Date",
    time_kind="time_of_day", name="ground raw")).output
base = project.import_table(ImportSpec(path=str(paths["base"]), roles=dict(time="DateTime", field="F_nT"),
                                       field_kind="total_field", time_zone="Europe/Vienna",
                                       time_kind="datetime", name="base station")).output

# 2. Quality control (flags only) and explicit editing of spikes
qc = project.run("qc.run_checks", {"survey": survey.id}, {"max_speed": 3.0})
print("QC flags:", qc.report["flag_counts"])
edited = project.run("qc.apply_flags", {"survey": qc.output.id}, {"flag_columns": "qc_spike"}).output

# 3. Corrections: diurnal, then main field (IGRF-14)
dc = project.run("corrections.diurnal", {"survey": edited.id, "base": base.id}, {})
print("Diurnal:", dc.warnings)
anom = project.run("corrections.igrf_removal", {"survey": dc.output.id},
                   {"height_reference": "mean_sea_level"}).output

# Compare with the known synthetic truth (possible only because the data are synthetic)
truth = pd.read_csv(paths["truth"])
m = anom.data.merge(truth, on=["Line", "Station"])
d = (m["anomaly_nT"] - m["anomaly_true_nT"]).dropna()
print(f"Recovered anomaly vs truth: constant offset {d.median():.2f} nT (base datum), "
      f"scatter {np.std(d - d.median()):.3f} nT (noise level ~0.32 nT)")

# 4. Gridding and field parameters
grid = project.run("gridding.grid", {"survey": anom.id}, {"cell_size": 2.5, "blank_distance": 15.0}).output
fp = project.run("corrections.igrf_parameters", {"survey": anom.id}, {}).report
print(f"IGRF: I = {fp['inclination_deg']:.2f} deg, D = {fp['declination_deg']:.2f} deg")

# 5. Transforms and interpretation aids
rtp = project.run("transforms.reduce_to_pole", {"grid": grid.id},
                  {"inclination": fp["inclination_deg"], "declination": fp["declination_deg"]}).output
project.run("enhancement.analytic_signal", {"grid": grid.id}, {})
project.run("enhancement.tilt_derivative", {"grid": rtp.id}, {})
project.run("transforms.vertical_derivative", {"grid": rtp.id}, {})
eu = project.run("interpretation.euler", {"grid": rtp.id},
                 {"structural_index": 3, "window": 12, "observation_height": 2.0})
print("Euler solutions accepted:", eu.report["solutions_accepted"])

# 6. Notes, report and recipe
project.notes = ("Hypothesis (interpreter): the NE-trending linear high is consistent with a steeply dipping, "
                 "thin magnetic body; other source geometries are possible.")
print("Report:", write_html_report(project))
print("Recipe:", project.save_recipe(out / "recipe.json"))
