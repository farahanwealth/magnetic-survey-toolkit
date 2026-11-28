# User guide

This guide walks through two complete workflows with the synthetic example data:
a **ground survey** recorded as raw absolute total field, and an **airborne survey**
needing levelling. Each step names the GUI action; the CLI equivalent appears in
the README.

## 0. Install and start

```bash
pip install -e ".[gui,geo]"
magsurvey-gui
```

The start page offers **New project**, **Open project**, **Example project** and your
recent projects. Once a project is open, the window has five parts:

![Workspace](images/gui_workspace.png)

- **The workflow rail** (far left): the processing chain as stations —
  Import → QC → Correct → Grid → Enhance → Interpret, plus Model and Report. A green
  tick means operations of that stage have been run in this project. A dimmed
  station needs data you do not have yet (e.g. *Enhance* needs a grid); its tooltip
  says why. Click a station to list its operations.
- **Datasets**: every dataset nested under the one it was made from. The icon
  shows points or grid; the chip and the icon colour show *what the values are*
  (total field, anomaly, residual, regional, derived). Right-click for export,
  declaring metadata, or removing a derived dataset.
- **The passport** (above the map): the facts that decide which processing is valid
  next. These are name, what the values are, lineage, size, unit, CRS and the
  corrections already applied (✓ Diurnal, ✓ Main field…). A warning button opens the
  scientific warnings recorded when the dataset was made.
- **Map / Table / Profile / Details / History** (centre, Ctrl+1…5). *Details* shows
  statistics, metadata and how the dataset was produced; *History* shows every step
  in readable form (raw JSON one click away).
- **The operation panel** (right). For the selected dataset it first shows
  **Suggested next** steps, each with its reason and a priority (*Do first*,
  *Recommended*, *Optional*), then the operations of the current stage. Opening an
  operation shows:
  - what it does;
  - **Learn** notes: when to use it, what commonly goes wrong, how to check the
    result, references and a link to the theory note;
  - soft input checks (e.g. "expects total-field values");
  - the parameters, each with its help text, validated as you type;
  - a **Run** button (Ctrl+Enter).

  Suggestions never run anything. Where they pre-fill values (e.g. I and D for
  reduction to the pole, taken from an IGRF step in the dataset's lineage), they
  say so and you can change them.

Also useful:

- **Ctrl+K** opens the command palette. Type `rtp`, `igrf`, `tilt`, `euler`,
  `grid`, `report`… and press Enter.
- **Drop a file** on the window to import it: tables (.csv, .txt, .xyz, .dat), grids
  (.tif, .asc, .grd) or a project folder.
- **Activity** (status bar) lists finished operations, warnings and errors.
  Double-click an error for its technical details.
- The sun/moon button switches between the light (*Paper*) and dark (*Night*)
  themes. Exported figures are always in the print-ready light style.

![Operation with Learn notes](images/gui_operation.png)

## 1. Ground survey (raw → anomaly → interpretation aids)

*Shortcut:* **Example project** on the start page creates a project with steps 1–4
already done (the three synthetic files imported with these declarations). To
practise importing, do them yourself:

1. **File → Write example data files…** and choose a folder.
2. **New project**: give a name and a location; the project folder is created for
   you.
3. **Import data** (or drop the file on the window) and choose
   `ground_survey_raw.csv`.

   ![Import dialog](images/gui_import.png)

   - The file is read at once: comma-delimited, header on line 6.
   - The roles are suggested, each with its reason: Magnetic values = TMI_nT,
     Easting = Easting, Northing = Northing, Time = Time, Line = Line,
     Station = Station.
   - *What are the values?* The card **Total field** is marked "matches the values"
     (median 48 712 nT), but the choice is yours. Choose **Total field**.
   - *Coordinate system*: `EPSG:32633` (the name, WGS 84 / UTM zone 33N, appears
     under the box). *Time*: format *time of day*, clock time zone
     `Europe/Vienna`, date column `Date`.
   - The checklist at the bottom updates by itself. It shows 2,508 readable records
     and 3 malformed records (excluded; listed with line numbers in **Full import
     report**). When it says **Ready to import**, click **Import 2,508 records**.
4. Import `base_station.csv` the same way: Time = DateTime, Magnetic values = F_nT,
   total field, format *date and time*, Europe/Vienna.
5. **Quality control → Run quality-control checks** on the survey. Set
   *max speed* = 3 m/s. Flagged records are circled on the map and tinted in the
   table. Use **Profile** to step through lines and inspect each flag.
6. **Quality control → Apply QC flags**, with `qc_spike` and `set_nan`. This creates
   a new dataset; the parent keeps the originals.
7. **Corrections → Diurnal correction**: input *survey* = edited dataset,
   *base* = base station. A warning reports readings in the base-station gap; they
   stay uncorrected and blank.
8. **Corrections → Remove main field (IGRF-14)**: set *height reference* to
   `mean_sea_level` (Elev_m is above sea level).
9. **Corrections → IGRF field parameters**: note I ≈ 63.7°, D ≈ 5.0°.
10. **Gridding → Grid survey data**: minimum curvature, cell 2.5–5 m, blanking 15 m.
    Note the blank strip where the base station had a gap: no data, no invented values.
11. **Enhance → Reduction to the pole**. Select the grid: the first suggestion is
    *Reduce to the pole*, with I and D from step 9 pre-filled and labelled with the
    history step they came from. Had the inclination been below about 15°, the
    suggestions would have been reduction to the equator and the analytic signal.
12. **Enhancement → Analytic signal**, **Tilt derivative** (first upward continue
    by ~10 m to limit noise amplification), and **Transforms → Vertical derivative**.
13. **Interpretation → Euler deconvolution** on the RTP grid: SI = 3 (compact
    bodies), window 12, observation height 2 m. Try SI = 1 and compare depths.
14. **Interpretation → Edge detection** on the RTP grid.
15. **Project → Interpretation notes…**: write *your* hypotheses. They appear in
    the report, separately from processing.
16. **File → Processing report (HTML/PDF)**. **File → Export processing recipe…**
    saves the workflow; **Re-play recipe** in a new project reproduces it.

## 2. Airborne survey (levelling)

1. Import `airborne_lines.xyz`. The sniffer reads the header from the `/ X Y Z MAG FID`
   comment and the `Line`/`Tie` tags. *What are the values?* **Anomaly**; CRS `EPSG:32633`.
2. Grid it first (cell 50 m, blanking 300 m) and look at the corrugation parallel
   to the E–W lines.
3. **Corrections → Tie-line levelling**: start with `ties_fixed_constant`, then
   compare `network_least_squares`. The results window shows the crossover table and
   per-line corrections; the RMS misfit falls from about 3.7 nT to about 0.2 nT.
4. Grid the levelled data. Run **Analysis → Difference of two grids** to see the
   removed level errors.
5. Optionally run **Corrections → Microlevelling** (line azimuth 90°, line spacing
   200 m). Inspect the *noise removed* grid: if it contains geology, the parameters
   are too aggressive. Consider an amplitude limit.
6. **Analysis → Radially averaged power spectrum**: look for slope breaks and use
   the corresponding wavelength in **Regional–residual: wavelength filter**.

## 3. A grid delivered as X, Y, Z points

Many agencies deliver processed grids as text files with one row per node
(e.g. `X, Y, Z` where Z is the magnetic value). How to recognise one: the
coordinates step by a constant amount (e.g. 260800, 260900, 261000 …) and there
are no line numbers or times. The import report says *"this looks like a GRID
exported as points"*.

1. **Import data**: check that **Magnetic values = Z**. In a 3-column file the toolkit
   suggests the third column as the value; change it if it is really elevation.
2. **What are the values?** Read the delivery's documentation. Values of a few nT to a few
   hundred nT are an *anomaly or residual* product, not absolute readings (Earth's field is
   ~22 000–67 000 nT). Choose **Anomaly** for IGRF-removed products such as RMI.
3. **CRS**: coordinates in the hundreds of thousands (easting) and up to ~10 million
   (northing) are usually UTM metres. Take the **zone and datum** from the
   documentation; a wrong datum shifts everything by up to a few hundred metres.
   West African grids, for instance, may be in WGS 84 / UTM (EPSG:326xx) or
   Minna / UTM (EPSG:263xx).
4. **Gridding → Grid from regularly spaced points (exact)**: places every value on
   its node, with no interpolation. Do not re-grid with minimum curvature; it
   would only smooth an already gridded product.
5. Continue with transforms. Near the magnetic equator (|I| ≲ 15–20°), prefer
   **RTE** or the **analytic signal** to RTP; use *IGRF field parameters* on the
   point dataset (after declaring the CRS) to get I and D for the survey date.

Large files (~10⁶ points) take a few seconds to check and import. The point map
draws 1 in k points for speed and says so in the title; the grid is shown in full.

**Terminology trap.** In Nigerian Geological Survey Agency (NGSA) products and
many others, *residual magnetic intensity (RMI)* means TMI minus IGRF, a
total-field **anomaly**. In this toolkit *Residual* means the output of a
regional–residual separation, so declare RMI as **Anomaly**. If you
declare anomaly values as an absolute total field, the import check now warns you.

### Worked real-data example: sheets 266–267 (Auchi and Idah, Nigeria)

Data: Oni, O. A., & Aizebeokhai, A. P. (2021). *Aeromagnetic data for investigating
mineral and groundwater resource potential in the Benin-arm, Anambra basin
Nigeria.* Mendeley Data, V1, doi:10.17632/g7g6rrjw9j.1 (CC BY 4.0). It is not
redistributed here; download it from the DOI.

| Step | Setting | Why |
|---|---|---|
| Import `266267DB.csv` | field = Z; *Field kind* = Anomaly | values −428 to +401 nT; the dataset page calls them residual magnetic intensity |
| CRS | **EPSG:32632** (WGS 84 / UTM 32N) | the corners then fall exactly on 6–7°E, 7–7.5°N, the frame of the published WGS 84 map (UTM 31N would place them at 0–1°E) |
| Gridding | *Grid from regularly spaced points (exact)* | 100 m lattice, 1108 × 559 nodes, 99 % filled |
| Map | magrainbow, histeq, sun shading, *Lon/lat grid* | comparable with the published map |
| Next | *IGRF field parameters* with the survey year, then RTE or analytic signal | inclination ≈ −11° here, so RTP is unstable |

Look for the straight N–S seam near 6.5°E in the south. It is probably the join of
the two sheets: a processing artefact, not geology.

## 4. Map controls

The map toolbar sits to the right of the tabs. On narrow windows the inactive tabs
shrink to icons, and on very narrow ones the map tools move to a second row.

- **Home / Pan / Zoom**: reset the view, drag the map, zoom to a rectangle.
- **Colour scale**: each entry shows its colours. `magrainbow` is the default for
  anomalies; `RdBu_r` is the default for derivatives and residuals.
- **Display** menu:
  - colour stretch: histogram equalisation (default), linear, or symmetric about
    zero;
  - **sun shading** and azimuth: lineaments perpendicular to the light are
    enhanced, so rotate the light to avoid bias;
  - **contour interval**;
  - overlays: data points, QC-flagged records, longitude/latitude grid lines.
- **Profile**: click A and B on a grid. The Profile tab then shows all ticked grids
  along A–B, and *Extract profile from grid* opens with the coordinates filled in,
  so you can save the profile as a dataset.
- **Compare** (for results computed from a grid): the input grid and the result
  side by side, with linked zoom. It shows exactly what a transform did.

  ![Compare view, dark theme](images/gui_dark_compare.png)
- The **cursor read-out** (status bar) shows the position and the grid value, or
  the nearest record's value, line and distance. Far from data it says so instead
  of reporting a distant record.
- **Save**: PNG, SVG or PDF at 300 dpi, always in the print-ready light style.
- Longitude/latitude datasets are drawn in degrees, with the 1/cos(latitude)
  aspect, before you project them.

## 5. Things the software will refuse (by design)

| Request | Why it is refused | What to do |
|---|---|---|
| IGRF removal on data declared as an anomaly | removing the main field twice | check what the values are; *Declare metadata* if the declaration was wrong |
| RTP of an absolute total field | the operator applies to anomalies | remove the main field first |
| Gridding longitude/latitude | metre cell sizes are meaningless in degrees | **Project coordinates** first |
| Diurnal correction with one dataset in UTC and one naive | clocks may differ | declare both time zones on import |
| Numeric time column without a stated meaning | seconds? hours? GPS time? | choose the time format explicitly |
| IGRF outside 1900–2030 | outside the model's validity | — |
| Removing an imported dataset | it references the raw file | remove derived datasets instead |
