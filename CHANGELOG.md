# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/);
versioning: [SemVer](https://semver.org/).

## [Unreleased]

## [0.2.0] — 2026-12-19

Geosoft files are read without Oasis montaj; a profile can be modelled with bodies and a grid inverted for
a 3-D susceptibility model; kriging, equivalent sources and 3D views are new. Modelling and inversion were
tested on a survey over a mined orebody, and the write-up says which checks failed.

**If you come from 0.1.1:**
- Projects and recipes saved with 0.1.1 open and replay as before.
- Maps open in other colours, and tie-line levelling has another default method (see *Changed* below).
- Read the limits of the 3-D inversion before using a model: it assumes flat ground and one sensor height,
  neglects self-demagnetisation, and draws bodies wider than they are.

### Added — Geosoft files
- **Geosoft (Oasis montaj) databases (`.gdb`) are read** (`io/geosoft_gdb.py`): number, text and array
  channels (arrays of up to 16 values),
  both kinds of compression, channels recorded at different rates (lined up by fiducial, never
  interpolated), line names, types and flights, dummies, the stored coordinate system. Written from
  the published description of the format by the python-gdb project (Capriotti, 2026); no code of that
  project is used. Checked on a USGS GeoDAWN database against the CSV file published with it:
  2 914 257 records, 27 channels, every numeric value equal.
- **Geosoft binary grids (`.grd`) are read** (`io/geosoft_grd.py`), with the coordinate system from the
  `.gi` or `.xml` file beside them. Checked on 13 USGS grids: identical to the GeoTIFFs published with
  them and to Harmonica's reader. Rotated and colour grids are refused.

### Added — modelling and inversion
- **A Section tab (Ctrl+7) to model a profile with bodies.** Draw blocks, dykes, sills or any polygon
  below the readings, drag their corners and see the anomaly change at once. Bodies go on without end
  along strike, or have ends on either side (2¾-D); the line may cross them at an angle; magnetisation
  is induced, remanent or both (`modelling/polygon.py`, after Talwani & Heirtzler, 1964).
- **A fit** of susceptibility, position or shape, with a regional line. It states standard deviations
  where they mean something, and names the parameters the data cannot tell apart
  (`modelling/profile_model.py`).
- **3-D susceptibility inversion of a grid** (`modelling/inversion3d.py`, after Li & Oldenburg, 1996):
  the smoothest susceptibility within limits that explains the data to their stated error. Gives the
  model, the calculated anomaly and the misfit. The result says what can be trusted in it, and warns
  about anomalies cut by the grid's edge, a doubtful zero level or data error, cells at the model's base,
  and anomalies whose lows suggest reversed magnetisation.
- **3-D models** are a new kind of dataset: a depth slider on the map, vertical sections, cells above a
  cut-off in the 3D tab, depth slices as grids; export as UBC-GIF mesh and model, CSV or VTK.
- **A Stop button** in the status bar ends a running operation; nothing is stored then.
- `magsurvey selftest` also models a profile and inverts a small grid (10 checks with the interface).

### Added — tested on a real orebody
- **3-D inversion and profile models checked against a mined orebody** (USGS Pea Ridge survey, Missouri;
  `examples/usgs_pea_ridge/`). Criteria were fixed beforehand. Place and strike were right; with the default
  data error the depth was too great; the body's size and susceptibility cannot be read from the data.
- **The inversion warns when the data error was too large**: the misfit then still has a pattern. *Use a
  smaller data error* repeats it with half the error.
- *Sample grid at survey points* reports the difference between grid and readings, and separately on the tie
  lines: for a grid made without them, that is the grid's real error.
- **Cut out part of a grid** (`gridding.window`), also from the map: zoom to an area and click the crop
  button.
- *Grid traverse lines only* also works without a line-type column: the ties are recognised by direction
  and named in a warning.
- A profile model whose misfit is more than twice the data error (or a tenth of the anomaly's range) says
  that it does not explain the readings.
- Fixed: after zooming, the map shrank at every redraw and its scale bar disappeared. The bar now follows
  the view, with a new round length, and map decorations no longer take part in the layout.

### Changed — default colour scale
- **Maps open in the standard aeromagnetic colours** (`magrainbow`: blue lows through green and
  yellow to red and magenta highs, as on published maps) instead of `viridis`, in the map view, the
  3D tab and reports. Derivatives and residuals keep the diverging `RdBu_r`. The perceptually uniform
  scales stay in the list for checking whether an edge is real.
- **Your choice of colour scale is remembered**: the scale you pick becomes the default for data of
  that kind (ordinary or centred on zero), in the map view and the 3D tab, also after a restart.

### Changed — levelling
- **The default tie-line levelling method is now `network_robust`** (it was `ties_fixed_constant`).
  Holding the ties fixed assumes they are right; on both real surveys validated so far they were not
  (Santa Fe East: three ties 180 nT off; Yathong: ties moved by up to 4.5 nT relative to each other),
  and every error on a tie went into the lines that cross it. The robust network adjusts the ties as
  well and resists crossovers that disagree with the rest. Projects and recipes saved earlier are
  not affected: every step records its method, so they replay as before.

### Added — advanced interpolation and 3D views (completing Phase 3)
- **Grid by kriging (with uncertainty)** (`gridding/kriging.py`). Ordinary kriging with a variogram
  fitted by weighted least squares (Cressie, 1985); spherical, exponential or gaussian, or *auto*,
  which keeps the model that cross-validates best. A quadrant search brings in neighbouring lines.
  Produces the grid and a **kriging standard-deviation grid**, reports a leave-one-out
  cross-validation, and warns when the uncertainty is not calibrated or the variogram has no sill.
  The results window plots the variogram. Checked against PyKrige (same estimates and variances) and
  on random fields with a known variogram (standardised errors with a standard deviation of 0.96–1.01).
- **Grid by equivalent sources (uses heights)** (`gridding/eqsources.py`). Point sources below the
  readings, fitted by damped least squares with the damping chosen by spatial-block
  cross-validation, then evaluated on a grid at one chosen height. Readings taken at different heights
  are put on one level, and a height above them gives upward continuation. Refuses the absolute total
  field. Checked against Harmonica (identical to 2e-10 nT) and analytical fields: drape readings at
  40–120 m gridded at 100 m with 0.14 nT RMS error, against 1.14 nT for minimum curvature.
- **A 3D tab** (Ctrl+6): a grid as a lit relief surface; a grid with the Euler depth estimates made
  from it, as spheres at their depths; a survey's lines at their elevations. Drawn on the graphics
  card with PyVista/VTK (`viz/vtk3d.py`): smooth rotation, zoom and pan, the value under the mouse in
  the status bar, camera presets, contours on the relief, axes labelled in true units at round
  numbers, and export in print style. Where OpenGL 3.2 is missing, a simpler matplotlib view
  (`viz/scene3d.py`) is used instead and the tab says why. The check is a small test drawing
  whose pixels are counted, in a separate process (`magsurvey probe-3d`), so that a bad driver
  cannot take the program down; VTK's own report of OpenGL support proved unreliable.
- `magsurvey selftest` also runs kriging, equivalent sources, the simple 3D drawing and, where
  possible, the GPU 3D views with picking, drawn in a separate process (`probe-3d --views`);
  `selftest --screen` opens the program on the screen and checks that the 3D tab starts on the graphics card.
- New optional dependency group `viz3d` (PyVista, pyvistaqt), included in the Windows application.
  The build keeps only the 37 VTK modules the 3D view loads (plus a small margin), not all 156: the
  zip grows from 235 MB to about 290 MB instead of 323 MB. `packaging/vtk_modules.py` lists them again
  after an upgrade.
- PyKrige joins the development extras as a test reference.

### Added
- **Survey details form** (Project > Survey details…): survey type, client, contractor, area, dates,
  instrument, sensor height, line and tie-line spacing, line direction and base station, with
  numbers checked as you type. It replaces a box that asked for raw JSON. The details appear,
  labelled, in the HTML and PDF reports.
- **Scale warnings** on continuation, filters and regional–residual separation: a continuation
  height above half the grid's shorter side (the field is then mostly the grid's mean and edges),
  or a cut-off wavelength longer than the grid or shorter than two cells, is reported with the
  numbers. The fixed default heights of the separation methods (500 m and 100 m) suit surveys a few
  kilometres across and above; the warning says when they do not.
- The Help menu always offers the user guide, the theory notes and the validation, also in the
  Windows application, where it opens them online; the application also carries them in its docs
  folder for reading offline.
- **Surfer 6 and Surfer 7 binary grids** (`.grd`) are read, with their blank nodes. GDAL already
  opened them; now they are tested, with files built from Golden Software's format description.
- Tests that run every operation in the registry on the example survey's chain (QC, diurnal
  correction, IGRF, gridding) and check kind, unit, provenance and that separations add back up;
  a test fails if an operation is added without being run in any test.
- **A user-testing kit** (`docs/user_testing/`): a facilitator guide with an answer key, a
  participant sheet with six tasks on the example data, an observation log, and the System Usability
  Scale questionnaire. It tests whether a geophysics student can install and use the program
  without help.
- **Separate crossover networks are reported.** If no line or tie joins two groups of lines, the
  levelling report gives `network_parts` > 1, and the network methods warn that the groups' levels
  relative to each other are not fixed by any crossover.

### Fixed
- In the dataset list, the SYNTHETIC label no longer covers the line below a dataset's name.
- The interface no longer sets matplotlib's pyplot backend to Qt (its figures draw on their own Qt
  canvases). Doing so failed where matplotlib sees no display, such as a Linux test server, once
  PyVista had imported pyplot first.
- The map toolbar no longer overlaps the tabs at some window widths: the layout now measures what
  fits (tab names, the Display label, the colour-scale name) instead of using fixed widths, and
  shrinks them in that order before moving the tools to a second row.
- The test workflow turns every failing test, including errors while a test is set up or torn
  down, into an annotation on the commit.
- A coordinate value repeated in many records (a northing shared by an east–west line) was reported
  as a possible no-data marker. On coordinate columns only a value set apart from the rest by a gap
  is reported now.
- The PDF report printed parameters, QC results and survey details as raw JSON and skipped section 5
  (figures). Both reports now print them as labelled values, and section 5 says where the maps are.

## [0.1.1] — 2026-12-12

The first release with a downloadable Windows application. It also brings the work
toward 0.2 (see the roadmap): field-data tools, large surveys, and validation on two
real airborne surveys.

### Added — Windows application
- **A Windows application** (`magsurvey-<version>-windows-x64.zip`): unzip and run
  `magsurvey-gui.exe`; no Python needed. Built with PyInstaller as a folder, so Qt and PySide6 stay
  separate, replaceable libraries (LGPL). `magsurvey.exe` in the same folder is the command line. The
  licences of every bundled library are in `THIRD_PARTY_LICENSES.txt`. Not code-signed yet, so
  Windows SmartScreen may warn on first start.
- **`magsurvey selftest`**: checks an installation on synthetic data (import, QC, diurnal and IGRF
  corrections, gridding, reduction to the pole, GeoTIFF and GeoPackage export, ASEG-GDF2 import,
  reports, and the interface off screen). The release build runs it on the packaged application
  before anything is published.
- **Release workflow**: pushing a version tag builds the application and the Python package, runs the
  tests and drafts a GitHub release with the files and their checksum.

### Changed — colour maps
- **The default colour map is now `viridis`**, perceptually uniform, for total field and anomalies;
  zero-centred quantities keep the diverging `RdBu_r`. The rainbows (`magrainbow`, `turbo`) remain
  for comparing with published aeromagnetic maps, labelled as not perceptually uniform: their
  brightness jumps around yellow and cyan read as edges that are not in the data (Crameri et al.,
  2020). `jet` is no longer offered.

### Added — field-data readiness
- **ASEG-GDF2 import** (`io/aseg_gdf.py`). Columns, units, NULL values and long names are taken
  from the `.dfn`. Records are read fixed-width, tab- or space-delimited: both readings are tried
  and the one that misreads fewer values is used. Departures from the standard found in the ASEG's
  own examples are accepted and listed in the import report. A `PROJ` record is turned into an EPSG
  suggestion only on an exact name match, and is never applied silently. The `.dfn`, `.des`, `.met`
  and `.prj` files are stored in the project with the data.
- **IAGA-2002 observatory import** (`io/iaga2002.py`, *Import observatory data* dialog). Several day
  files can be read at once; 99999 and 88888 are read as missing. The total field is the recorded F,
  or is computed from G or from the vector, and the formula used is reported. The data type is
  recorded. An observatory can be the base station of a diurnal correction, which then reports its
  distance from the survey.
- **Drift correction from base re-occupations** (loops) for ground surveys without a recording base.
  It gives a table of loops with each loop's drift rate. Readings outside the loops are flagged, not
  extrapolated.
- **Lag (parallax) correction**, given in seconds, records or metres. Positions are interpolated
  within each line only; new coordinate columns are added and the originals kept.
- **Diurnal correction from base values in a column**, for contractor files with the base reading
  merged into each record.
- **Robust network levelling** (`network_robust`, Huber weights by iteratively reweighted least
  squares). Every crossover's weight is in the crossover table.
- **Levelling diagnostics:**
  - a per-line and per-tie table of median misfit before and after;
  - a warning when levelling makes the misfits worse, which for the ties-fixed methods names the
    ties left with the largest misfits;
  - crossovers where the value is missing are interpolated across gaps of up to 5 sample spacings,
    and skipped and counted beyond that.
- **Gridding: Grid traverse lines only** (`exclude_tie_lines`).
- **CRS cross-check at import.** When a file has both x/y and longitude/latitude, they are compared
  in the declared CRS. The result is *agree*, *datum* (probably different datums) or *wrong*. For a
  wrong CRS, the EPSG zone systems in which they agree are named.
- **QC:**
  - the rounding step of the values is found, with a note when the noise estimate is no larger than
    that rounding produces by itself;
  - records at longitude = latitude = 0 are flagged (`qc_zero_position`), and IGRF removal warns
    about them.
- Microlevelling reports the fraction of nodes clipped at the amplitude limit.

### Added — large surveys (found on Geoscience Australia's Yathong data, 24 million records)
- **Large ASEG-GDF2 files are read in chunks** (`aseg_gdf.read_dat_file`). Numbers are converted as
  each 32 MB chunk is read (Arrow's text-to-number conversion, several fields in parallel), so the
  memory needed is about that of the final table, not of the text. Values the fast conversion does
  not accept fall back, chunk by chunk, to the importer's own rules. On 12 real file sets the result
  is identical, value for value, to the text reader's. The 7.7 GB Yathong file (24 million records)
  could not be read before: the text reader needed about 15 times the file's size in memory. It is
  now read in 53 s with at most 4.8 GB, on a 6-core laptop.
- **Columns to import** (`ImportSpec.columns`; a *Columns to import* button in the dialog). Columns
  with a role are always imported; for ASEG-GDF2 the others are not even read.
- **The import dialog checks only the head of a large file** (`read_table(..., max_bytes=...)`) and
  says so; the import button gives the estimated number of records. The import reads the whole file.
- **CRS from the coordinate fields' attributes** when there is no PROJ record (`epsgcode=`, Intrepid's
  datum and projection strings). Suggested, never applied; fields that contradict each other are
  reported.
- **Datum offsets within the 5 m tolerance.** A steady x/y–longitude/latitude offset larger than the
  rounding explains is reported, with the datum (or the x/y CRS) whose transformation removes it. A
  *datum* verdict now names the datum too, within the transformation's stated accuracy.
- **Tie-line values** (`tie_values`) in levelling and *Grid traverse lines only*, for files that give
  the line type as a code (e.g. 4); with no match, the error lists the values the column holds.
- Dates held as numbers (`20230522`, as an ASEG-GDF2 `I8` field is read) are parsed as dates.
- Projects keep loaded datasets in memory only up to about 2 GB (least recently used dropped, read
  again from disk when needed).
- Less memory for large surveys elsewhere too: a dataset is read back from the project with Arrow's
  buffers released as they are converted (pandas >= 3), grid sampling works in blocks of a million
  points, and minimum-curvature gridding builds its sparse data operator directly (32-bit indices),
  the same matrix in about half the memory.
- Import checks scale to tens of millions of records: duplicate rows are found by hashing the
  coordinate and field columns, then compared exactly; sentinel values are searched only within each
  column's range.

### Fixed — found on real data
- GXF grids: blank nodes, which GDAL returns as −1e12 without declaring them, are now set to
  no-data. The USGS `sfemag.gxf` has 18 277 of them.
- The sniffer took a first data record with missing-value markers (`*`) for a header row.
- The import report repeated sniffer advice that the import settings had overridden.
- Crossovers were lost where the field value was missing at the crossing.
- "DEFN numbers repeated" was reported when another record type (e.g. `PROJ`) numbered its own
  definitions from 1.
- The import dialog re-read the whole file on every change of setting; for a 7.7 GB file each read
  took minutes and up to 9 GB of memory.
- Copying the raw file into the project ran in the window's thread and froze it.
- Projects kept every dataset they had loaded in memory.
- The tie-line levelling error "No tie lines identified" did not say what the line-type column held.

### Validated on real data (0.2 work)
- USGS Santa Fe East helicopter survey (Bankey et al., 2006): 553 943 raw records processed end to
  end and compared with the published grid. See `docs/VALIDATION.md`.
- The ten ASEG-GDF2 example file sets published by the ASEG: all read. Two of them name the wrong
  CRS in their PROJ record, and the new cross-check catches both.
- USGS Boulder (BOU) observatory files. Variation, adjusted and quasi-definitive files were read.
  Definitive files that held no values were refused, with the reason given.
- Geoscience Australia's Yathong survey (P5023, 2023; 24 029 501 records): imported, levelled with
  29 957 crossovers, gridded and microlevelled, each stage compared with the contractor's channels.
  The levelling matches the contractor's to 0.03 nT per line (levelled grids: 0.026 nT std); the
  `igrf` channel is IGRF-13 at one date, about 39 nT from IGRF-14; the file's longitude/latitude are
  GDA94 although labelled GDA2020. See `docs/VALIDATION.md` and `examples/ga_yathong`.
- Geoscience Australia AWAGS 2010 line sets P431 and P432 (1.35 million records): read.

### Changed — redesigned desktop interface
The interface was rebuilt around the processing chain, to make the toolkit easier to learn and use:

- **Workflow rail.** Import → QC → Corrections → Gridding → Enhance → Interpret (+ Model, Report) as
  stations, showing which stages have been run and which need data you do not have yet.
- **Next-step guidance** (`magsurvey.guidance`, no Qt dependency, tested). Suggestions follow from
  each dataset's metadata and history, each with its reason and a priority. Examples: QC before
  corrections; diurnal correction when a base station is in the project; IGRF removal for absolute
  values; projecting longitude/latitude before gridding; exact gridding for grids delivered as
  points; RTP at mid/high inclination but RTE and the analytic signal below about 15°. Suggestions
  never run anything; their pre-filled values are labelled with their source.
- **Teaching notes for every operation** (`magsurvey.workflow.LEARN`): when to use it, common
  mistakes, how to check the result, plus references and the theory note. Soft input checks
  before running (e.g. "expects total-field values").
- **Data passport** above the map: what the values are, lineage, size, unit, CRS and the
  corrections applied.
- **Dataset list** with field-kind chips and colours; **Details** tab (statistics, metadata,
  provenance, lineage); readable **History**; **Activity** log with technical details on demand;
  toast notifications.
- **Parameter forms**: help text under each field, readable choice names, validation as you type,
  Reset, Ctrl+Enter to run.
- **Import dialog on one screen**: the file is read on choice or drop. Roles are shown with their
  reasons and the preview header marks them. The field kind is chosen from descriptive cards, with
  a hint when the values match one (never chosen for you). The CRS name is shown as you type. A
  live checklist, checked in the background, replaces "Check import".
- **Map**: compact toolbar, colour-scale previews, a Display menu, **side-by-side comparison** of a
  result with its input grid (linked zoom), longitude/latitude datasets drawn in degrees, and
  print-style figure export.
- **Command palette** (Ctrl+K) with geophysical abbreviations (rtp, igrf, tilt, euler…);
  **start page** with recent projects; **Example project** in one click; **New project** creates
  the folder for you; drag-and-drop import; **light and dark themes**; a brand mark drawn from
  dipole field lines.
- Layouts adapt to small screens (e.g. 1280 × 720 logical pixels at 150 % scaling): tabs collapse to
  icons, the map tools move to a second row, and side panels scale with the window.
- Preferences (theme, recent projects) can be redirected to an INI file with `MAGSURVEY_SETTINGS`;
  the tests use this, so they never touch the user's settings.

### Fixed
- Line surveys whose stations fall on a regular lattice (e.g. 20 m stations, 200 m lines, about 11 %
  of nodes filled) were described as "a GRID exported as points". Gridded products now also
  require at least half of the lattice nodes to be filled
  (`gridding.lattice.looks_like_grid_export`).
- The description of *Run quality-control checks* still named the Hampel filter as the spike test;
  the default has been the median-of-3 residual.
- Colour-bar labels of large values are whole numbers (48712, not 4.87e+04).

### Fixed (earlier in this release cycle)
- Import dialog and main window were taller than the screen at high Windows display scaling
  (150 % on 1080p), hiding the Import button behind the taskbar. Both now fit the available screen
  area; the dialog body scrolls and the buttons stay visible.
- Grid sampling returned no-data for valid nodes adjacent to a gap (0 × NaN); affected the
  cursor read-out, profiles and grid sampling.

### Added
- `gridding.from_lattice`: exact gridding of points that already lie on a regular lattice (grids
  delivered as X,Y,Z), with no interpolation.
- Import report and the interpolating gridder now recognise gridded products delivered as points.
- Sniffer suggests the third column of a 3-column X,Y,Z file as the field (with a note).
- Import dialog states plainly whether the file can be imported and what must still be declared;
  importing without a field column is refused.
- Survey maps with > 150 000 points are thinned for display only (stated in the title).
- Declaration plausibility check: values declared as absolute total field with a median far from
  Earth's 22 000–67 000 nT (or anomalies with Earth-like medians) are flagged at import (the dialog asks for
  confirmation) and in "Declare / correct metadata".
- Longitude/latitude graticule on projected maps (map view checkbox; on by default in reports).
- `magrainbow` colour map (blue → green → yellow → red → magenta), now the default for anomaly maps.

- Column-role suggestion understands units in brackets (`LAT(DEG)`, `TMI [nT]`), digits and separators
  in names (`MAG4`, `Mag_Corr`, `UTM_E`), rejects index/error columns (`LON-I`, `MAG_ERR`), checks
  candidates against values (lat within ±90, lon within ±360), falls back to value patterns (UTM-like
  coordinates, Earth-field-like medians, times of day) and states the basis of every suggestion; other
  possible magnetic columns are listed.
- No-data detection of values repeated at a column's extreme (e.g. 500 in EMAG2 extracts); the import
  dialog pre-fills them in "No-data values" once, visibly, and re-checks. CRS is pre-filled with
  EPSG:4326 when the coordinates are longitude/latitude.
- Import note for grids on a regular longitude/latitude lattice, with the metric cell size to re-grid at.

### Fixed (continued)
- Euler deconvolution crashed ("SVD did not converge") on grids with gaps: the north derivative was not
  checked for missing values.
- Numeric no-data values were matched as text, so `500` did not match `500.000` in the file.
- Lattice detection failed for coordinates printed with few decimals (drift of the median spacing).

### Changed
- Histogram-equalised colour stretch now spans the full data range (previously clipped at the
  1st/99th percentiles), so colour bars show the true minimum and maximum.
- The cursor read-out no longer reports a distant record's value when the cursor is far from data.

### Validated on real data
- Sheets 266–267 residual magnetic intensity (Oni & Aizebeokhai, 2021, Mendeley Data,
  doi:10.17632/g7g6rrjw9j.1): 611 306 points on a 100 m lattice in WGS 84 / UTM 32N reproduce the
  published map's extent (6–7°E, 7–7.5°N), value range and anomaly pattern.

## [0.1.0] — 2026-11-27

First development release.

### Added
- Data model with `FieldKind` state, corrections registry and full provenance; immutable grids.
- Operation registry with typed parameters, preconditions, versioning and warning capture.
- Projects: raw-file preservation with SHA-256, Parquet/NPZ storage, processing history,
  lineage, replayable recipes with bit-identity checks.
- Import of CSV/TXT/XYZ (sniffing, Geosoft line tags, malformed/missing/sentinel reporting,
  units, time zones, midnight rollover) and raster grids (GeoTIFF, ESRI ASCII, Surfer ASCII).
- Export: CSV with JSON sidecar, XYZ, GeoPackage, GeoTIFF/ASC/GRD, PNG/SVG/PDF.
- QC: median-of-3 and Hampel spike tests, fourth-difference noise, duplicates, gaps,
  sampling, GPS speed, line identification and classification.
- Corrections: diurnal (base station), IGRF-14 main-field removal, tie-line levelling
  (three methods), microlevelling.
- Gridding: minimum curvature with tension, linear, cubic, IDW, nearest; blanking.
- Transforms: derivatives, THD, analytic signal, tilt, tilt-THD, theta; continuation;
  RTP/RTE; Butterworth/Gaussian/directional filters; regional–residual separation;
  radially averaged power spectrum.
- Interpretation aids: Euler deconvolution, horizontal-gradient maxima.
- Forward modelling: dipole, sphere, prism, block, dyke, sill, fault step; synthetic surveys.
- PySide6 desktop GUI; command-line interface; HTML and PDF reports.
- Theory notes, validation report, user guide, reference register.
