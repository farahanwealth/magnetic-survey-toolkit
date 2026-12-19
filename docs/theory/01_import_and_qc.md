# 1. Data import and quality control

Code: `io/sniff.py`, `io/tabular.py`, `io/aseg_gdf.py`, `io/iaga2002.py`, `io/crs.py`, `qc/checks.py`,
`qc/lines.py`.

## The problem

Survey files arrive in many layouts, without reliable metadata. The worst errors
in magnetic processing happen *before any processing*:

- coordinates in the wrong datum or zone;
- a time column in local time treated as UTC (a one-hour error ruins a diurnal correction);
- µT values read as nT;
- `-9999` dummies treated as real readings;
- values that are already IGRF-corrected treated as absolute readings.

## What the importer does

1. **Sniffs** encoding, delimiter, header and Geosoft-style `Line 1010` / `Tie 5000`
   tags. These are suggestions you confirm. A first row is taken as a header only
   if it is mostly text: a data row with missing-value markers (`*`) has fewer
   numbers than the next row, but it is still data.
2. **Keeps the file line number** of every record (`_source_line`), so any flagged
   value can be traced back to the raw file.
3. **Excludes and reports** malformed records (wrong number of fields).
4. **Reports, but does not convert,** suspicious numeric sentinels (−9999, 1e30…).
   Only values you list as no-data become NaN, because −9999 could in principle be
   a valid coordinate.
5. **Requires declarations**: CRS, field unit, time zone and *what the values are*
   (absolute total field / anomaly / residual / regional / unknown).
6. **Creates new columns** for conversions (`TMI_nT`, `_time`) and keeps the originals.
7. **Cross-checks the CRS** when the file has both x/y and longitude/latitude (below).

### How column roles are suggested

The file type (CSV, TXT, XYZ) does not matter; the **column names and values** do.
Each column is scored against each role:

1. **Name evidence.** Exact names (`easting`, `tmi`), the base name once units and
   digits are stripped (`MAG4(nT)` → `mag`, `LAT(DEG)` → `lat`), the first word of
   compound names (`MAG_SEA`, `UTM_E`), or any word of the name.
2. **Units in brackets.** `(nT)` or `[nT]` supports *field*, `(deg)` supports lon/lat,
   `[m]` supports coordinates and elevation.
3. **Penalties.** Index columns (`LON-I`, `LAT-I`) and error or model columns
   (`MAG_ERR`, `IGRF`) are not taken as coordinates or field.
4. **Value checks.** A "latitude" outside ±90 or a "longitude" outside ±360 is rejected.
5. **Value fallbacks** for unnamed columns, at low confidence:
   - two large-number columns → x, y;
   - a median of 15 000–75 000 nT → an absolute field;
   - the only remaining decimal column next to coordinates → field (grids exported as XYZ);
   - HH:MM:SS values → time.

Every suggestion is shown with its reason, and other possible magnetic columns are
listed (e.g. `MAG_SEA`). Suggestions are never final: check them in the dialog.

### No-data markers

Many products mark missing values with a number rather than an empty field: −9999,
1e30, or 500 in EMAG2 extracts. The importer flags any value that is repeated far
more often than other values *and* sits at the column's minimum or maximum. In the
dialog, such a value in the field column is entered in **No-data values** once (you
can clear it). No-data values are matched numerically, so `500` matches `500.000`.

### Time

Times are converted to UTC only when you declare the zone of the recording clock.
Time-of-day columns need a date; midnight rollover is detected when time decreases
by more than 12 h. **Numeric times are refused** until you say what they mean,
because 3600 could be seconds of day, GPS seconds or something else.

A survey flown over several days with only a time of day in the file (and no
flight-to-date table) cannot be given correct times. Leave the time column
unmapped: corrections that need time will then refuse rather than use wrong dates.

### x/y against longitude/latitude

Many files carry both projected x/y and longitude/latitude. When both pairs are
mapped and the declared CRS is projected, the import compares them:

1. The longitude/latitude are projected with the declared CRS, taken in its own
   datum, so no datum transformation is involved.
2. Their distances to the x/y are measured, on up to 5 000 records spread evenly.
   Records at (0, 0) are left out.

| Median distance | Verdict | Meaning |
|---|---|---|
| ≤ 5 m, plus the rounding of the longitude/latitude | agree | the x/y are in the declared CRS |
| 5 m to 1 km | datum | the two pairs are probably in different datums |
| > 1 km | wrong | the x/y are not in the declared CRS |

Why these limits:

- Realisations of one datum (WGS 84, GDA94, NAD83, ETRS89) differ by a metre or two.
- Older datums differ from these by tens to hundreds of metres. At Santa Fe, NAD27
  and WGS 84 are 52 m apart.
- A wrong zone, hemisphere or false origin moves the points by hundreds of
  kilometres.

For a *wrong* verdict, the import tries other CRSs:

- the declared datum in the data's own zone;
- every EPSG zone system (UTM, MGA, AMG and others named "… zone N") whose area of
  use contains the data.

It names the CRSs in which the two pairs agree, the declared datum first. Datums on
the same ellipsoid give the same projected coordinates, so this test cannot tell
them apart; the survey documentation has to. Nothing is changed: the CRS you
declare is the one used.

**Real data.** Four of the ASEG-GDF2 example file sets carry both pairs:

- MuppetTown and LooneyTunes agree with the CRS their PROJ record names, to 0.48 m
  and less than 0.01 m.
- In BowsersCastle, the columns are named `EASTMGA56`/`NORTHMGA56`, but the PROJ
  record says MGA zone 55. Projected in zone 55, the longitude/latitude land 583 km
  from the x/y; in GDA94 / MGA zone 56 they agree to 0.05 m.
- In Gondwana, the PROJ record says GDA94 / MGA zone 55, and the points land 579 km
  away. AGD66 and AGD84 / AMG zone 54 agree to 0.42 m. The set's description file
  says "AMG easting, AGD66, Zone 54".

The USGS Santa Fe East line data give *datum*, 52 m: the x/y are NAD27 / UTM zone
13N and the longitude/latitude are WGS 84.

#### Offsets smaller than 5 m, and which datum explains them

An offset within the 5 m tolerance can still mean two datums. GDA94 and GDA2020,
for example, are about 1.5–1.8 m apart in Australia: GDA2020 is fixed to the
Australian plate as it was in 2020, and the plate moves about 7 cm a year
north-east. A wrong *zone* is ruled out at that size, but the two pairs of columns
are not in one datum.

The check therefore also looks at the *direction* of the offsets. If the offset is
the same for every record (its median vector is at least 80 % of the median
distance), larger than 0.5 m and larger than three times the rounding of the
longitude/latitude, it cannot be rounding or noise. The import then searches for
what explains it:

1. **The longitude/latitude in another datum.** Each regional EPSG geographic CRS
   whose area of use contains the survey (plus WGS 84) is tried: the
   longitude/latitude are taken in it and transformed into the declared CRS with
   the transformation PROJ chooses. Worldwide reference frames (ITRF, IGS …) are
   left out: PROJ only has a zero-shift "ballpark" transformation from them.
2. **If none fits, the x/y in another datum.** The same zone on other datums is
   tried for the x/y, with the longitude/latitude in the declared datum.

A candidate fits if the median distance falls within 0.1 m, twice the rounding,
or the transformation's own stated accuracy, whichever is largest, and below a
quarter of the original offset. The message names the datum and the
transformation used. The data show only the *shift between* the two pairs, so a
fit means "these two datums", not which column pair is right. Nothing is changed.

**Real data.** Geoscience Australia's Yathong survey (P5023, 2023) labels both
pairs GDA2020, but the longitude/latitude carry `epsgcode=4283`, which is GDA94.
With GDA2020 / MGA zone 55 declared for the x/y:

- Projected directly, the longitude/latitude are 1.58 m from the x/y on every
  record (0.57 m west, 1.47 m south).
- Taken as GDA94 and transformed with "GDA94 to GDA2020 (1)", they match to a
  median of 0.005 m.

So the x/y are GDA2020 and the longitude/latitude GDA94. With GDA94 / MGA zone 55
declared instead, the check reports that the pairs match if the x/y are in
GDA2020 / MGA zone 55. For a magnetic grid with 200 m line spacing 1.6 m does not
matter, but the file contradicts itself, and the import says so rather than
assuming.

At Santa Fe East the check now names the datum too: the longitude/latitude match
the NAD27 x/y to a median of 1.4 m if they are NAD83 or WGS 84. PROJ uses a
Helmert transformation there (stated accuracy 11 m) because the more accurate
NADCON grid is not installed. NAD83, its later realisations and WGS 84 all fit,
and the message lists them: these coordinates cannot tell them apart.

## ASEG-GDF2 file sets

ASEG-GDF2 (Pratt, 2003) is the Australian standard for line data. Geoscience
Australia and the Australian state surveys publish airborne surveys in it. A data
set is a pair of files with the same name:

- **`.dfn`**: one `DEFN` record per field, giving its name, Fortran format and
  optional attributes, e.g. `DEFN 5 ST=RECD,RT=;MAG:F10.2:UNIT=nT,NULL=-99999.00,NAME=TMI`.
- **`.dat`**: the records, laid out by those formats.

Optional `.des`/`.met` description files may sit next to them, and a `PROJ` record
names the coordinate system.

**Fortran formats.** `F10.2` is a real number 10 characters wide with 2 decimals.
`I6` is an integer, `A4` text, and `E`/`D` exponent formats (`0.1234D+03` =
123.4). `256F5.0` is an *array* of 256 values, such as a gamma-ray spectrum. Arrays
longer than 16 values are not expanded into columns: this toolkit processes scalar
magnetic channels. Their width is still counted, so the following fields are read
in the right place.

**What the reader guarantees.**

- Columns, units, NULL values and long names come from the `.dfn`; nothing is guessed.
- Values equal to a field's `NULL` become missing and are counted per column.
- `COMM`, `PROJ`, `TRNS` and `HEAD` records are never read as data. How many were
  skipped is reported.
- A record much shorter than the defined width is malformed, excluded and reported
  with its line number.
- The `.dfn`, `.met`, `.des` and `.prj` are stored in the project next to the
  `.dat`, with their own SHA-256, so the import can be repeated.

**Fixed width or delimited?** The standard says fixed width, but real files are
often tab- or space-separated. The reader reads the first 300 records both ways:

- If one way misreads fewer numbers, it is used.
- If both read every number but give **different values**, the `.dfn` widths do not
  match the records. For example, `I4,F6.1` applied to `1010 51234.56` gives MAG =
  `51234`, silently losing the decimals. Splitting on spaces is then used if most
  records are longer than the `.dfn` says. Otherwise the `.dfn` widths are kept and
  the import report carries a warning to check the values.

**Departures from the standard that are accepted** (all occur in the ASEG's own
example files) are listed in the import report:

- `ST=RECORD` instead of `ST=RECD`;
- `DEFN001ST=` written without spaces;
- DEFN numbers repeated within a record type (each record type, such as `PROJ`,
  numbers its own definitions from 1, which is normal and not reported);
- `:` between attributes, or `UNIT:metres`;
- `A8,NAME=...` written without a `:`;
- `RT=DATA` declared while the records carry no `DATA` prefix;
- tab-delimited records;
- characters beyond the record width.

**The coordinate system.** Without a `PROJ` record the standard says the
projection is unknown, and the toolkit treats it as undeclared. If a PROJ record
names a coordinate system whose **EPSG name matches exactly**, the EPSG code is
*suggested*. For example, "GDA94 / Map Grid of Australia zone 55" is EPSG's
"GDA94 / MGA zone 55", EPSG:28355. In the import dialog the suggestion is entered
in the CRS box, visibly and with its source. It is never applied silently, and a
name that does not match exactly is not guessed at. The `.dfn` unit of the field
channel is compared with the unit you declare, and a mismatch is warned about.

A PROJ record can be wrong. Two of the four example sets that also carry
longitude/latitude name the wrong CRS (see *x/y against longitude/latitude* above).

**Coordinate attributes on the fields.** Files from Geoscience Australia's delivery
system carry no PROJ record. Instead the coordinate fields have attributes:
`epsgcode=4283`, or Intrepid's `IntrepidDatumString=GDA2020` with
`IntrepidProjectionString=SUTM55` (UTM zone 55 south, which on GDA2020 is MGA zone
55). Without a PROJ record the toolkit reads these:

- `epsgcode=` gives the EPSG code directly.
- Intrepid's datum and projection are turned into an EPSG name and looked up
  exactly: GDA94, GDA2020, AGD66, AGD84 and WGS 84, with UTM, MGA or AMG zones.
  Anything else is reported as not recognised.
- The x/y CRS is suggested, like a PROJ record's, and never applied silently.
- A field described two ways, and fields that name different CRSs, are reported as
  contradictions. In the Yathong file the latitude field says `epsgcode=4283`
  (GDA94) *and* `IntrepidDatumString=GDA2020`; the x/y–longitude/latitude check
  shows which is right (see above).

The `.dfn` of these files also defines a PROJ record whose `NAME=` attributes hold
values (`COORDSYS: A40: NAME=GDA94`), while the `.dat` has no PROJ record. These
definitions are not read as a coordinate system.

**Large files.** A survey can be millions of records: Yathong is 24 029 501
records in a 7.7 GB `.dat`. The first reader read the file as text in one piece and
needed about 15 times the file's size in memory (1.5 GB for a 100 MB file), so it
could not open Yathong at all. The reader (`read_dat_file`) works through it in
32 MB chunks instead:

1. The first 500 data records decide the layout: record-type prefix, fixed width or
   delimited.
2. Each chunk is split into lines with NumPy. When every line is a data record of
   the same length (the usual case) the chunk is treated as a 2-D array of bytes,
   one row per record, and each field is a slice of columns.
3. Numeric fields are converted to numbers at once with Arrow's text-to-number
   conversion, several fields in parallel. If any value in a chunk is not a plain
   number (a blank, `*`, a Fortran `D` exponent, text), that chunk's field is
   converted again with the delimited-text importer's rules, so no-data tokens and
   non-numeric values are counted exactly as before.
4. Only the numbers are kept, so the memory needed is about 8 bytes per value: the
   size of the final table, not of the text. The SHA-256 of the file is computed on
   the same pass.

On a 6-core laptop, all 21 columns of Yathong are read in 53 s with at most 4.8 GB
of memory, for a table of 4.2 GB; the whole import, with its checks, takes 77 s
and 5.6 GB.

It gives exactly what the text reader gives, value for value: this was checked on
the 12 real file sets available (the ten ASEG examples and two Geoscience
Australia AWAGS sets, 1.35 million records), with chunk sizes small enough to cut
records across chunk boundaries. Columns you do not need can be left out at import
(*Columns to import*); they are then not even converted.

## Geosoft (Oasis montaj) databases and grids

Code: `io/geosoft_gdb.py`, `io/geosoft_grd.py`.

**The problem.** Contractors and geological surveys deliver much of their data as Geosoft
databases (`.gdb`) and grids (`.grd`). Both are binary files: without a reader you need
Oasis montaj to open them.

**How a database is organised.** A table of *channels* (columns) by *lines*. The values of
one channel on one line form a block, usually compressed. A directory says where the
current copy of each block is, because an edited channel leaves its old copy in the file.
Each block has a **fiducial** start and step: the running number by which channels that were
recorded at different rates are lined up.

**What the importer does.**

- It reads every block through the directory, so an outdated copy is never returned.
- It lines up channels by fiducial. A channel recorded less often (the altimeter, say) gets
  values only at the records it was measured at; the rest stays empty. *Nothing is
  interpolated*, and a note says which channels this concerns.
- It adds the line name, its type (line or tie), flight and fiducial as columns. If a channel
  already has such a name, the added one is called `gdb_line` and so on.
- Geosoft's dummy (−1×10³²) becomes a missing value.
- It suggests the CRS stored with the x and y channels. Check it against the survey report.
- Channels with more than 16 values per record (spectra) are left out, and named.

A numeric time channel is not interpreted for you: in the survey we tested it held decimal
hours. Choose the time format in the dialog.

**Where the layout comes from.** Geosoft publishes the grid format but not the database
format. The reader was written from the specification worked out by the open-source
python-gdb project (Capriotti, 2026), without using its code. Features that were not seen in
public files may be missing; whatever does not fit the description is refused or reported.

**Grids.** Version 2 `.grd` files are read: integer or floating-point values, by row or by
column, compressed or not, with the CRS from the `.gi` or `.xml` file beside them. Rotated and
colour (RGB) grids are refused. Surfer grids have the same extension; the importer tells them
apart by their first bytes.

**Only reading.** To bring results back into Oasis montaj, export GeoTIFF or Surfer grids and
Geosoft-style XYZ, which it imports.

**Common mistakes.** An ESRI *file geodatabase* also ends in `.gdb`, but is a folder. It is a
different format and is not read. A database often holds several versions of the field (raw,
compensated, levelled, gridded residual): the channel names alone do not say which is which.
Read the survey report before you choose one.

## IAGA-2002 observatory files

Geomagnetic observatories publish their records in IAGA-2002, served by
INTERMAGNET, the USGS and BGS. An observatory can then be the base station for a
diurnal correction when you had no base of your own.

- **Header records**: label from column 2, value from column 25, and a `|` in
  column 70. Examples are `IAGA CODE  BOU`, `Geodetic Latitude  40.137` and
  `Data Type  variation`.
- **Data records**: date, time, day of year and exactly four elements, such as
  X, Y, Z, F. D and I are in minutes of arc, the others in nT.
- **Missing values**: 99999 marks a missing value and 88888 an element that was
  not observed. Both become no-data and are counted per element.
- **Time**: the format definition does not name a time standard. INTERMAGNET
  observatories time-stamp on UTC (INTERMAGNET Technical Reference Manual v6.0.0,
  sections 2.3.5 and 3.3.3), so UTC is the default and the report says why. The
  time `24:00:00` is midnight at the *end* of the day.
- **Data types**:
  - *variation*: no baselines are applied to the vector components;
  - *provisional*: baselines applied provisionally;
  - *quasi-definitive*: close to definitive quality;
  - *definitive*: final, usually published months after the observation.

**Which total field?** The diurnal correction needs F, and only its *change* with
time matters.

1. The scalar F column, when the file has one.
2. Otherwise G = F(v) − F(s) gives the scalar field back: F(s) = F(v) − G, with
   F(v) = √(X² + Y² + Z²).
3. Otherwise F computed from the vector components: √(X² + Y² + Z²), √(H² + Z²) or
   H / cos I.

For *variation* data, option 3 is refused unless you choose it explicitly. Without
baselines the vector components carry unknown offsets, so F(v) is not absolute and
its variation is distorted slightly. If you do choose it, the dataset's field kind
is "unknown".

**Distance.** The external field changes with position, so an observatory's
variation resembles your survey's less and less the further away it is. The
diurnal correction reports the geodesic distance from the observatory to the
median survey position. The toolkit gives no distance limit, because none could be
verified from a reliable source. Judge the distance with the survey's latitude
(equatorial electrojet, auroral zone) and the magnetic activity during the survey.

## Quality control: flags, not deletions

| Check | Method | Parameter | Typical mistake |
|---|---|---|---|
| Spikes (default) | Residual from a 3-point running median, r = v − median(v₋₁, v, v₊₁), against k·σ̂ | `spike_sigma` (6) | Trusting flags blindly on undersampled data |
| Spikes (option) | Hampel: \|v − median_w\| > k·1.4826·MAD_w | `spike_window`, `spike_sigma` | Flags the flanks of sharp anomalies |
| Noise level | Fourth difference d⁽⁴⁾ = v₋₂ − 4v₋₁ + 6v − 4v₊₁ + v₊₂; σ̂ = 1.4826·MAD(d⁽⁴⁾)/√70 | — | Comparing raw d⁽⁴⁾ values from software with different normalisations |
| Global outliers (off by default) | Modified z-score > 3.5 | `outlier_threshold` | Deleting the anomaly you were looking for |
| Gaps / stationary readings | Step > k × median spacing; zero step | `gap_factor` | — |
| Sampling | Time reversals; intervals deviating > x % from the median | `sampling_tolerance` | Ignoring duplicated timestamps |
| GPS | Implied speed > maximum | `max_speed` | Not setting it (walking ~3 m/s, aircraft ~90 m/s) |
| Missing fix | x = y = 0, or longitude = latitude = 0 | — | Computing the main field at 0°N 0°E |

**Why √70?** For white noise of variance σ², d⁽⁴⁾ is a sum of 5 independent terms
with coefficients 1, −4, 6, −4, 1, so its variance is (1+16+36+16+1)σ² = 70σ².
Smooth geology (polynomials up to cubic) has zero fourth difference.

**When the estimate measures the rounding.** Values stored with a fixed number of
decimals are rounded to a step q, which adds errors spread evenly over ±q/2
(σ = q/√12). The fourth difference of rounded values is a whole multiple of q.
With rounding alone its MAD is at most 2q, so the estimate is at most
1.4826 × 2q/√70 ≈ 0.35q. QC finds q from the values (the fewest decimals that hold
them all). On lines where the estimate is no larger, the report says the
magnetometer noise is below the file's resolution and cannot be measured.

Example: the USGS Santa Fe East line data are stored to 0.01 nT. On 260 of 274
lines the estimate is 0.0035 nT, exactly 1.4826 × 0.02/√70: it measures the
rounding, not the magnetometer.

**Why median-of-3 by default?** The median of three consecutive readings of a
monotonic profile is the middle reading, so the residual is *exactly zero* on any
rising or falling flank, however steep. Only isolated extremes survive. In
development, on the synthetic ground survey it found 6/6 planted spikes with 10
false alarms, while Hampel found 6/6 with 310 false alarms (`docs/VALIDATION.md`).

**The sampling rule.** A body at depth h produces an anomaly roughly 2h wide.
Station spacing should be ≲ h/2. Anomalies narrower than about two samples cannot be
distinguished from spikes by any method, and the flags will say so.

### Applying flags

`qc.apply_flags` is the only operation that edits measurements, and only on request:
set to no-data, interpolate along the line, or drop rows. It creates a new
dataset and records how many values changed; the parent keeps the originals.

## Validation

`tests/test_io.py` and `tests/test_qc.py`: planted spikes on steep steps, a white-
noise σ estimate within 5 %, malformed-line numbers, sentinels, time zones with DST,
midnight rollover, CRS warnings, and round trips through CSV, XYZ, GeoTIFF, ASC,
GRD and GeoPackage.

`tests/test_aseg_gdf.py` uses synthetic file sets with every accepted departure from
the standard. It checks:

- fixed-width, tab-delimited and `DATA`-prefixed records;
- NULLs, D exponents and arrays;
- short, long and two-way-readable records;
- the exact EPSG lookup and the PROJ suggestion;
- the unit check;
- storage of the `.dfn` with the `.dat`.

The reader was also run on the ten file sets the ASEG publishes as examples
(`docs/VALIDATION.md`).

`tests/test_iaga2002.py` uses synthetic files laid out byte-for-byte like the USGS
files. It checks:

- the header layout;
- 99999/88888;
- F from G;
- the vector-F rules;
- hour 24 and time zones;
- several files sorted and checked;
- the refusals.

As a base station, the observatory removes a synthetic variation exactly, and the
reported distance equals an independently integrated WGS-84 meridian arc to
1 mm.

`tests/test_crs_check.py` checks the x/y–longitude/latitude comparison. It covers:

- agreement;
- a wrong zone, with the right zone named;
- a wrong zone and datum, with AMG zone 54 named and MGA zone 54 not offered;
- a wrong hemisphere;
- a 55 m datum offset;
- rounded longitude/latitude;
- records at (0, 0);
- the report of an import.
