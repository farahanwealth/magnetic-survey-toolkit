# Phase 0 — Research, Feasibility and Architecture

*Magnetic Survey Processing Toolkit (`magsurvey`)*
*Status: living document. Last revised at the end of the Phase 0–2 development session.*

This document records the critical assessment carried out before substantial code
was written, the decisions taken, and the reasoning behind them. It is written
so that a geophysics student can follow *why* the software is shaped the way it is.

---

## 1. Executive summary

A lightweight, open-source, Windows-first magnetic processing package is
**technically feasible** on ordinary CPU-only hardware for the survey sizes typical of
ground, UAV and small/medium airborne surveys (10³–10⁶ observations, grids up to
roughly 10⁶ nodes). The established algorithms (wavenumber-domain filters,
spherical-harmonic main-field synthesis, minimum-curvature gridding, tie-line
levelling, Euler deconvolution, prism forward modelling) are well documented in the
literature and can be implemented with NumPy/SciPy with traceable scientific
provenance.

The hard part is **not** the mathematics of individual filters. It is:

1. keeping track of *what a number means* (absolute total field vs. anomaly vs.
   derivative; which corrections have been applied; what datum/CRS/unit/time zone
   it is in);
2. making instability, edge effects and extrapolation *visible* instead of hiding
   them behind a pretty colour map;
3. validating results against independent references rather than "it ran".

The architecture below is designed around those three problems.

---

## 2. Critical assessment of the requirements

### 2.1 Important capabilities missing from the original requirements

| Missing capability | Why it matters | Decision |
|---|---|---|
| **Radially averaged power spectrum (RAPS)** (Spector & Grant, 1970) | The objective basis for choosing filter cut-offs, continuation heights and an estimate of ensemble source depths. Without it, users pick filter parameters by trial and error. | **Implemented** (Phase 2). |
| **Quantitative depth estimation**: Euler deconvolution (Reid et al., 1990), tilt-depth (Salem et al., 2007), spectral depth | Practising geophysicists are asked "how deep?" as often as "where?". Maps alone do not answer it. | Euler and spectral-slope depth **implemented**; tilt-depth **roadmapped**. |
| **Edge detection with a published algorithm** — maxima of total horizontal gradient (Blakely & Simpson, 1986) | "Boundary identification" needs a defined, reproducible method, not a visual impression. | **Implemented** (Phase 3). |
| **Ground-survey drift/loop correction** (base re-occupation) | Many student and small-company ground surveys use a *single* magnetometer and re-occupy a base point instead of running a continuous base station. Diurnal correction from a continuous base station alone does not serve them. | **Roadmapped** (Phase 3+). |
| **Observatory data import (IAGA-2002 format)** | When no local base station exists, INTERMAGNET observatory records are the usual fallback for diurnal correction (with the caveat that variation differs with distance from the observatory). | **Roadmapped**. |
| **Airborne-specific corrections**: lag (parallax), heading, post-flight compensation | Routine in airborne processing; omitting them produces chevron (herringbone) artefacts that microlevelling is then wrongly used to hide. | Lag correction **roadmapped**; heading correction requires cloverleaf calibration data and is **documented as a dependency**. |
| **Magnetic gradiometer data** (vertical/horizontal gradiometers) | Standard in UXO, archaeology and engineering. | **Roadmapped**. |
| **Display conventions of magnetic maps**: histogram-equalised colour stretch, sun shading | These are not cosmetics: histogram equalisation and shaded relief are how magnetic lineaments are actually seen in practice. | **Implemented** (Phase 1). |
| **Grid import** (GeoTIFF, Surfer/ESRI ASCII grids) | Much public magnetic data (national surveys) is released as grids, not point data. | GeoTIFF/ESRI ASCII/Surfer ASCII via GDAL (rasterio) **implemented and round-trip tested**. |
| **Survey acquisition metadata** (sensor type, sensor height, line direction, base-station location, sampling rate) | Needed for reports and for correct choice of corrections. | **Implemented** as project/dataset metadata. |
| **Noise metrics** (fourth difference; crossover statistics) | Industry-standard objective measures of data quality. | **Implemented**. |
| **2D/2.5D profile forward modelling** (Talwani-type polygons) | A core teaching and interpretation tool. | **Roadmapped**; 3D prisms and dipoles implemented first because they validate the grid transforms. |
| **Equivalent-source processing** | Handles irregular data and variable observation heights properly. | **Roadmapped** as an optional Harmonica-based module. |

### 2.2 Features that make the application genuinely useful to practising geophysicists

1. **Reproducibility and provenance** — every dataset knows its parents, the
   operation, the parameters, the software version and a content hash; a workflow
   can be exported as a JSON *recipe* and replayed. This is weak in many
   commercial workflows that rely on manual menu sequences.
2. **Scientific guardrails** — the software refuses to subtract IGRF from data
   flagged as an anomaly, refuses RTP without field parameters, warns at low
   inclination, and refuses to grid geographic coordinates with a metre cell size.
3. **Objective QC** — fourth-difference noise, spike detection by robust
   statistics, crossover statistics, sampling-interval and GPS-speed checks, all
   *flagging* rather than deleting.
4. **Validated transforms** — derivatives, continuation and RTP are validated
   against analytical forward models, so users can trust the numbers.
5. **Batch/automation** — the same engine runs from the GUI, the CLI and Python.
6. **Exports that keep metadata** — GeoTIFF with CRS, CSV with a JSON sidecar.

### 2.3 Scientifically challenging features (and how they are handled)

| Feature | Challenge | Handling |
|---|---|---|
| RTP at low magnetic latitude | The operator $1/\Theta_m\Theta_f$ becomes singular for wavenumbers perpendicular to declination as $I\to0$; noise is amplified enormously, producing N–S streaking. | Warnings below a configurable inclination; optional pseudo-inclination amplitude correction; RTE offered as the stable alternative; filter amplification reported. |
| Downward continuation | Ill-posed; amplifies noise by $e^{\lvert k\rvert h}$. | Implemented only with an explicit stabilising low-pass taper, mandatory warning, and maximum-gain report. |
| Remanent magnetisation | RTP/RTE assume a magnetisation direction; remanence violates it, and the direction is usually unknown. | Magnetisation direction exposed as a separate parameter; analytic signal and tilt offered as less direction-dependent alternatives; never "solved" automatically. |
| Tie-line levelling | Requires correct line/tie classification, robust intersection finding, and protection against geology being treated as level error. | Explicit line/tie designation, crossover table visible, several documented methods, residual crossover statistics reported. |
| Microlevelling | Cannot distinguish level errors from real geology parallel to flight lines (Minty, 1991). | Parameters exposed, removed-noise grid always produced for inspection. |
| Minimum-curvature gridding at scale | Pure-Python iterative solvers are slow for multi-million-node grids. | Sparse least-squares formulation solved with SciPy; documented size limits; block-reduction first. |
| Kriging | Requires variogram modelling; global kriging is $O(N^3)$. | Postponed; minimum curvature is the industry default for magnetic data. |
| Automated interpretation / "AI" | Non-uniqueness; risk of false certainty. | Only published, deterministic edge/depth methods in v1; any future AI module optional and labelled as a hypothesis generator. |
| Time handling | Mixed time zones, GPS vs. UTC time, midnight rollover. | Explicit time-zone declaration on import; everything stored in UTC; refusal to correct readings outside base-station coverage. |

### 2.4 Which existing libraries should be used

| Need | Library | Role | Justification |
|---|---|---|---|
| Arrays, FFT, sparse linear algebra, interpolation, KD-trees | **NumPy, SciPy** | core | Mature, BSD, wheels on Windows, CPU-only. |
| Tabular data and time handling | **pandas** | core | Time-zone aware datetimes, robust CSV parsing. |
| Coordinate reference systems | **pyproj** (PROJ) | core | Never invent coordinate transformations. |
| Efficient local data storage | **pyarrow** (Parquet) | core | Typed, compressed, preserves datetimes and dtypes exactly. |
| Plotting and publication export | **matplotlib** | core | PNG/SVG/PDF export, embeddable in Qt, widely understood. |
| GUI | **PySide6** (Qt for Python) | GUI extra | See §3. |
| Raster I/O (GeoTIFF, Surfer, ESRI ASCII, GXF via GDAL) | **rasterio** | optional extra | Bundles GDAL in Windows wheels. |
| Vector export (GeoPackage) | **pyogrio** | optional extra | GDAL/OGR vector writer without the Fiona/GeoPandas stack. |
| Independent test oracles | **Harmonica**, **ppigrf** | development only | Cross-validation of our FFT transforms, forward models and IGRF against independently written code. |
| Future: equivalent sources, inversion | Harmonica, SimPEG | optional | Avoid reimplementing large research codes. |

**Why not depend on Harmonica for the core FFT filters?** Harmonica's filters are
correct and well tested, but they operate on NaN-free `xarray` grids and leave
padding, gap-filling and edge-effect reporting to the user. For this application
those are exactly the parts users need help with. Each wavenumber operator is a few
lines; the value added here is the preparation, diagnostics and guardrails. Harmonica
also brings Numba, xarray, xrft and Verde, which is heavy for a lightweight
desktop application. Harmonica is therefore used **as an independent test oracle**.
Where it is installed, tests compare results against it.

**Why implement IGRF synthesis rather than depend on ppigrf?** The synthesis is
about 100 lines of well-documented mathematics using the *official* IAGA
coefficient file. Owning it lets us enforce validity-range checks (1900–2030),
vectorise per-reading dates, and keep it transparent for teaching. It is
cross-validated against ppigrf (an independent implementation) and against the
exact analytical field of an axial dipole.

**Why our own minimum-curvature gridder?** The reference implementation (GMT
`surface`) requires a GMT installation that is not pip-installable on Windows.
Verde's biharmonic spline is $O(N^2)$ in memory and infeasible for survey-sized
datasets. A sparse least-squares formulation of Briggs (1974) with the tension term
of Smith & Wessel (1990) is compact and testable.

### 2.5 Recommended architecture

See §4.

### 2.6 What the first usable version should contain

* Project creation; raw-file preservation with SHA-256 hash.
* CSV/TXT/XYZ import with delimiter/header detection, preview, column mapping,
  CRS and unit declaration, data-kind declaration (absolute field vs. anomaly).
* QC flags (missing, duplicates, spikes, spacing, sampling, GPS speed).
* Survey location map, profile viewer, gridded anomaly map with contours.
* Export to CSV (+ JSON metadata sidecar), XYZ, GeoTIFF, PNG/SVG/PDF.
* Processing history visible in the GUI.

### 2.7 What should be postponed

Kriging; heading/compensation corrections (need calibration data); 2.5D polygon
modelling; equivalent sources; inversion; automated lineament vectorisation;
AI-assisted interpretation; grid merging/suturing; drape/variable-height
continuation; packaging as a signed Windows installer.

### 2.8 How this application is distinguished from existing software

| | Commercial suites (e.g. Oasis montaj, INTREPID) | Libraries (Harmonica/Verde, PyGMT) | **magsurvey** |
|---|---|---|---|
| Cost | High licence cost | Free | Free (BSD-3) |
| GUI workflow | Yes | No (code only) | Yes |
| Provenance & replayable recipes | Partly (scripts/journals) | User's responsibility | Built in: every dataset carries lineage + parameters + hashes |
| Scientific guardrails | Experience-dependent | User's responsibility | Enforced data-kind state machine |
| Transparent validation | Proprietary | Unit tests | Validation report with stated tolerances |
| Teaching material | Training courses | API docs | Theory notes per module + synthetic model lab |

The aim is not to out-feature commercial suites; it is to be the **trustworthy,
transparent, free** option for students, researchers and small organisations, and a
clean engine that others can extend.

---

## 3. Technology-stack evaluation (GUI)

| Criterion | **PySide6 (Qt)** | PyQt6 | Streamlit | Web app (FastAPI + JS) |
|---|---|---|---|---|
| Licence | LGPL-3 — permits permissive/commercial apps | GPL-3 or paid commercial | Apache-2 | varies |
| Offline desktop on Windows | Native | Native | Runs a local server + browser | Local server + browser |
| Stateful interactive workflow (cursor read-out, linked views, long-running jobs) | Excellent | Excellent | Poor (script re-runs on every interaction) | Good, but two languages |
| Large tables (10⁶ rows) | Virtualised `QTableView` | Same | Slow | Needs custom work |
| Packaging | PyInstaller/Briefcase | Same | Awkward | Awkward |
| Maintainability for a Python geophysicist | Good | Good | Very good for demos | Requires JS skills |

**Decision: PySide6 + matplotlib (QtAgg).** Streamlit is excellent for dashboards
but its re-run-on-every-interaction model is a poor fit for a stateful processing
workspace with background jobs and large tables. PyQt6 is technically equivalent
but its GPL licence would force GPL on derivatives, which conflicts with the stated
future commercial possibilities. matplotlib is used for maps because the same code
produces the on-screen map and the publication/report figure.

The GUI is an optional extra (`pip install magsurvey[gui]`); the engine has no Qt
dependency, so it can be used from Jupyter, scripts, the CLI or a future web service.

---

## 4. Architecture

```
┌──────────────────────── Interfaces ────────────────────────┐
│  GUI (PySide6)      CLI (magsurvey ...)      Python API      │
└──────────────┬──────────────────┬─────────────────┬─────────┘
               │                  │                 │
┌──────────────▼──────────────────▼─────────────────▼─────────┐
│  Project layer: Project, dataset registry, storage, history, │
│  recipes (replayable pipelines), reports                      │
└──────────────┬───────────────────────────────────────────────┘
               │ calls registered Operations (name, version, typed params)
┌──────────────▼───────────────────────────────────────────────┐
│  Operation registry (core/operations.py)                      │
│   - parameter specs drive GUI forms automatically             │
│   - preconditions enforce scientific guardrails               │
└──────────────┬───────────────────────────────────────────────┘
               │
┌──────────────▼───────────────────────────────────────────────┐
│  Scientific engine (pure functions on NumPy/pandas)           │
│   io/  qc/  corrections/  gridding/  transforms/              │
│   modelling/  interpretation/  viz/                           │
└──────────────┬───────────────────────────────────────────────┘
               │
┌──────────────▼───────────────────────────────────────────────┐
│  Data model (core/dataset.py): SurveyDataset, GridDataset,    │
│  FieldKind, ColumnRoles, Provenance                           │
└──────────────────────────────────────────────────────────────┘
```

### 4.1 Key design decisions

1. **Immutable datasets.** An operation never mutates its input; it returns a new
   dataset with a `Provenance` record (parent IDs, operation, parameters, time,
   software version). The raw file is copied byte-for-byte into the project and
   hashed. *Implication:* disk use grows with processing steps; in exchange,
   nothing can be silently overwritten.
2. **`FieldKind` state machine.** Each dataset declares what its values *are*:
   `TOTAL_FIELD` (absolute, includes main field), `ANOMALY` (main field removed),
   `REGIONAL`, `RESIDUAL`, `DERIVED` (a transform such as a derivative, with its own
   units), `SYNTHETIC` origin flag, and a set of applied corrections. Operations
   declare preconditions against it. *Implication:* users must answer the "what is
   this?" question at import — deliberately.
3. **Parameter specs as data.** Each operation declares typed parameters (name,
   type, default, bounds, unit, help text). The GUI builds forms from them, the CLI
   validates recipes with them, and the history stores them. *Implication:* adding a
   new method needs no GUI code.
4. **Engine functions are plain NumPy functions.** The registry wraps them. They
   can be unit-tested against analytical solutions without any project or GUI.
5. **Canonical internal conventions** (documented in `docs/theory/conventions.md`):
   x = easting, y = northing, z = **up** for geometry; field values in nT; times
   in UTC; grids node-registered with row 0 at the *south* edge.

### 4.2 Project format

```
MyProject/
  project.json        # metadata, dataset registry, processing history (human-readable)
  raw/                # byte-identical copies of imported files (+ SHA-256 in project.json)
  datasets/<id>.parquet + <id>.json   # point/line datasets with metadata
  grids/<id>.npz      + <id>.json     # grids (exact float64) with metadata
  exports/  reports/
```

JSON for metadata (diff-able, readable decades from now), Parquet/NPZ for numbers
(exact, compact). No database: a folder is easier for students to understand,
back up and share.

---

## 5. Proposed user interface

```
┌ Menu: File  Data  Process  View  Help ───────────────────────────────────┐
├──────────────┬──────────────────────────────────────┬────────────────────┤
│ Project      │  [Map] [Table] [Profile] [Spectrum]  │ Processing toolbox │
│  ▸ Raw       │                                      │  ▸ Quality control │
│    survey.csv│        map canvas with toolbar,      │  ▸ Corrections     │
│  ▸ Derived   │        colour bar, scale bar,        │  ▸ Gridding        │
│    diurnal.. │        north arrow, cursor read-out  │  ▸ Transforms      │
│  ▸ Grids     │                                      │  ▸ Filters         │
│    tmi_mc    │                                      │  ▸ Interpretation  │
│              │                                      │  ▸ Modelling       │
│ Dataset info │                                      │ ── parameters ──   │
│ (kind, CRS,  │                                      │ auto-generated form│
│  units, prov)│                                      │ [Run]              │
├──────────────┴──────────────────────────────────────┴────────────────────┤
│ Messages / warnings  |  Processing history                                │
└ Status: x=…  y=…  value=… nT ────────────────────────────────────────────┘
```

---

## 6. Dependencies

Runtime core: `numpy`, `scipy`, `pandas`, `pyproj`, `pyarrow`, `matplotlib`.
GUI extra: `PySide6`. Geo extra: `rasterio`, `pyogrio`.
Development: `pytest`, `harmonica` and `ppigrf` (test oracles).
All are available as Windows wheels; none needs a GPU or a compiler.

---

## 7. Risk register

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | Sign/convention error in a transform (e.g. vertical derivative sign, RTP direction) | Medium | High (wrong interpretation) | Conventions document; analytical-solution tests; cross-checks against Harmonica |
| R2 | Users apply IGRF to already-reduced data | High | High | `FieldKind` guardrail; corrections registry per dataset |
| R3 | Wrong CRS/datum assumed | High | High | No silent defaults; CRS required for geographic operations; lon/lat range validation |
| R4 | Time-zone errors in diurnal correction | Medium | High | Explicit time-zone at import; UTC storage; coverage checks |
| R5 | Edge effects / extrapolation misread as geology | High | Medium | Blanking by distance to data; padding/taper diagnostics; edge-zone reporting |
| R6 | Instability (RTP low latitude, downward continuation) | High at low latitudes | High | Warnings; amplification reporting; RTE/AS alternatives |
| R7 | Minimum-curvature solver too slow/memory-hungry for very large grids | Medium | Medium | Size warnings; block reduction; documented limits; future multigrid |
| R8 | GUI grows into non-functional placeholders | Medium | Medium | GUI generated from the operation registry; only registered operations appear |
| R9 | Python 3.14 / dependency wheel availability changes | Low | Medium | Pinned minimum versions; CI on Windows |
| R10 | File-format "compatibility" over-claimed | Medium | Medium | Formats marked *tested* only with round-trip/reference-file tests; others marked *experimental* |
| R11 | IGRF SV extrapolation after 2025 degrades (geomagnetic jerk reported in 2024) | Certain over time | Low–Medium | Warn when dates use the predictive SV segment; update to IGRF-15 when released |
| R12 | Over-confident interpretation | Medium | High | Interpretation outputs labelled; non-uniqueness statements in reports |

---

## 8. Prioritised development roadmap

The original phase plan was reorganised for two technical reasons:

* **Forward modelling moved from Phase 3 to Phase 1–2.** Analytical/forward-model
  fields are the *test oracle* for every Phase 2 transform. Without them, the
  transforms cannot be validated.
* **Provenance/history moved from Phase 4 to Phase 1.** Retrofitting provenance
  onto an engine that already mutates data is error-prone; it must be foundational.

| Phase | Content | Status (end of first development session) |
|---|---|---|
| 0 | Research, architecture, risk register, references | Done (this document) |
| 1 | Data model, provenance, project format; CSV/TXT/XYZ import with sniffing, mapping, CRS, units; QC flags; dipole/prism forward models; maps, profiles; CSV/XYZ/GeoPackage/GeoTIFF/figure export; GUI | Done, tested |
| 2 | Diurnal correction; IGRF-14; gridding (nearest, linear, cubic, IDW, minimum curvature + blanking); FFT preparation; derivatives; continuation; filters; RAPS; regional–residual; analytic signal, tilt, theta | Done, validated (docs/VALIDATION.md) |
| 3 | RTP/RTE; tie-line levelling; microlevelling; Euler deconvolution; edge detection; synthetic bodies and surveys | Done (first versions, validated on synthetics only) |
| 4 (part) | Reproducible projects and recipes, processing history, HTML/PDF reports, documentation, CLI | Done |
| 4 (rest) | Windows installer, user testing with students, performance tuning for > 10⁶-node grids, documentation website | Planned (docs/ROADMAP.md) |
| 3+ | Base re-occupation drift; IAGA-2002 import; lag correction; tilt-depth; 2.5D modelling; equivalent sources (Harmonica); kriging (optional); 3-D surface view | Planned |

**Since then** (the 0.2 work; details in the [changelog](../CHANGELOG.md) and
[VALIDATION.md](VALIDATION.md)):

- From row 3+, base re-occupation drift, IAGA-2002 import and lag correction are done.
  ASEG-GDF2 import was added.
- Phase 3: tie-line levelling and microlevelling have been run on two real surveys,
  USGS Santa Fe East and Geoscience Australia's Yathong, and compared with the
  contractors'. A robust network levelling was added.
- Phase 4 (rest), performance: ASEG-GDF2 files of tens of millions of records are read
  in chunks, and gridding has been timed on 21.8 million points. The installer, user
  testing with students and the website are still planned.

- Phase 3 is complete. Its last items were added later:
  - **advanced interpolation:** ordinary kriging with a fitted variogram and a
    standard-deviation grid (checked against PyKrige), and equivalent sources that
    use the readings' heights (checked against Harmonica);
  - **3-D visualisation:** a 3-D tab showing a grid as relief, Euler depth estimates
    below their grid, and a survey's readings at their elevations.

*3-D surface visualisation was first postponed:* matplotlib 3-D surfaces are slow
and a surface alone adds little over shaded relief. It was built once it had a
purpose beyond the surface: showing depth estimates under the anomaly that produced
them. It is drawn on the graphics card with PyVista/VTK, with the matplotlib view
kept for computers without OpenGL 3.2.

*Essential* = Phases 1–2. *Advanced/optional* = Phase 3+.
