# Roadmap

Priorities follow user value and scientific risk. Every item needs a reference and a
validation test before it is marked done.

## 0.2 — field-data readiness (released as 0.2.0)

Done (see the changelog and `docs/VALIDATION.md`):

- ~~Real public survey deliverables~~: the USGS Santa Fe East raw line data processed
  end to end and compared with the published grid; the ten ASEG-GDF2 example file
  sets read.
- ~~Base-station loop/re-occupation drift correction~~ for single-magnetometer ground
  surveys.
- ~~IAGA-2002 observatory data import~~ for diurnal correction without a local base.
- ~~Lag (parallax) correction~~ for airborne and marine data.
- ~~ASEG-GDF2 import~~ (Australian line data).
- ~~A check of the declared CRS against the file's own longitude/latitude~~, after
  two of the ASEG's example sets turned out to name the wrong CRS; it also reports
  datum offsets of a metre or two, and the datum that explains them.
- ~~Geoscience Australia line data in ASEG-GDF2~~: the Yathong survey (24 million
  records, 7.7 GB) imported, levelled, gridded and microlevelled, each stage compared
  with the contractor's; two AWAGS line sets read.
- ~~Chunked import of large ASEG-GDF2 files~~ (and a column choice).
- ~~Geosoft databases and binary grids~~ read without Oasis montaj, checked against the
  CSV and GeoTIFF files of a USGS survey.

- ~~A real survey over known geology, inverted~~: USGS Pea Ridge, compared with the mine maps.

Still open, for later versions:

- More real deliverables from other producers (state surveys, marine data) and
  their format quirks.
- Large delimited text files (CSV/XYZ) are still read whole into memory; only
  ASEG-GDF2 files are read in chunks.
- Gridding large surveys: minimum curvature on 1.4 million nodes from 24 million
  points takes about 3 minutes, and a 50 m grid of a survey that size exceeds the
  4 million node limit. A multigrid solver would lift both.
- Memory for large surveys: every operation copies the whole table to add its
  columns, so a step on 24 million records needs two to three times the table's
  size. Sharing unchanged columns between a dataset and its parent (safe with
  pandas' copy-on-write) would cut that.
- A choice of main-field model generation (e.g. IGRF-13), to reproduce processing
  done before IGRF-14; the Yathong comparison had to load the IGRF-13 table by hand.
- GXF stays experimental: one real file (the USGS `sfemag.gxf`) is read correctly,
  after a fix for its blank nodes. Files from other software are needed before it is
  promoted.
- Lag estimation from data (cross-correlating opposite-direction lines); the lag is
  given by the user for now.
- Levelling with a level error that changes along a tie (piecewise or trend per tie);
  `network_robust` limits its damage but does not model it.
- Grid colour/stretch presets per field kind; contour labels; profile export.
- ~~A 3-D view~~ (relief, Euler depths below their grid, readings at their
  elevations), drawn on the GPU with PyVista/VTK. Still open: showing several
  grids together (e.g. a relief coloured by another grid), forward-model bodies in
  the depth view, and export of the scene for ParaView (3-D models already export as VTK).
- A user-testing session with geophysics students on the redesigned interface
  (workflow rail, next-step guidance, Learn notes), and usability fixes. The kit
  (facilitator guide, tasks, observation log, questionnaire) is ready in
  [user_testing/](user_testing/README.md); the sessions are still to be run.
- Interface: keyboard navigation and screen-reader review (WCAG-style), a guided
  first-run tour, and a log of declined suggestions in the report.

## 0.3 — interpretation

- Tilt-depth (Salem et al., 2007) and analytic-signal depth estimates.
- Euler solution clustering and filtering; extended Euler for SI = 0.
- ~~Polygon modelling along profiles~~ (2-D and 2¾-D, remanence, fit), with an interactive
  editor: done. Still open: bodies that share a boundary, topography in the section, and
  fitting the dip of a body as one parameter.
- ~~3-D susceptibility inversion~~: done for flat ground and one sensor height, and tested on a
  real orebody. That test sets the order of what is still open: models with sharp edges (Lp norms),
  because the smooth body came out several times too wide; self-demagnetisation, which matters over magnetite ore;
  topography and draped readings; magnetisation of any direction (vector inversion), so that
  remanent bodies need no second run; a comparison with MAG3D or SimPEG on a field data set.
- Geosoft grids and databases from more producers; writing `.grd` files.
- Structural-trend summaries (rose diagrams of edge orientations).

## 0.4 — advanced processing

- ~~Equivalent-source gridding~~ for irregular data and variable observation
  heights: done, with a dense solver (up to 4 000 sources), checked against
  Harmonica. Still open: **gradient-boosted equivalent sources** (Soler & Uieda,
  2021) for large surveys without a coarser source spacing, and processing with the
  sources (reduction to the pole and derivatives computed from them).
- Bi-directional gridding for very anisotropic line data; trend enforcement.
- ~~Kriging with variogram tools~~: ordinary kriging with a fitted variogram,
  cross-validation and a standard-deviation grid, checked against PyKrige. Still
  open: anisotropic variograms, universal kriging (a trend in the model) and
  validation on a real irregular ground survey.
- Grid merging/suturing.
- Magnetic gradiometer data (vertical/horizontal gradients).

## 1.0 — distribution

- ~~A Windows application without Python~~: a portable folder built with PyInstaller,
  Qt shipped as separate libraries for LGPL compliance (0.1.1). Still open: an
  installer (Start-menu entry, file associations, uninstaller) and code signing, so
  that Windows SmartScreen does not warn.
- Documentation website; tutorials as notebooks.
- Performance: chunked import of large delimited text files (ASEG-GDF2 is done); multigrid minimum curvature.

## Explicitly postponed (with reasons)

- **AI-assisted interpretation**: only if optional, transparent and labelled as a
  hypothesis generator; never presented as conclusions.
- **Heading correction / aircraft compensation**: requires cloverleaf/calibration
  data that the software cannot infer.
- **Joint or constrained inversion** (drillholes, gravity, reference models): use SimPEG. The
  UBC-GIF export carries the mesh and the model there.
