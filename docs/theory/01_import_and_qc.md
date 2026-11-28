# 1. Data import and quality control

Code: `io/sniff.py`, `io/tabular.py`, `io/crs.py`, `qc/checks.py`, `qc/lines.py`.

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
   tags. These are suggestions you confirm.
2. **Keeps the file line number** of every record (`_source_line`), so any flagged
   value can be traced back to the raw file.
3. **Excludes and reports** malformed records (wrong number of fields).
4. **Reports, but does not convert,** suspicious numeric sentinels (−9999, 1e30…).
   Only values you list as no-data become NaN, because −9999 could in principle be
   a valid coordinate.
5. **Requires declarations**: CRS, field unit, time zone and *what the values are*
   (absolute total field / anomaly / residual / regional / unknown).
6. **Creates new columns** for conversions (`TMI_nT`, `_time`) and keeps the originals.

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

**Why √70?** For white noise of variance σ², d⁽⁴⁾ is a sum of 5 independent terms
with coefficients 1, −4, 6, −4, 1, so its variance is (1+16+36+16+1)σ² = 70σ².
Smooth geology (polynomials up to cubic) has zero fourth difference.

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
