# User guide

This guide walks through two complete workflows with the synthetic example data:
a **ground survey** recorded as raw absolute total field, and an **airborne survey**
needing levelling. Each step names the GUI action; the CLI equivalent appears in
the README.

## 0. Install and start

**On Windows, without Python:** download `magsurvey-<version>-windows-x64.zip` from the
[Releases page](https://github.com/farahanwealth/magnetic-survey-toolkit/releases), unzip
the whole folder and double-click `magsurvey-gui.exe`. The program is not code-signed
yet, so Windows SmartScreen may warn: click *More info*, then *Run anyway*. To check the
installation, open a terminal in the folder and run `magsurvey.exe selftest`.

**As a Python package** (Windows, macOS, Linux), from a copy of the source:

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
- **Map / Table / Profile / Details / History / 3D / Section** (centre, Ctrl+1…7). *Details*
  shows statistics, metadata and how the dataset was produced; *History* shows every
  step in readable form (raw JSON one click away). *3D* draws a grid as a lit
  relief surface, a grid with the Euler depth estimates made from it, or a survey's
  lines at their elevations. Drag to rotate, scroll to zoom, middle-drag to pan;
  the status bar shows the value under the mouse. **View** turns the camera
  (oblique, from above, from the south or west), *Contours* adds contour lines,
  and the save button exports the view in print style. On a computer without
  OpenGL 3.2 (some remote desktops) the tab uses a simpler view and says why.
  *Section* is for modelling: draw bodies under a profile (section 7 of this guide).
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
- **Drop a file** on the window to import it: tables (.csv, .txt, .xyz, .dat), Geosoft
  databases (.gdb), grids (.tif, .asc, .grd) or a project folder.
- **Stop** (status bar) ends a running operation. Nothing is stored then.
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

    *To compare:* **Grid by kriging (with uncertainty)** with the same cell size and
    blanking. It makes two grids: the estimate, and the kriging standard deviation,
    which is low on the walked lines and rises between them. The results window shows
    the fitted variogram and the cross-validation; read the standard deviation as
    calibrated only if the standardised errors have a standard deviation near 1.
    **Analysis → Difference of two grids** shows where the two methods disagree.
11. **Enhance → Reduction to the pole**. Select the grid: the first suggestion is
    *Reduce to the pole*, with I and D from step 9 pre-filled and labelled with the
    history step they came from. Had the inclination been below about 15°, the
    suggestions would have been reduction to the equator and the analytic signal.
12. **Enhancement → Analytic signal**, **Tilt derivative** (first upward continue
    by ~10 m to limit noise amplification), and **Transforms → Vertical derivative**.
13. **Interpretation → Euler deconvolution** on the RTP grid: SI = 3 (compact
    bodies), window 12, observation height 2 m. Try SI = 1 and compare depths.
    Select the RTP grid and open the **3D** tab: *Depths below the grid* shows the
    solutions as spheres under the grid, coloured by depth; choose one set (SI = 3
    or SI = 1) or both in the box next to it, and point at a sphere to read its
    depth in the status bar. The vertical exaggeration is chosen so that the depths
    are readable, and stated; set it to 1 for true scale.

    ![3D tab: Euler depth estimates below the RTP grid](images/gui_3d.png)
14. **Interpretation → Edge detection** on the RTP grid.
15. **Project → Interpretation notes…**: write *your* hypotheses. They appear in
    the report, separately from processing. **Project → Survey details…** records
    the survey type, client, instrument, sensor height, line spacing and so on; they
    appear in the report's first section.
16. **File → Processing report (HTML/PDF)**. **File → Export processing recipe…**
    saves the workflow; **Re-play recipe** in a new project reproduces it.

## 2. Airborne survey (levelling)

1. Import `airborne_lines.xyz`. The sniffer reads the header from the `/ X Y Z MAG FID`
   comment and the `Line`/`Tie` tags. *What are the values?* **Anomaly**; CRS `EPSG:32633`.
2. Grid it first (cell 50 m, blanking 300 m) and look at the corrugation parallel
   to the E–W lines.
3. **Corrections → Tie-line levelling** with the default method, `network_robust`,
   which adjusts the lines and the ties together. The results window shows the
   crossover table and per-line corrections; the RMS misfit falls from about 3.7 nT
   to about 0.2 nT. Then run it again with `ties_fixed_constant`: the misfit only
   falls to about 1.1 nT. The example's tie lines have level errors of their own
   (about 1 nT), and holding the ties fixed passes them into every line that crosses
   them.
4. Grid the levelled data. Run **Analysis → Difference of two grids** to see the
   removed level errors.
5. Optionally run **Corrections → Microlevelling** (line azimuth 90°, line spacing
   200 m). Inspect the *noise removed* grid: if it contains geology, the parameters
   are too aggressive. Consider an amplitude limit.
6. **Analysis → Radially averaged power spectrum**: look for slope breaks and use
   the corresponding wavelength in **Regional–residual: wavelength filter**.
7. *Two ways to the same field.* The example was flown at 80 m (the `Z` column).
   - Run **Grid by equivalent sources (uses heights)** on the levelled data: cell
     50 m, blanking 300 m, grid height 200 m.
   - Run **Enhance → Upward continuation** by 120 m on the levelled minimum-curvature
     grid.

   These are independent routes to the field at 200 m: a fitted source layer, and a
   Fourier-domain filter. Compare them with **Analysis → Difference of two grids**.
   Inside the survey they agree to within about 0.7 nT. Near the edges they differ by
   up to a few nT, where the Fourier transform's edge treatment and the edge of the
   source layer both matter. The operation also reports that it widened the source
   spacing to stay within 4 000 sources.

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

## 4. Field-data tools

### A ground survey controlled by base loops

Without a recording base station, you return to one base station every hour or so,
and each block of readings sits in a *loop* between two base readings.

1. Import the readings with their time, and a station column in which the base
   readings carry one identifier (e.g. `BASE`).
2. **Corrections → Drift correction from base re-occupations (loops)**: base
   identifier `BASE`, base column = the station column, datum = *first* (or a
   value, to tie several days to one level).
3. Read the **loops** table: duration, change and drift rate of every loop. A loop
   with a large change in a short time deserves a look (storm? base disturbed?).
   Readings before the first or after the last base visit are left uncorrected and
   flagged.

Use loops *or* a recording base for the time variation, not both: the software
warns if a diurnal correction is already recorded.

### Lag (parallax) correction

1. Find the lag in the contractor's documentation, or from a line flown in both
   directions over a sharp anomaly: lag = (distance between the two peaks) / (2 ×
   ground speed).
2. **Corrections → Lag (parallax) correction**: give the lag in seconds (needs
   times), records or metres. New coordinate columns `x_lag`, `y_lag` are added and
   become the coordinates; the originals stay.
3. Grid before and after: anomalies on opposite lines should line up instead of
   forming a zig-zag.

### An observatory as the base station

1. Download one-minute IAGA-2002 files for the survey days from a geomagnetic
   observatory, preferably the nearest one (INTERMAGNET, USGS or BGS services).
   Read the data licence: INTERMAGNET data are by default for non-commercial use
   with acknowledgement.
2. **Import observatory data (IAGA-2002)**: choose all the day files at once. The
   dialog summarises the station, data type, time span and which total field it
   will use. Times are UTC.
3. **Corrections → Diurnal correction** with the observatory as *base*. The report
   gives the distance from the observatory to the survey: judge it with the
   survey's latitude and the magnetic activity.

*Variation* data have no baselines, so their level is arbitrary but their change
with time is right. In the USGS files for Boulder (BOU) on 1 March 2024, the
variation F minus the adjusted F is 22.00 nT at every one of the 360 minutes.

### Geosoft (Oasis montaj) databases and grids

Choose the `.gdb` file in **Import data**, as you would a text file. You do not need
Oasis montaj.

1. The table shows the channels as columns. Four more are added from the line
   information: `line`, `line_type` (Line or Tie), `flight` and `fiducial`. If the database has
   a channel of that name, the added one is called `gdb_line` and so on.
2. **Choose the right field channel.** A database often holds several versions of the
   field: raw, compensated, diurnally corrected, levelled. Read the survey report; the
   names alone do not tell you. *What are the values?* must match your choice.
3. The **CRS** box is filled with the system stored in the database, if it has an exact EPSG
   code. Check it.
4. A **time** channel holds plain numbers. Say what they are (decimal hours in the USGS file we
   tested) before it can be used.
5. Channels recorded less often than the others, such as an altimeter, have values only at the
   records they were measured at. Nothing is interpolated. Channels holding spectra are left
   out, and named.

Geosoft **grids** (`.grd`) open with **File → Import grid**. Keep the `.gi` or `.xml` file beside
the grid: it holds the coordinate system.

*Back to Oasis montaj:* export grids as GeoTIFF and tables as Geosoft-style XYZ; it imports
both. The toolkit does not write `.gdb` or binary `.grd` files.

An ESRI *file geodatabase* also ends in `.gdb`, but it is a folder and a different format. It
is not read.

To practise with a real one: the USGS publishes the GeoDAWN airborne survey of Nevada and
California both as Geosoft databases and as CSV ([data
release](https://doi.org/10.5066/P93LGLVQ)). One flight block is about 3 million records.

### ASEG-GDF2 line data (Australia)

Choose the `.dat` file in **Import data**. The `.dfn` next to it gives the column
names, units and NULL values, so there is nothing to guess. If a `PROJ` record names
a coordinate system with an exact EPSG match, the CRS box is filled with it and its
source is stated: check it before importing. The `.dfn` and description files are
stored in the project with the data.

If the file also has longitude/latitude columns, map them too. The check before
import then compares the x/y with them in the declared CRS. It warns if they do not
match, and names the CRSs in which they do. Two of the ASEG's own example sets name
the wrong zone in their PROJ record, and this check catches both. A smaller offset
that is the same on every record is reported too, with the datum that explains it
(see the Yathong example below).

Files from Geoscience Australia have no PROJ record; their coordinate fields carry
attributes such as `epsgcode=4283` or `IntrepidProjectionString=SUTM55`. The CRS box
is then filled from those, the source is stated, and contradictions between them
are listed in the checklist.

**Large files.** A survey of millions of records can be imported:
- The dialog checks only the first 32 MB, and says so. The import button gives the
  estimated number of records in the whole file, which is read when you import it.
- Copying the raw file into the project runs in the background, with the status
  bar showing progress.
- **Columns to import** leaves out channels you do not need. Columns with a role
  are always imported. Leaving columns out saves time and memory; a dozen channels
  of 24 million records take about 2.5 GB.

**Line types given as codes.** Some files give the line type as a number (in
Geoscience Australia's files, 2 for a traverse line and 4 for a tie). Levelling and
*Grid traverse lines only* then need **Tie-line values** set to the code the survey
documentation gives, e.g. `4`. If no value matches, the error lists the values the
column holds. Levelling can also find the ties by direction.

## 5. Real airborne line data: USGS Santa Fe East survey

The USGS publishes the raw line data and the final grid of a helicopter survey
flown in December 2005 east of Santa Fe, New Mexico (Bankey et al., 2006, USGS
Open-File Report 2006-1170, public domain):
<https://pubs.usgs.gov/of/2006/1170/>. Download *downloads → linedata →
sfelinedata.zip* (135 MB of text, 553 943 records) and, to compare, *downloads →
grids → sfemaggrd.zip*. Read `appA` (the contractor's report) and
`sfe_05_meta.txt` first.

| Step | Setting | Why |
|---|---|---|
| Import `sfelinedata.xyz` | delimiter *whitespace*, no header row, 21 column names from the documentation; field = `airmag`, x/y = `nad27_x`/`nad27_y`, lon/lat = `longitude`/`latitude`, elevation = `galt`, line = `line`; total field | `airmag` is the raw magnetometer channel; the `Line`/`Tie` tags give the line types |
| CRS | **EPSG:26713** (NAD27 / UTM zone 13N) | the grids are in NAD27; with the 3-parameter datum shift named in the USGS grid file, the file's longitude/latitude give its NAD27 coordinates to 0.4 m (median). The import warns that x/y and longitude/latitude are 52 m apart: expected, because the longitude/latitude are WGS 84 |
| QC | defaults | 94 327 records have no `airmag` value (`*`); the 2 records at longitude = latitude = 0 are flagged |
| Diurnal | *base values in a column*: `bmagf`, datum value 50 700 nT | reproduces the contractor's `magd` to the file's 0.01 nT |
| Main field | fixed date 2005-12-05, heights from `galt` | |
| Levelling | **network_robust** | three tie lines carry a level error of about −180 nT, and on one it changes along the tie (see below) |
| Gridding | minimum curvature, 50 m, blanking 300 m, **Grid traverse lines only** | the USGS grid is 50 m and leaves out the tie lines |
| Microlevelling | azimuth 90°, line spacing 200 m, factor 4, amplitude limit 2 nT | the parameters in the USGS report |

What to look at:

- **Levelling with the ties fixed makes it worse here.** The operation warns and
  names the three ties (2680, 2682, 2712) whose median misfit stays near −180 nT:
  the contractor corrected them by +180 nT. The network methods adjust the ties too.
- **A tie whose error changes along its length.** On its six northernmost
  crossovers, tie 2712's misfit is only −87 to −152 nT, against −180 nT along the
  rest. Least squares lets those six crossovers pull the northern lines by
  11–23 nT; `network_robust` down-weights them.
- **The main field.** The contractor's `igrf` channel, labelled "IGRF 2000 value",
  equals IGRF-14 on 2005-12-05 plus a constant 169.1 nT; after a plane is removed,
  0.02 nT is left. The constant is unexplained (IGRF-14 at epoch 2000.0 does not fit
  either). A constant does not change the anomaly pattern, but it moves the whole
  map.
- **The result.** The final grid equals the USGS grid plus a constant 82.0 nT,
  with a std of 3.3 nT about it and a correlation of 0.9996 (165 763 common nodes).
  The constant comes from two sources: the 169.1 nT of the main field, and the
  levelling datum. The network methods keep the mean tie correction at zero, which
  moved the lines by −87.3 nT (median). The difference shows east–west bands, one
  line wide, of a few nT: the two levellings differ line by line. It also shows
  scattered spikes over the steepest anomalies, where the two gridding programs
  differ.

  ![Santa Fe East: the toolkit's final grid, the USGS grid and their difference](images/sfe_validation.png)

## 6. A large survey: Geoscience Australia's Yathong line data

Geoscience Australia delivers the line data of government surveys on request
through its Geophysical Archive Data Delivery System. The Yathong survey (P5023,
New South Wales, 2023) arrives as a 1.2 GB zip. Inside is one ASEG-GDF2 file of 24
million records (7.7 GB), with its `.dfn` and a `.des` that describes the survey;
read the `.des` first. The scripts in `examples/ga_yathong` repeat what follows.

| Step | Setting | Why |
|---|---|---|
| Import the `.dat` | field `mag_1_diur_igrf`, **Anomaly**; x/y `EASTING`/`NORTHING`, lon/lat, line, line type, elevation `gnss_height_geoid`; **Columns to import**: also `DATE`, `igrf` and the two later stages, `_tie` and `_tie_micro` | the file holds the anomaly after the contractor's diurnal and main-field corrections, before and after their levelling; leaving out the other 9 channels saves 1.7 GB |
| CRS | **EPSG:7855** (GDA2020 / MGA zone 55), filled in from the field attributes | the check reports that the longitude/latitude are GDA94, 1.6 m away: the file's own labels contradict each other |
| Levelling | **network_robust**, line types from the column, **Tie-line values `4`** | 2 marks the traverse lines, 4 the ties; the toolkit checks the code against the line directions |
| Gridding | minimum curvature, 100 m, blanking 400 m, **Grid traverse lines only**, tie-line values `4` | a 50 m grid of this survey would need about 5.5 million nodes, above the toolkit's limit of 4 million |
| Microlevelling | azimuth 90°, line spacing 200 m, factor 4, amplitude limit 2 nT | as for Santa Fe East |

What to look at:

- **Your levelling and the contractor's agree line by line** to 0.03 nT (std). The
  crossover misfit falls from 3.41 to 0.56 nT RMS; the contractor's tie-levelled
  channel has 0.48 nT. The contractor moved the tie lines too, by up to ±2 nT;
  holding the ties fixed leaves twice the misfit.
- **The main field.** The `igrf` channel is IGRF-13 at one date for the whole
  survey, not IGRF-14: the two differ by about 39 nT here, because IGRF-13's
  forecast of the field after 2020 was wrong at this site. See theory note 2.4.
- **Microlevelling** removes about as much as the contractor's (0.32 against 0.43 nT RMS), but not in the
  same places. Its method is not described in the file, so it cannot be reproduced.

## 7. Modelling: what could cause this anomaly?

Both tools below answer "*could* the ground look like this?", never "*does* it?". Many
different models explain the same data equally well. Theory note 5.7–5.8 explains why, and what
can be trusted. The examples use the anomaly grid from section 1 (cell 2.5 m, blanking
15 m); your numbers may differ in the last digit.

### A profile with bodies in a section

![Section tab: bodies below a profile, the readings and the calculated anomaly](images/gui_section.png)

1. On the anomaly grid, click **Profile** in the map toolbar, then two points on either side of
   the long dyke, at right angles to it; for example from (601218, 5207142) to
   (601382, 5207028). *Extract profile from grid* opens with the coordinates filled in, where you
   can also type them. Run it.
2. Select the new profile and click the suggestion **Model this profile**. The **Section** tab
   opens with one body under the anomaly. Points are the readings, the black line is the
   model's anomaly with the regional, the dashed line the regional alone.
3. Check **main field** (48 735 nT, I 63.7°, D 5.0°) and **sensor height** (2 m).
4. Choose *Position and susceptibility* and press **Fit**. The misfit falls to about 1.3 nT, with
   the body's top at about 13 m. The dyke's top is really at 10 m.
5. Fit again with *Shape and susceptibility*: about 0.7 nT, top at 11 m, and the body now dips the
   way the true dyke does.
6. **Now try to prove yourself wrong.** Delete the body, add a **Dipping dyke**, and type its four
   corners (distance, depth) in the table. Fit *Position and susceptibility* for each:
   - dip 75° to the south-east: (97.4, 10), (102.6, 10), (118.7, 70), (113.5, 70) fits to about 0.8 nT;
   - the same dip to the north-west: (97.4, 10), (102.6, 10), (86.5, 70), (81.3, 70) only to 2.8 nT.

   So these data decide the direction of dip. They do *not* decide the thickness: this dyke, 5 m thick
   with 0.034 SI, fits as well as the body of step 5, about twice as thick with 0.019 SI.
7. **Save model** stores the model with the calculated anomaly and the misfit, as a dataset
   marked as made from your profile.

In the section: drag a corner to change a body, or its inside to move it; double-click an edge to
add a corner; right-click a corner to remove it. The panel beside it takes exact numbers, and
the body's extent to the **left and right** of the line. The ends are important: a short body modelled
as endless comes out too shallow and too weak.

You can also model one line of a survey directly (**Model a line**); readings taken at different heights
are then used at their heights, if you give the elevation column.

### A 3-D inversion of a grid

![A layer of the 3-D model at 41–48 m depth: the dyke, the sphere, and the reversed block in blue](images/gui_model_slice.png)

1. Remove the regional first, if there is one. Use a grid of the **total-field anomaly**, not of a
   derivative or the analytic signal. Anomalies should not be cut off at the grid's edge.
2. Select the anomaly grid and choose **Model → 3-D susceptibility inversion**. The main field is
   filled in if an IGRF step is in the dataset's history. Give the **sensor height**: 2 m.
3. Set the **data error** to what you believe the grid's errors are. Here 1 nT. If you leave it
   empty it is estimated from the range of the data, which is 5.3 nT here: too much, and the model
   is then blurred and too deep. If your survey has tie lines, measure it: grid with **Grid traverse
   lines only**, then run **Interpret → Sample grid at survey points**. *On the tie lines (RMS)* is the
   grid's error. When the misfit shows that the error was too large, the program says so and
   suggests **Use a smaller data error**.
4. With cell size 5 m, depth 80 m and the other settings left alone, it takes about two minutes.
   **Stop** ends it.
5. **Read the warnings.** Here they matter: *the anomaly's lows are 109 % of its highs; one body
   magnetised along the main field gives about 15 %*. Some rock may be magnetised in another
   direction. Also, the strongest cells lie at the model's base, under the survey's edge. The data
   are fitted to their error, and the model is still wrong.
6. Select the model. Because of that warning, **Allow reversed magnetisation** is among the suggested
   steps: it opens the inversion again with **lowest susceptibility −1**. Run it (about half a minute). Three bodies appear:

   | Body | Found | True |
   |---|---|---|
   | Sphere | 23 m deep, 1 m off on the map | centre at 18 m |
   | Dyke | along its strike, broken beside the block; strongest near its base | 10–70 m deep, unbroken |
   | Block | *negative* susceptibility, 44 m deep, 22 m off on the map | 12–35 m, magnetised against the field |

7. Look at the result:
   - **Map**: the depth slider steps through the layers. *Depth slice of a 3-D model* saves one as a
     grid.
   - **Profile**: two vertical sections through the strongest cell. For a section along a line of
     your own, click **Profile** in the map toolbar and then two points.
   - **3D**: the cells above a cut-off. The cut-off is your choice, and the shape you see depends on
     it.
   - the **misfit** grid: it should look like noise.
8. Change the data error, depth and zero level and compare. Interpret what stays the same.
9. **Export** (right-click the model): UBC-GIF mesh and model for other inversion programs, CSV with
   one row per cell, or VTK for ParaView.

To invert one anomaly of a large survey, zoom to it on the map, click **Cut out** in the map toolbar,
and invert the window. Leave room on all sides: the field should return to its background level.
For a real survey over a real orebody, with what came out right and wrong, see
[Pea Ridge](../examples/usgs_pea_ridge/README.md).

What you may take from it: *where* on the map magnetic rock lies, and its rough depth (too deep rather
than too shallow in our tests). What you may not: the rock's susceptibility, its volume, or the faint
deep parts.

## 8. Map controls

The map toolbar sits to the right of the tabs. On narrow windows the inactive tabs
shrink to icons, and on very narrow ones the map tools move to a second row.

- **Home / Pan / Zoom**: reset the view, drag the map, zoom to a rectangle.
- **Colour scale**: each entry shows its colours. The default is `magrainbow`,
  the standard colours of published aeromagnetic maps: blue for lows, through
  green and yellow, to red and magenta for highs. Derivatives and residuals,
  which are centred on zero, open in the diverging `RdBu_r`. Choose another scale
  and it becomes your default for data of that kind, also in the 3D tab and the
  next time you start the program. The rainbow's brightness jumps around yellow
  and cyan, and the eye can read those jumps as edges that are not in the data
  (Crameri et al., 2020): to check whether an edge is real, look at it in a
  perceptually uniform scale (`viridis`, `cividis`, `magma`), where equal steps
  in value look like equal steps in colour.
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
- **Cut out** (the crop button): zoom to an area, then click it. *Cut out part of a
  grid* opens with the edges of that area filled in. Use it to invert one anomaly of
  a large survey.
- **Compare** (for results computed from a grid): the input grid and the result
  side by side, with linked zoom. It shows exactly what a transform did.

  ![Compare view, dark theme](images/gui_dark_compare.png)
- The **cursor read-out** (status bar) shows the position and the grid value, or
  the nearest record's value, line and distance. Far from data it says so instead
  of reporting a distant record.
- **Save**: PNG, SVG or PDF at 300 dpi, always in the print-ready light style.
- Longitude/latitude datasets are drawn in degrees, with the 1/cos(latitude)
  aspect, before you project them.

## 9. Things the software will refuse (by design)

| Request | Why it is refused | What to do |
|---|---|---|
| IGRF removal on data declared as an anomaly | removing the main field twice | check what the values are; *Declare metadata* if the declaration was wrong |
| RTP of an absolute total field | the operator applies to anomalies | remove the main field first |
| Gridding longitude/latitude | metre cell sizes are meaningless in degrees | **Project coordinates** first |
| Diurnal correction with one dataset in UTC and one naive | clocks may differ | declare both time zones on import |
| Numeric time column without a stated meaning | seconds? hours? GPS time? | choose the time format explicitly |
| IGRF outside 1900–2030 | outside the model's validity | — |
| Inversion or profile model of an absolute total field, or of values that are not in nT (derivatives, analytic signal) | the main field would be modelled as rock; the formulas calculate an anomaly in nT | use the anomaly, before any enhancement |
| A body above the sensor, or readings inside a body | the field inside a body is another formula | lower the body, or check the sensor height |
| An inversion with too many cells | it would not fit in memory | larger cells, or a smaller part of the grid |
| Removing an imported dataset | it references the raw file | remove derived datasets instead |
