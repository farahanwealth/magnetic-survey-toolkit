# Magnetic Survey Processing Toolkit (`magsurvey`)

An open-source, Windows-friendly application and Python library for **importing,
quality-controlling, correcting, gridding, transforming and interpreting magnetic
survey data** — with complete processing provenance and validated algorithms.

> **Status: 0.1.0 (alpha).** The scientific engine is tested against analytical
> solutions and independent implementations (see [docs/VALIDATION.md](docs/VALIDATION.md)).
> The desktop interface was redesigned for ease of use; it is tested automatically
> but has not yet had a usability study, and has not been tested on real
> commercial survey deliverables. Please report issues.

![The workspace: workflow rail, datasets, data passport, map and the operation panel with suggested next steps](docs/images/gui_workspace.png)

## Why another magnetic package?

| | |
|---|---|
| **Free and lightweight** | Runs on ordinary CPU-only Windows laptops; pip-installable; no licence server. |
| **Provenance first** | Raw files are copied byte-for-byte and hashed. Every dataset records the operation, parameters, software version and parents that produced it. Whole workflows export as JSON *recipes* that replay bit-identically. |
| **Scientific guardrails** | Each dataset declares what its numbers are (absolute total field, anomaly, residual, derived). The software refuses to remove the main field twice, refuses RTP of an absolute field, never extrapolates diurnal corrections, never guesses a CRS, unit or time zone, and warns at low magnetic latitude. |
| **Honest output** | Grid nodes far from data are blanked. FFT gap filling and instability gains are reported. Interpretation outputs are labelled as estimates. |
| **Teaching quality** | Every method has theory notes with equations, assumptions, limitations and validation ([docs/theory](docs/theory)). A synthetic-model lab makes every effect reproducible. |
| **Guided, not automatic** | The interface follows the processing chain, shows what each dataset *is* (field kind, CRS, corrections applied), suggests the sensible next step with the reason, and explains every operation (when to use it, pitfalls, how to check the result). Nothing is run or declared for you. |
| **One engine, three interfaces** | Desktop GUI (PySide6), command line, and a plain Python API usable in Jupyter. |

## Features (0.1.0)

| Area | Implemented |
|---|---|
| Import | CSV/TXT/XYZ (delimiter and header sniffing; Geosoft-style `Line`/`Tie` tags; malformed, missing, non-numeric, duplicate and sentinel reporting; unit conversion; time zones and midnight rollover); GeoTIFF, ESRI ASCII and Surfer ASCII grids (GDAL) |
| QC | Spikes (median-of-3 residual, Hampel), fourth-difference noise, duplicates, gaps, sampling intervals, time reversals, GPS speed, line identification and line/tie classification — flags only, nothing deleted |
| Corrections | Diurnal (base station, explicit datum, no extrapolation); IGRF-14 main-field removal; tie-line levelling (3 methods, crossover table); microlevelling |
| Gridding | Minimum curvature with tension, linear, cubic, IDW, nearest; automatic cell-size suggestion; blanking by distance to data |
| Transforms | ∂/∂x, ∂/∂y, vertical derivatives, THD, analytic signal, tilt, tilt-THD, theta map; upward and stabilised downward continuation; RTP (with pseudo-inclination option), RTE; Butterworth/Gaussian low-, high- and band-pass; directional filter; regional–residual (robust polynomial, continuation, wavelength) |
| Analysis | Radially averaged power spectrum and spectral depth; grid differences; profiles; grid sampling |
| Interpretation aids | Euler deconvolution; horizontal-gradient maxima (edge detection) |
| Modelling | Dipole, sphere, prism, block, dipping dyke, sill, fault step; synthetic surveys and grids (labelled SYNTHETIC) |
| Output | CSV + JSON metadata, Geosoft-style XYZ, GeoPackage, GeoTIFF/ASC/GRD, PNG/SVG/PDF figures, HTML and PDF processing reports, replayable recipes |

## Installation (Windows, macOS, Linux)

Requires Python ≥ 3.10.

```bash
git clone https://github.com/farahanwealth/magnetic-survey-toolkit.git
cd magnetic-survey-toolkit
python -m venv .venv
.venv\Scripts\activate            # Windows  (source .venv/bin/activate on macOS/Linux)
pip install -e ".[gui,geo]"      # engine + desktop GUI + GeoTIFF/GeoPackage support
```

Optional, for running the full test suite with independent oracles:
`pip install -e ".[gui,geo,dev]"`.

## Quick start

### Desktop application

```bash
magsurvey-gui            # or: magsurvey gui ./my_project
```

1. On the start page choose **Example project** (synthetic ground and airborne
   surveys, already imported with their declarations), or **New project**.
2. **Import data** (or drop a CSV/TXT/XYZ file on the window): column roles,
   no-data markers and the CRS of longitude/latitude columns are filled in for you
   to check; declare what the values are; the live checklist says when it is ready.
3. Select a dataset. The panel on the right shows the **suggested next steps** with
   their reasons, and the operations of the current stage. Open one, read its
   **Learn** notes if needed, and click **Run**. **Ctrl+K** finds any operation by
   name or abbreviation (rtp, igrf, tilt, euler…).

A full walkthrough is in [docs/USER_GUIDE.md](docs/USER_GUIDE.md).

### Command line

```bash
magsurvey examples data
magsurvey new proj --name "Airborne demo"
magsurvey import proj data/airborne_lines.xyz --roles x=X,y=Y,field=MAG,elevation=Z --crs EPSG:32633 --kind anomaly --name air
magsurvey run proj corrections.tie_line_levelling --input survey=air --param method=network_least_squares
magsurvey run proj gridding.grid --input "survey=air | levelled" --param cell_size=50
magsurvey report proj --pdf
magsurvey ops                      # list every operation
magsurvey describe transforms.reduce_to_pole
```

### Python

```python
from magsurvey.project import Project
from magsurvey.io import ImportSpec

p = Project.create("proj", "Ground survey")
raw = p.import_table(ImportSpec(path="data/ground_survey_raw.csv",
        roles=dict(x="Easting", y="Northing", field="TMI_nT", time="Time", line="Line"),
        crs="EPSG:32633", field_kind="total_field", time_zone="Europe/Vienna",
        date_column="Date", time_kind="time_of_day")).output
grid = p.run("gridding.grid", {"survey": raw.id}, {"cell_size": 2.5}).output
```

See [examples/tutorial_python.py](examples/tutorial_python.py) for the complete workflow.

## Conventions (summary)

x = easting, y = northing, z = **up**; inclination positive **down**; field values in
**nT**; times stored in **UTC** when a time zone is declared. The vertical derivative is
the derivative with respect to **depth** (positive over positive anomalies). Grids are
node-registered with row 0 at the south. Details: [docs/theory/conventions.md](docs/theory/conventions.md).

## Validation

Validation covers 171 automated tests. Highlights from measured results:

- Prism model vs Harmonica: agreement to 1e-14.
- Vertical derivative, upward continuation and RTP vs analytical fields: errors below 1% of peak.
- IGRF-14 vs ppigrf: within 0.0003 nT at model epochs.
- The full raw-data correction chain recovers a known anomaly to the noise level.

See [docs/VALIDATION.md](docs/VALIDATION.md) for every test, tolerance and justification.

## Documentation

- [Phase 0 assessment, architecture and risk register](docs/PHASE0_ASSESSMENT.md)
- [Theory notes](docs/theory/) — one per module, written for geophysics students
- [User guide](docs/USER_GUIDE.md) · [Validation](docs/VALIDATION.md) · [References](docs/REFERENCES.md) · [Roadmap](docs/ROADMAP.md)

## Scientific responsibility

Potential-field interpretation is non-unique. This software performs mathematical
processing and provides interpretation *aids* (edges, depth estimates) under stated
assumptions. It does not identify lithologies, deposits or structures; that
requires geological judgement and independent evidence.

## Licence

BSD 3-Clause (see [LICENSE](LICENSE)). It is compatible with the scientific Python
ecosystem and permits both academic and commercial use. PySide6 is LGPL-3: if you
distribute a frozen executable, ship Qt as separate shared libraries so it can be
replaced.

## Author

Developed by Joseph Ogooluwafarahan

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first. In particular, new
algorithms need a traceable reference and a validation test.
