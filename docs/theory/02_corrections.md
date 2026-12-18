# 2. Magnetic corrections

Code: `corrections/diurnal.py`, `corrections/drift.py`, `corrections/lag.py`,
`corrections/igrf.py`, `corrections/levelling.py`, `transforms/microlevel.py`.

A total-field magnetometer measures |**B**|, the magnitude of the sum of:

- the **core (main) field** (~22 000–67 000 nT, varying slowly in space and over years);
- the **crustal field**, which is what we want (typically 1–1000 nT);
- the **external field**: ionospheric and magnetospheric currents, from daily
  variation (tens of nT) to storms (hundreds of nT);
- **platform and system errors**: heading, lag, levelling errors.

The order of corrections matters: **edit spikes → diurnal → main field → levelling
→ microlevelling**. This is the standard sequence (Luyendyk, 1997).

- The **lag correction** moves positions and changes no value. It can come at any
  point before levelling and gridding, which use positions. Do it first, so every
  later step works with true positions.
- A ground survey controlled by **base loops** uses the loop-drift correction in
  place of the diurnal correction.

---

## 2.1 Diurnal correction

**Principle.** A stationary base magnetometer records the external variation B(t).
Assuming it is the same at the rover:

$$T_{corr}(t) = T_{obs}(t) - \big[B(t) - B_0\big]$$

**The datum B₀** decides the absolute level of the corrected data:

- `median` (default; robust to a storm spike at the base);
- `mean`;
- `first` reading;
- a declared `value` (use this to tie several surveys to one level).

The correction does *not* remove the main field.

**Implementation.** Base readings are sorted and duplicate times averaged, with
optional smoothing. B is linearly interpolated to survey times.

- **No extrapolation**: readings outside base coverage, or inside base gaps longer
  than `max_gap_s`, are left uncorrected (NaN) and flagged.
- Both clocks must be in UTC, or the user must confirm they share the same
  undeclared zone.

**Assumptions and limitations.** Spatially uniform variation breaks down:

- with distance from the base. No general limit is given here, because none could
  be verified from a reliable source (chapter 1, "Distance");
- near the **equatorial electrojet**, where daytime variations change strongly with
  latitude within a few hundred km of the dip equator;
- in auroral zones;
- during storms. A warning is issued if the base varies by more than 200 nT
  during the survey.

**Common mistakes:**

- base clock in local time, rover in GPS/UTC;
- a base station placed near a fence or vehicle;
- correcting twice (the software refuses).

**Validation.** An exact synthetic variation is removed to < 0.05 nT, limited only
by linear interpolation of a 10 s base series. The full chain on the example data
recovers the true anomaly to the noise level (0.31 nT for 0.3 nT rover and 0.1 nT
base noise).

### Base values already in the file

Contractors often deliver the base-station reading merged into the line data, one
value per record. `corrections.diurnal_column` applies the same formula with B
taken from that column. No time matching is needed, because it was done when the
file was made; the file's documentation should say how. Records without a base
value are not corrected and are flagged.

**Validation on real data.** The USGS Santa Fe East line data (Bankey et al., 2006)
carry the raw total field (`airmag`), the base reading (`bmagf`) and the
contractor's diurnally corrected field (`magd`). The contractor's datum, found as
the median of `magd − airmag + bmagf`, is 50 700.00 nT. With B₀ = 50 700 nT, the
corrected values equal `magd` to within 0.01 nT, the file's rounding, on all
459 616 records that have the three values.

### An observatory as the base

An IAGA-2002 file (chapter 1) imports as a base-station dataset, so an observatory
can serve as the base. The correction then reports the geodesic distance from the
observatory to the survey.

---

## 2.2 Drift correction from base loops

**Principle.** A ground survey without a recording base controls the time
variation by returning to one base station at intervals. Each block of readings is
enclosed in a *loop* that starts and ends at the base. Between two visits the base
reading changes by the external-field variation plus any instrument drift.
Assuming that change is linear in time between visits:

$$T_{corr}(t) = T_{obs}(t) - \big[B(t) - B_0\big]$$

B(t) is the straight line through the base readings either side of t. B₀ is the
first base reading or a declared value. This is the diurnal formula; only the
sampling of B(t) differs: a few visits instead of a continuous record.

**Implementation.**

- Base readings are found by a value in a column, such as station `BASE`. They stay
  in the dataset, flagged.
- A table gives each loop's start, end, duration, change and drift rate.
- Readings before the first or after the last base visit are not corrected (no
  extrapolation) and are flagged.

**Assumptions and limitations.**

- The change is linear between visits. Faster variations (micropulsations, storms,
  the curvature of the daily variation) are not captured. Shorter loops capture more.
- The variation is the same at the base and at the stations of the loop, which are
  usually within a few kilometres.

**Common mistakes:**

- loops so long that the variation between visits is far from a straight line;
- a base identifier written differently in some records: matching is exact after
  removing spaces, so `Base` and `BASE` differ;
- correcting the same variation twice, with a recording base *and* loops (the
  software warns).

**Validation.** A piecewise-linear synthetic drift (0 → +10 → +6 nT at 0, 1 and 2 h)
is removed to 10⁻⁹ nT. Readings outside the loops are left uncorrected and flagged.

---

## 2.3 Lag (parallax) correction

**Principle.** A reading time-stamped t was measured where the sensor was at time
t − lag:

$$P_{reading}(t) = P_{GPS}(t - \text{lag})$$

The lag has two parts:

- the delay of the magnetometer's electronics and filters;
- the distance d between the GPS antenna and the sensor (a tail stinger or towed
  bird), which at ground speed v is a delay d / v.

Uncorrected, every anomaly is displaced along the direction of travel by v·lag.
Lines flown in opposite directions are displaced in opposite directions:

- a straight contact appears as a zig-zag across the lines (a "herringbone");
- the same peak on two opposite lines is 2·v·lag apart.

**Implementation.**

- The lag is given in seconds (needs times), records (assumes constant sampling) or
  metres along the track (needs projected x/y).
- Positions are interpolated within each line only. A reading whose shifted
  position falls outside its line gets no position and is flagged: positions are
  never extrapolated.
- Values are not changed. New coordinate columns are added and the originals kept.
- The report gives the median ground speed and the equivalent distance or time.

**Estimating the lag.** The toolkit does not estimate it. The contractor's system
documentation gives it, or a test line flown in both directions over a sharp
anomaly: if the two peaks are Δx apart, lag = Δx / (2v).

**Common mistakes:**

- a lag with the wrong sign, which doubles the herringbone instead of removing it;
- correcting data the contractor has already corrected (check the documentation;
  the software refuses a second correction of its own);
- a lag in records on data with irregular sampling.

**Validation.** Two synthetic lines flown in opposite directions at 40 m/s, sampled
at 4 Hz with a 1.25 s lag, put a Gaussian anomaly at 5050 m and 4950 m. After
correction both peaks are at 5000 m. The same lag given as 1.25 s, 5 records and
50 m gives the same positions.

---

## 2.4 Main-field removal (IGRF-14)

**Principle.** Above Earth's surface the core field is a potential field, **B** = −∇V:

$$V = a\sum_{n=1}^{13}\sum_{m=0}^{n}\Big(\frac{a}{r}\Big)^{n+1}\big[g_n^m\cos m\varphi + h_n^m \sin m\varphi\big]P_n^m(\cos\theta)$$

with a = 6371.2 km and Schmidt semi-normalised Legendre functions P. The
components follow by differentiation:

- B_r = −∂V/∂r
- B_θ = −(1/r)∂V/∂θ
- B_φ = −(1/(r sin θ))∂V/∂φ

X = −B_θ (north), Y = B_φ (east) and Z = −B_r (down). These are then rotated from
geocentric to geodetic (WGS84) axes by the angle between geodetic and geocentric
latitude. The anomaly is ΔT = T − |F_IGRF|.

**Time.** Coefficients are interpolated linearly between 5-year epochs (1900–2025),
and the predictive secular variation is applied from 2025 to 2030. Dates after 2025
trigger a warning, because a geomagnetic jerk around 2024 has already degraded the
forecast (Beggan et al., 2026). Dates outside 1900–2030 are refused.

**Inputs.** Geographic positions (lon/lat columns, or x/y with a declared CRS),
height above the ellipsoid, and date.

Using MSL heights instead of ellipsoidal heights ignores the geoid undulation (up
to ±100 m). With main-field vertical gradients of roughly 0.01–0.03 nT/m, that
costs at most a few nT, nearly constant over a survey.

**Guardrails.** The software refuses data declared as an anomaly and data already
corrected. It warns when values are outside Earth's field range, or when no diurnal
correction is recorded.

**What it does not do.** IGRF has a resolution of about 3000 km. For a small survey,
subtracting it removes essentially a constant plus a gentle gradient. Long-wavelength
crustal fields and residual external fields remain.

**Validation:**

- Σₘ(Pₙᵐ)² = 1 for every degree (a Schmidt-normalisation identity);
- an exact axial-dipole solution;
- derivatives checked by finite differences;
- independent comparison with `ppigrf`: ≤ 0.0003 nT at model epochs, ≤ 0.17 nT
  between epochs. The latter difference comes from decimal-year versus
  calendar-time interpolation and is far below IGRF's own uncertainty.

### Lesson from real data: a reference field is partly a forecast

Each IGRF generation is fitted to the field already observed and *forecasts* the
next five years with a secular-variation term. When the next generation comes out,
the years that were forecast are replaced by what was observed. The anomaly of a
survey processed with the old generation then sits at a different level.

Geoscience Australia's Yathong survey (central NSW, flown May–September 2023) shows
how much this can matter. Its `igrf` channel was compared with the toolkit's model
on every 200th record (120 148 points), using the records' positions and GNSS
heights:

| Model | Evaluated at | Model − contractor | Left after a plane |
|---|---|---|---|
| IGRF-14 | each record's date | −43.1 nT (std 0.80) | 0.68 nT |
| IGRF-14 | one date, 2023.5 | −42.7 nT (std 0.38) | 0.008 nT |
| IGRF-13 | one date, 2023.5 | −3.9 nT (std 0.10) | 0.005 nT |

Two things follow:

1. **One date for the whole survey.** Evaluated at a single date, the model
   reproduces the contractor's channel to 0.005–0.008 nT once a constant and a plane
   are removed. Evaluated at each flight's own date, 0.68 nT is left: the field
   changed by about 2 nT while the survey was flown. With a single date, that change
   stays in the data, and the tie-line levelling absorbs it with everything else.
2. **IGRF-13, not IGRF-14.** The survey was processed in 2023, before IGRF-14 was
   released. At the survey centre the two generations agree to 0.4 nT in 2020. But
   IGRF-13 forecast the total field to *rise* there by 4.3 nT a year, while IGRF-14,
   fitted to the field observed since, has it *falling* by 6.9 nT a year. By mid-2023
   they are 38.9 nT apart. The remaining 3.9 nT with IGRF-13 depends on the date
   chosen and on the height reference, which the file does not state.

For an anomaly map, a constant and a gentle plane change nothing. For joining
surveys processed in different years, they matter: the levels differ by tens of nT
for this reason alone. Australia's national compilation levels each survey to common
reference lines (the AWAGS traverses), and differences like this are one reason it
has to. The comparison script is
[examples/ga_yathong](../../examples/ga_yathong); the IGRF-13 table comes from the
IAGA (Alken et al., 2021).

---

## 2.5 Tie-line levelling

**Principle.** Traverse lines and perpendicular tie lines cross at crossover points.
There the misfit δ = T_tie − T_line measures the relative level error. The crossovers
are found by exact segment intersection, with values interpolated along each line.

| Method | Model | Assumes |
|---|---|---|
| `ties_fixed_constant` | each line shifted by the median of its δ | ties are correct |
| `ties_fixed_linear` | δ = a + b·distance per line; held constant beyond the end crossovers | ties are correct; ≥ 2 crossovers |
| `network_least_squares` | offsets c for all lines **and** ties: c_line − c_tie = δ, with mean tie offset 0 | constant level errors |
| `network_robust` | the same network, solved with Huber weights | constant level errors, except at a minority of crossovers |

**Which method by default.** `network_robust` is the default. Holding the ties fixed
assumes that the ties are right, and on both real surveys checked so far they were
not: on Santa Fe East three ties were 180 nT off, and on Yathong the contractor
moved its ties by up to 4.5 nT relative to each other (see the two lessons below).
The robust network repairs errors on the ties and also resists the few crossovers
that disagree with the rest. On the synthetic tests it is exact wherever least
squares is, and better where a tie's error changes along its length. Choose a
ties-fixed method only when the ties are known to be right, for example when they
were levelled to a reference beforehand.

**The robust network.** Least squares lets every crossover pull with a force that
grows with its misfit. A few bad crossovers (a spike at a crossing, or a level
error that changes along a tie) can then shift whole lines. `network_robust`
solves the network by iteratively reweighted least squares with Huber weights
(Huber, 1964):

$$w_i = \min\!\left(1,\ \frac{k\,s}{|r_i|}\right),\qquad s = 1.4826\ \mathrm{median}|r|,\qquad k = 1.345$$

r is the misfit left after levelling. A crossover within k·s keeps its full weight.
A larger one counts only as much as one at k·s. The crossover table gives every
weight, so you can see which crossovers were down-weighted and why.

**Implementation details.**

- The crossing is found from the positions, whether or not the records there have
  a value. The value at the crossing is interpolated along each line between the
  nearest records that have one, if they are at most 5 median steps apart. A
  crossover in a longer gap is not used, and the number is reported.
- A per-line table gives each line's and tie's number of crossovers, correction,
  and median misfit before and after.
- If the median |misfit| is larger after levelling than before, the operation
  warns. For the ties-fixed methods it names the ties with the largest median
  misfit left.

**Limitations.**

- Steep gradients at a crossover cause interpolation misfits that are not level
  errors (the median and the robust weights reduce their influence).
- Height differences between line and tie are not modelled.
- A level error that changes along a tie is not modelled. `network_robust` limits
  its damage to the lines but leaves it on the tie.
- The absolute level is unrecoverable.
- If no line or tie joins two groups of lines (two survey blocks with their own
  ties, say), no crossover says how their levels compare. The network methods level
  each group within itself, but the offset between the groups is arbitrary. The
  operation counts the separate networks and warns when there is more than one.

**Common mistakes:**

- holding the ties fixed without checking them. "Ties fixed" means every error on
  a tie goes into every line it crosses;
- judging a levelling by the RMS misfit alone. The RMS is dominated by the largest
  misfits; also look at the median and at the per-tie table.

**Validation.**

- Synthetic survey with ±5 nT random line offsets: the RMS crossover misfit drops
  by more than 95 %, and the levelled data equal the truth to within a constant
  (std < 0.1 nT).
- Airborne example: network adjustment reduced the misfit from 3.69 to 0.20 nT RMS.
- One tie with a +100 nT error among four: `ties_fixed_constant` levels every line
  exactly (the median ignores one tie in four); `ties_fixed_linear` leaves residuals
  of −40, +70, −20 and −10 nT at the four ties, as worked out by hand, and warns;
  the network adjustment fits every crossover.
- A tie 60 nT out over its last two crossovers: least squares shifts those two
  lines by more than 5 nT; `network_robust` levels every line to within 0.05 nT
  and gives the two crossovers weights below 0.05.
- ±5 nT errors on the ties as well as the lines: both network methods level
  every line exactly; `ties_fixed_constant` leaves errors with a std of 0.8 nT.
- Two survey blocks that no line or tie joins: each is levelled exactly within
  itself, and the operation warns that their relative level is not fixed.

### Lesson from real data: the USGS Santa Fe East survey

The survey (Bankey et al., 2006) has 268 east–west lines 200 m apart and six
north–south ties 1.5 km apart, with 1 343 crossovers. The misfits of the
IGRF-corrected data show the problem at once: on ties 2680, 2682 and 2712 the median
misfit is −172 to −185 nT; on the other three it is +3 to +5 nT. The contractor
corrected those three ties by +180 nT.

| Method | RMS misfit (nT) | Median \|misfit\| (nT) | Northern lines vs contractor |
|---|---|---|---|
| before levelling | 113.47 | 9.59 | — |
| `ties_fixed_constant` | 112.29 | **10.45** (worse; warning names the three ties) | 0.0–1.5 nT |
| `ties_fixed_linear` | 85.71 | **76.18** (worse) | 10.9–25.5 nT |
| `network_least_squares` | **8.16** | 3.77 | 10.7–23.0 nT |
| `network_robust` | 8.71 | **3.00** | 2.0–3.7 nT |
| contractor's levelled channel | 9.73 | 3.76 | — |

*Northern lines vs contractor*: the median difference from the contractor's
levelled channel on the five northernmost lines, after removing the survey-wide
median difference.

What it teaches:

1. **Holding the ties fixed cannot repair a tie.**
   - 263 of the 268 lines cross five ties, two of them in error. The median of five
     follows the three good ties. `ties_fixed_constant` therefore levels those
     lines well: the northern lines are within 1.5 nT of the contractor's.
   - The three bad ties keep their −180 nT misfits. The RMS hardly changes, and the
     warning names them.
   - `ties_fixed_linear` fits a trend through each line's misfits, so the bad ties
     pull the trend and their error spreads into the lines.
2. **The network methods repair the ties.** The relative tie levels found by
   `network_robust` agree with the contractor's tie corrections within 8.2 nT.
   The three ties come out 174–190 nT above the other three.
3. **A level error can change along a tie.**
   - On its six northernmost crossovers (lines 1–50), tie 2712's misfit is only
     −87 to −152 nT. Along the rest of the tie the median is −180 nT.
   - One constant per tie cannot fit both. Least squares lets those six crossovers
     pull the northern lines by 11–23 nT.
   - The robust weights on those crossovers (0.07–0.26) prevent it.
4. **The lowest RMS is not the best levelling.** Least squares has the lowest RMS
   by construction. The robust solution has a slightly higher RMS but a lower
   median, and it does not distort the northern lines.

### A second contractor: Geoscience Australia's Yathong survey

Yathong (P5023, 2023) has 753 east–west traverse lines 200 m apart and 49 tie
lines 2 km apart: 29 957 crossovers, 24 million records. The file gives the
anomaly before levelling (`mag_1_diur_igrf`) and after the contractor's levelling
(`_tie`), so the two levellings can be compared line by line. `network_robust`
was run on the first, with the ties taken from the line-type code (4):

| | Crossover misfit, RMS | Median absolute |
|---|---|---|
| Before levelling | 3.41 nT | 2.68 nT |
| The toolkit (`network_robust`) | 0.56 nT | 0.32 nT |
| The contractor's tie-levelled channel | 0.48 nT | 0.22 nT |

Line by line, the two levellings agree. Levels are relative, so the per-line
medians of (toolkit − contractor) were compared after removing their overall
median:

- They have a std of 0.03 nT. No traverse line is off by more than 0.09 nT, and no
  tie by more than 0.20 nT.
- The per-line corrections of the two correlate at 0.9999.

The contractor's misfit is a little lower because its corrections are not all
constant. On 94 % of the lines the correction is one constant (it varies by under
0.01 nT along the line), as the toolkit's is. On the other 6 % it changes along
the line, by up to 5 nT. A constant per line cannot follow that, so some misfit is
left. The microlevelled channel reduces the misfit further, to 0.23 nT RMS (see
2.6).

**The ties are not perfect either.** The contractor moved the tie lines too:
relative to each other its tie corrections range from −2.1 to +2.4 nT. The toolkit's
network adjustment finds nearly the same tie levels (correlation 0.997). Holding
the ties fixed (`ties_fixed_constant`) leaves 1.09 nT RMS (median 0.73 nT), twice
the network result, because every line then inherits the errors of the ties it
crosses. The same lesson as Santa Fe East, at a much smaller scale: there three ties
were 180 nT off; here the errors are a couple of nT, but they still double the
misfit.

---

## 2.6 Microlevelling

**Principle.** This follows the approach of Minty (1991). The residual line noise is
estimated as N = LP_along(HP_across(T)):

- the high-pass across the lines (cut-off ≈ 4 × line spacing) keeps line-to-line
  variation;
- the low-pass along the lines keeps only slowly varying errors.

The corrected grid is T − N, and N is always output for inspection.

**Limitations (measured).**

- Random line offsets have energy at *all* across-line wavelengths. Only the part
  shorter than ~4 line spacings is separable from geology. In our test,
  microlevelling removed > 70 % of that part.
- On **clean** data, a compact anomaly about 4 line spacings wide lost ~6 % of its
  peak with the default parameters. Use `amplitude_limit` (e.g. a few nT), which
  bounds any change by construction. Always inspect the noise grid for geology.

**Clipped fraction.** With `amplitude_limit` set, the report gives
`clipped_fraction`: the share of nodes where the estimated noise exceeded the limit
and was clipped. A large share means the filter passes much that is larger than the
limit. That is usually geology, or level errors larger than microlevelling is meant
for.

### Real data: the USGS Santa Fe East survey

The USGS report (Bankey et al., 2006) describes its microlevelling in these steps:

1. A high-pass Butterworth filter is applied across the flight lines, with a cut-off
   at four times the line spacing.
2. Values above 2 nT in the high-pass grid are judged to be geology, so the removed
   values are limited to 2 nT.
3. The removed values are subtracted from the line data, and the result is gridded.

The report does not mention a low-pass along the lines, and does not give the filter
order. The removed values are in the data file: `resmag_int − miclev`, with an RMS of
0.85 nT.

Both filters were run on the same input, the USGS levelled channel `resmag_int`,
gridded at 50 m from the traverse lines. At 492 431 records, what each removed was
compared with what the USGS removed:

| Filter (2 nT limit) | Correlation with the USGS values | RMS removed (nT) | Records at the limit |
|---|---|---|---|
| this toolkit: across high-pass × along low-pass (2 000 m) | 0.55 | 1.52 | 33 % |
| across high-pass only, as the report describes | 0.46 | 1.58 | 35 % |

Neither filter reproduces the USGS values, and both remove more than the USGS did.
A microlevelling cannot be reproduced from a published description alone.

On the toolkit's own levelled data, the filter removed an RMS of 1.49 nT, and
40 % of the nodes were clipped. Microlevelling made only a small change to the
agreement with the published grid: the std of the difference went from 3.40 to
3.29 nT. Most of the remaining difference comes from the levelling (section 2.5).

### Real data: Geoscience Australia's Yathong survey

Here the contractor's microlevelled channel is in the file too, so what it removed
(`_tie − _tie_micro`) can be compared with what the toolkit removes from its own
levelled grid (100 m, traverse lines only):

- The contractor removed 0.43 nT RMS, at most 4 nT, and left the tie lines alone.
- The toolkit's filter (factor 4, 2 nT limit) removed 0.32 nT RMS, with 0.4 % of the
  nodes clipped. The correlation with the contractor's values is 0.43.
- Other cut-offs (2, 3 and 6 line spacings), with and without the limit, give
  correlations of 0.35–0.44. None reproduces the contractor's values; the
  difference is always about as large as what was removed.
- Without the 2 nT limit, the filter removes 8–20 nT at a few points on the
  strongest anomalies. That is geology, not line noise, which is why the limit is
  there.

The final grids of the toolkit and the contractor differ by a std of 0.43 nT. That
is the size of the contractor's own microlevelling (0.44 nT): after levelling to
0.026 nT of each other, the two differ only in how they microlevelled. In the
difference map this shows as east–west stripes one line wide.

**What to learn.** Microlevelling is the most subjective step in line-data
processing. Two careful processors with different filters remove the same amount of
"noise" in different places, and nothing in the data says which is right. Report
the parameters, keep the removed-noise grid, and never compare final grids from
different processors without allowing for it.
