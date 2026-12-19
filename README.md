# Magnetic Survey Processing Toolkit (`magsurvey`)

An open-source, Windows-friendly application and Python library for **importing,
quality-controlling, correcting, gridding, transforming and interpreting magnetic
survey data** — with complete processing provenance and validated algorithms.

> **Status: 0.2.0 (alpha).** The scientific engine is tested against analytical
> solutions and independent implementations (see [docs/VALIDATION.md](docs/VALIDATION.md)).
> It has also been run on real public data: raw airborne line data from a USGS
> survey were processed end to end and compared with the published grid, and a survey
> over a mined orebody was inverted and compared with the mine maps. The
> desktop interface was redesigned for ease of use. It is tested automatically but
> has not yet had a usability study. Please report issues.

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

## Features (0.2.0; the [CHANGELOG](CHANGELOG.md) lists what is new in each version)

| Area | Implemented |
|---|---|
| Import | CSV/TXT/XYZ (delimiter and header sniffing; Geosoft-style `Line`/`Tie` tags; malformed, missing, non-numeric, duplicate and sentinel reporting; unit conversion; time zones and midnight rollover); **ASEG-GDF2** line data (`.dfn` definitions; files of tens of millions of records read in chunks, chosen columns only); **Geosoft** (Oasis montaj) databases (`.gdb`) and binary grids (`.grd`), without Oasis montaj; **IAGA-2002** observatory files; GeoTIFF, ESRI ASCII and Surfer grids (ASCII, Surfer 6 and 7 binary; GDAL); a check of the declared CRS against the file's own longitude/latitude, down to datum offsets of a metre |
| QC | Spikes (median-of-3 residual, Hampel), fourth-difference noise (with the rounding floor of the values), duplicates, gaps, sampling intervals, time reversals, GPS speed, missing GPS fixes at (0, 0), line identification and line/tie classification — flags only, nothing deleted |
| Corrections | Diurnal (base station, observatory or a base column; explicit datum, no extrapolation); drift from base loops; lag (parallax); IGRF-14 main-field removal; tie-line levelling (4 methods including robust network adjustment; crossover and per-tie tables); microlevelling |
| Gridding | Minimum curvature with tension, linear, cubic, IDW, nearest; **ordinary kriging** with a fitted variogram, cross-validation and a standard-deviation grid; **equivalent sources** that use the readings' heights and grid at any height; automatic cell-size suggestion; blanking by distance to data; traverse lines only |
| Transforms | ∂/∂x, ∂/∂y, vertical derivatives, THD, analytic signal, tilt, tilt-THD, theta map; upward and stabilised downward continuation; RTP (with pseudo-inclination option), RTE; Butterworth/Gaussian low-, high- and band-pass; directional filter; regional–residual (robust polynomial, continuation, wavelength) |
| Analysis | Radially averaged power spectrum and spectral depth; grid differences; profiles; grid sampling |
| Interpretation aids | Euler deconvolution; horizontal-gradient maxima (edge detection) |
| Modelling | **Profile models**: draw bodies in a section, 2-D or with ends (2¾-D), induced and remanent, see their anomaly change as you drag, and fit susceptibility, position or shape; **3-D susceptibility inversion** of a grid; dipole, sphere, prism, block, dipping dyke, sill, fault step; synthetic surveys and grids (labelled SYNTHETIC) |
| Visualisation | Maps (the standard aeromagnetic colour scale or perceptually uniform ones, contours, shaded relief), line and grid profiles, comparison views; **3D views** on the graphics card (PyVista/VTK): a grid as lit relief, Euler depth estimates below their grid, a survey's lines at their elevations, the cells of a 3-D model, with the value under the mouse; depth slices and vertical sections |
| Output | CSV + JSON metadata, Geosoft-style XYZ, GeoPackage, GeoTIFF/ASC/GRD, 3-D models as UBC-GIF mesh, CSV or VTK, PNG/SVG/PDF figures, HTML and PDF processing reports, replayable recipes |

## Download the Windows application

No Python needed: from the [Releases page](https://github.com/farahanwealth/magnetic-survey-toolkit/releases),
download `magsurvey-<version>-windows-x64.zip`, unzip the whole folder and double-click
`magsurvey-gui.exe`.

- Windows SmartScreen may warn, because the program is not code-signed yet: click
  *More info*, then *Run anyway*.
- `magsurvey.exe selftest`, in the same folder, checks the installation.
- `README_FIRST.txt` in the folder explains the rest.

## Installation as a Python package (Windows, macOS, Linux)

Requires Python ≥ 3.10.

```bash
git clone https://github.com/farahanwealth/magnetic-survey-toolkit.git
cd magnetic-survey-toolkit
python -m venv .venv
.venv\Scripts\activate            # Windows  (source .venv/bin/activate on macOS/Linux)
pip install -e ".[gui,geo,viz3d]"   # engine + desktop GUI + GeoTIFF/GeoPackage + 3D views on the graphics card
```

Optional, for running the full test suite with independent oracles:
`pip install -e ".[gui,geo,viz3d,dev]"`.

## Quick start

### Desktop application

```bash
magsurvey-gui            # or: magsurvey gui ./my_project
```

1. On the start page choose **Example project** (synthetic ground and airborne
   surveys, already imported with their declarations), or **New project**.
2. **Import data** (or drop a CSV, TXT, XYZ or Geosoft GDB file on the window): column roles,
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
magsurvey run proj corrections.tie_line_levelling --input survey=air --param method=network_robust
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

Validation covers 432 automated tests. Highlights from measured results:

- Prism model vs Harmonica: agreement to 1e-14.
- Vertical derivative, upward continuation and RTP vs analytical fields: errors below 1% of peak.
- IGRF-14 vs ppigrf: within 0.0003 nT at model epochs.
- The full raw-data correction chain recovers a known anomaly to the noise level.
- Profile bodies vs the prism formula: agreement to 2e-15; a body with sloping
  sides vs a staircase of Harmonica prisms: 7e-7 with 400 steps, shrinking as they get finer.
- 3-D inversion of a known block: always at the right place on the map, but 9–36 m too
  deep and with 1.4–2.7 times the true amount. The program says so with every result.
- Real data, 3-D inversion over the Pea Ridge orebody (USGS survey, Missouri), with criteria fixed
  beforehand: 155 m from the mapped ore and on its strike in all 12 runs. With the default data error it
  came out too deep, which the program points out; with the error measured on the tie lines it was inside
  the known range. The body's width and susceptibility could not be recovered
  ([details](examples/usgs_pea_ridge/README.md)).
- Real data, a USGS Geosoft database (2.9 million records, 27 channels) and 13 Geosoft
  grids: every value equals the CSV and GeoTIFF files that the USGS publishes beside them.
- Real data, USGS Santa Fe East helicopter survey: the raw line data were processed
  end to end. The final grid matches the published USGS grid to a std of 3.3 nT
  about a constant, with a correlation of 0.9996.
- Real data, Geoscience Australia's Yathong survey (24 million records, 7.7 GB): read
  in chunks, levelled with 29 957 crossovers, gridded and microlevelled. The
  toolkit's levelling matches the contractor's to 0.03 nT per line, and the
  levelled grids agree to 0.026 nT about a constant. The microlevellings differ
  (0.43 nT std), as microlevellings by different methods do.

![Santa Fe East: the toolkit's final grid, the USGS grid and their difference](docs/images/sfe_validation.png)

See [docs/VALIDATION.md](docs/VALIDATION.md) for every test, tolerance and justification.

## Documentation

- [Phase 0 assessment, architecture and risk register](docs/PHASE0_ASSESSMENT.md)
- [Theory notes](docs/theory/) — one per module, written for geophysics students
- [User guide](docs/USER_GUIDE.md) · [Validation](docs/VALIDATION.md) · [References](docs/REFERENCES.md) · [Roadmap](docs/ROADMAP.md) · [User testing](docs/user_testing/README.md)

## Scientific responsibility

Potential-field interpretation is non-unique. This software performs mathematical
processing and provides interpretation *aids* (edges, depth estimates) under stated
assumptions. Models and inversions show *one* distribution of magnetisation that
explains the data; others do so equally well. It does not identify lithologies,
deposits or structures; that requires geological judgement and independent evidence.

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
