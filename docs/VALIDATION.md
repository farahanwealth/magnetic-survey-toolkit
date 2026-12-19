# Validation report

**Scope.** This report covers what has been verified, against what, with which
tolerance, and why that tolerance is appropriate. All numbers below were
*measured* with the test suite and equivalent development scripts
(magsurvey 0.1.1, Python 3.14, NumPy 2.5, SciPy 1.18, Windows 11). Run `pytest` to
reproduce them; any failure is a regression.

**What "verified" means here.** A feature counts as verified only when its output
has been compared quantitatively with something independent: an analytical
solution, an exact identity, an independently written implementation (Harmonica,
ppigrf), or a synthetic dataset whose truth is known. Running without error is
not verification.

**Test suite status:** 432 tests, all passing
(`pytest -q`, about 8 minutes; 2.5 minutes in four parallel parts). Oracle tests run when Harmonica, ppigrf and PyKrige are installed;
they were run. The real-data results below come from scripts run on the downloaded
files, which are not part of the test suite. The tests that came from them use
synthetic data built to reproduce what was found.

## How errors are measured

For grid transforms, error = max |computed − true| / max |true| over an
**interior** zone excluding 30 cells (600 m ≈ 2 source depths) at each edge.
FFT methods are inherently approximate near edges. The interior measure isolates
the operator's accuracy from edge handling, which is reported separately (filled
fraction, gain) for every real result.

## Forward models

| Check | Reference | Measured | Tolerance | Justification |
|---|---|---|---|---|
| Prism far field vs dipole (size/distance ≈ 1/50) | analytical limit | 5.6e-7 | 1e-5 | Higher multipoles decay as (size/r)² ≈ 4e-4 relative; observed is far below |
| Prism tensor trace (Laplace) | exact identity | ~1e-16 | 1e-10 | Floating-point round-off |
| Infinite slab external field | exact (zero) | < 5 nT for μ₀M = 1257 nT | 5 nT | Finite 200 km slab: edge field ~ μ₀Mt/2πR ≈ 1 nT |
| Prism vs Harmonica (2 prisms, 441 points) | independent code | 9.6e-15 | 1e-8 | Same closed form; differences are round-off |
| Dipole vs Harmonica | independent code | ≤ 1e-10 | 1e-10 | — |
| Sphere = dipole | exact | 1e-12 | 1e-12 | Identity |
| Dipping dyke, 20 vs 80 steps | convergence | < 2 % | 2 % | Stair-step discretisation |
| f̂·ΔB vs exact \|F+ΔB\|−\|F\| | bound \|ΔB\|²/2F | satisfied | — | Second-order Taylor bound |
| Polygon body with ends, rectangular, vs prism | same body, other formula | 1.8e-15 | 1e-13 | Both closed forms |
| Polygon body crossed at an angle vs rotated block | same body, other formula | 1.7e-15 | 1e-12 | Both closed forms |
| Trapezium vs a staircase of Harmonica prisms, 100 / 400 / 1600 steps | independent code | 1.2e-5 / 7.2e-7 / 4.5e-8 | 1e-4 at 400 | The difference falls 16-fold per 4 times finer steps: the staircase converges to the polygon |
| Triangular body vs a direct sum of dipoles | direct summation | < 2e-3 | 2e-3 | Limited by the size of the summed cells |
| Very long body with ends vs 2-D body | limit | 2.9e-8 | 1e-6 | The ends' effect falls with the square of their distance |

## IGRF-14

| Check | Reference | Measured | Tolerance | Justification |
|---|---|---|---|---|
| Σₘ(Pₙᵐ)² = 1, n ≤ 13 | Schmidt identity | 1e-15 | 1e-12 | Round-off |
| dP/dθ vs finite difference | numerical derivative | < 1e-7 | 1e-7 | FD truncation (h = 1e-6) |
| Axial dipole (g₁⁰ only) | exact formula | 1e-12 relative | 1e-12 | Identity |
| vs ppigrf at epochs 1950, 2000, 2020, 2025 (7 global points, 0–10 km) | independent code | 2.9e-4 nT | 1e-3 nT | Residual from WGS84 flattening constant precision |
| vs ppigrf between epochs (1965, 2010, 2024, 2027) | independent code | 0.17 nT | 0.5 nT | Decimal-year (IAGA reference practice) vs calendar-time interpolation; SV < 150 nT/yr. Far below IGRF uncertainty (several nT) |
| Validity 1900–2030; warning after 2025 | IGRF-14 specification | enforced | — | — |

## Wavenumber-domain transforms (sphere, R = 80 m, depth 300 m, 201² grid of 20 m)

| Transform | Reference | Measured error | Tolerance |
|---|---|---|---|
| 1st vertical derivative | central difference of analytical fields at z ± 0.5 m | 0.043 % | 0.5 % |
| 2nd VD = −∇²ₕ | Laplace's equation (FD Laplacian) | < 5 % | 5 % (FD Laplacian is 2nd-order accurate) |
| ∂/∂x FFT vs FD | consistency | < 2 % | 2 % |
| Upward continuation 50 m / 200 m | analytical field at height | 0.035 % / 0.40 % | 1 % |
| Downward continuation 100 m (noise-free) | analytical field | 0.044 % | 2 % |
| Downward continuation, 0.05 nT noise | trade-off test | cut-off 80 m: error > 1000 %; 400 m: 13 % | qualitative bounds |
| RTP (30°, 10°) / (60°, −20°) / (−45°, 5°) | analytical pole anomaly | 0.97 % / 0.69 % / 0.63 % | 2 % |
| RTE (30°, 10°) | analytical equator anomaly | 0.85 % | 2 % |
| RTP max gain = 1/sin²I (60°, 20°, 5°) | exact | relative 1e-6 | 1e-6 |
| RTE max gain ≤ 1 | exact | satisfied | — |
| Pseudo-inclination gain cap | exact | satisfied | — |
| UC vs Harmonica (unpadded) | independent code | 5.8e-16 | 1e-6 |
| VD (orders 1, 2) vs Harmonica | independent code (sign convention noted) | < 1e-6 | 1e-6 |
| RTP vs Harmonica | independent code | 0.14 % | 0.5 % — k = 0 / Nyquist handling; vs truth ours 0.13 %, Harmonica 0.27 % |
| Butterworth LP² + HP² = 1 | exact | 1e-12 | 1e-12 |
| Gaussian LP + HP = identity | exact | 1e-8 | 1e-8 |
| Directional filter | stripes removed / passed | 6 % residual / < 5 % change | 10 % / 5 % — taper leakage |
| RAPS depth (random field continued 60 m) | exact P ∝ e^{−2hk} | 59.7 m (untapered: 53.3 m) | 3 % |

## Gridding (synthetic line survey; 100 m lines, 10 m stations, 30 m height)

RMS error vs exact grid (signal std 10.9 nT):

| Method | RMS error |
|---|---|
| equivalent sources | 1.13 nT (1.12 nT with 50 m source spacing, as tested) |
| cubic | 1.19 nT |
| kriging (auto: gaussian variogram) | 1.22 nT |
| minimum curvature | 1.25 nT |
| linear | 1.66 nT |
| IDW | 2.12 nT |
| nearest | 3.17 nT |

Test thresholds are ≈ 1.5 × these values, to catch regressions without being
fragile. Error is dominated by across-line undersampling.

Exact checks:

- planes reproduced (linear, cubic, minimum curvature with T = 0) to 3e-5;
- IDW and nearest exact at nodes;
- tension flattens slopes away from data;
- coarse-to-fine solver agrees with the direct solver within 1 % of the field's std;
- gridding traverse lines only, with tie lines carrying a +100 nT error, gives
  exactly the grid of the traverse lines alone; with the ties included, the grids
  differ by more than 20 nT;
- kriging and equivalent sources blank exactly the same nodes as *Grid survey data*.

### Kriging

| Check | Measured | Tolerance |
|---|---|---|
| Variogram models (spherical, exponential, gaussian) vs PyKrige's functions | equal | 1e-12 relative |
| Ordinary kriging vs PyKrige, all 200 readings and the 20 nearest, 3 models | estimates within 1.4e-7, variances within 7.6e-7 | 1e-5 × data range; 1e-6 × sill |
| Readings at nodes; a constant field | reproduced exactly, variance 0; the constant | 1e-6 |
| Calibration: 3 Gaussian random fields (exponential variogram, sill 100, range 600 m, noise variance 1); 500 points predicted from 1 100 | standardised errors: mean −0.03 to +0.03, std 0.97–1.01 (true variogram), 0.96–1.01 (fitted); 3.4–4.6 % beyond 2. *Auto* chose the exponential model each time | std 0.9–1.1; 2–8 % beyond 2 |
| Quadrant search: field = y, lines 100 m apart, node 40 m from a line | nearest only: the line's value (200); quadrants: between the lines | 225–255 |
| Gaussian model on a smooth noise-free field | nugget ≥ 0.01 % of the largest semivariance; finite, bounded estimates (without it: standardised errors ≈ 5 000) | — |
| Standard-deviation grid on line data | median on the lines < half of that between them | — |
| Line survey above: kriging standard deviation vs actual error | median 0.16 nT; correlation with the error 0.21; cross-validation std 1.51, and the operation warned | reported, not a pass mark |

### Equivalent sources

| Check | Measured | Tolerance |
|---|---|---|
| vs Harmonica `EquivalentSources`, same sources and damping | predictions within 2e-10 nT; coefficients within 3e-10 relative | 1e-6 nT |
| 1 500 readings draped at 40–120 m (noise 0.3 nT), grid at 100 m vs the exact field | RMS 0.14 nT, largest error 2.8 % of the peak; minimum curvature: RMS 1.14 nT, up to 11.7 nT | RMS < 0.25 nT; < 3 %; ≥ 4 × better than minimum curvature |
| Damping by spatial-block cross-validation | misfit at the readings 0.28 nT (noise 0.3 nT) | 0.15–0.45 nT |
| Upward continuation: flat readings at 50 m, field at 300 m | largest error 0.054 nT (0.32 % of the 17.2 nT peak) | 3 % |
| Airborne example: equivalent sources at 200 m vs FFT upward continuation by 120 m of the minimum-curvature grid | inner two thirds: RMS 0.24 nT, largest 0.67 nT; whole grid: largest 3.6 nT, at the edges | reported |
| Refusals and warnings | absolute total field refused; no elevation column, downward continuation and a widened source spacing reported | — |

### 3D views

The views draw the data without changing them; large grids are averaged in blocks
for display only (800 nodes a side in the GPU view, 160 in the simple view).

| Check (GPU view, `tests/test_vtk3d.py`; run where OpenGL 3.2 is available) | Result |
|---|---|
| Drawn heights = value × the vertical scale; scale = 0.35 × exaggeration × side ÷ range | equal (1e-6) |
| Cells touching no-data nodes removed; survey lines one polyline each | yes |
| Histogram-equalised colours: colour-bar labels = field values at the quantiles | equal (1e-3) |
| Framing: the scene and its axis labels inside the view, filling ≥ 70 % of its height or ≥ 60 % of its usable width | yes |
| Picking the anomaly's peak on screen reads out the grid value there | within 3 nT of 35 nT |
| Picking a sphere under the transparent plane reads out its depth | exact |
| Camera presets: from above (north up), from the south, from the west | directions within 25° |

The interface tests check the simple view (they run without a screen), and the
self-test draws the GPU views off screen where it can. Whether OpenGL can be used is
decided by a small test drawing (a red sphere, whose pixels are counted), not by
asking VTK: on a computer without OpenGL, VTK reported support and then crashed
when drawing. All GPU drawing in the tests and the self-test happens in a fresh
process of its own, so a driver crash fails one check, with its output, instead of
ending the test run (on a Linux test server, VTK could draw in a process holding
only VTK but ended the test run when it drew next to Qt). On the development machine
(AMD Radeon, OpenGL 4.6, 150 % display scaling) every view was also driven and
photographed in a real window. Three driver and display problems found there are
handled: depth peeling and screen-space sphere points draw nothing on that driver
(both avoided), and VTK took the display scale from the screen under the mouse
rather than the screen showing the view (corrected).

## QC

| Check | Measured |
|---|---|
| Median-of-3 on 6 planted spikes (example ground survey) | 6/6 found, 10 false alarms of 2508 records |
| Hampel (window 11, 4σ) on the same data | 6/6 found, 310 false alarms (flags steep flanks) |
| Steep 400 nT step + 3 spikes | median-of-3 flags exactly the 3 spikes |
| Fourth-difference σ (white noise σ = 0.5 nT, 5000 samples) | within 5 % |
| Malformed records, sentinels, duplicates, time reversals, speed | exact counts |
| Rounding step of the values (0.01, 1, none) | exact |
| Smooth field rounded to 0.01 nT | noise estimate ≤ 1.4826·2q/√70 = 0.0035 nT on every line, and the note says it measures the rounding; with 0.05 nT of real noise added, the note is not given |
| Records at longitude = latitude = 0 | flagged; IGRF removal warns |
| x/y against longitude/latitude (synthetic points) | agreement, a wrong zone, a wrong zone and datum, a wrong hemisphere and a 55 m datum offset each get the right verdict; for a wrong zone, the right CRS is named |

## Corrections

| Check | Measured |
|---|---|
| Diurnal, exact synthetic variation, 10 s base | max error < 0.05 nT (linear interpolation of the base) |
| No extrapolation / gap flagging | exact |
| **Full chain** (raw absolute field → QC edit → diurnal → IGRF-14) vs true anomaly | constant offset −20.6 nT (base datum, expected) + scatter **0.313 nT**; expected √(0.3² + 0.1²) = 0.316 nT |
| Tie-line levelling, ±5 nT line offsets, 52 crossovers | RMS misfit reduced > 95 %; levelled = truth + constant (std < 0.1 nT), all three methods |
| Airborne example, network least squares | misfit 3.69 → 0.20 nT RMS |
| Microlevelling: line-spacing-scale striping | reduced > 70 % |
| Microlevelling: alteration of clean geology (compact anomaly ~4 line spacings) | **6.3 % of peak** with defaults (documented limitation); ≤ amplitude limit when set |
| Diurnal from base values in a column | exact (1e-9 nT); a record without a base value is left uncorrected and flagged |
| Drift from base loops: piecewise-linear drift 0 → +10 → +6 nT at 0, 1, 2 h | removed to 1e-9 nT; readings outside the loops flagged, not corrected |
| Lag: two lines flown in opposite directions, 40 m/s, 4 Hz, lag 1.25 s (peaks at 5050 and 4950 m) | both peaks at 5000 m; the lag given as 1.25 s, 5 records or 50 m gives the same positions |
| Observatory (IAGA-2002) as base station | synthetic variation removed to 1e-6 nT; the reported distance equals an independently integrated WGS 84 meridian arc to 1 mm |
| Crossovers where the value is missing | interpolated across gaps of up to 5 sample spacings; skipped and counted beyond |
| One of four ties with a +100 nT error | `ties_fixed_constant` levels every line exactly; `ties_fixed_linear` leaves −40, +70, −20 and −10 nT at the ties (worked by hand), median 30 nT, and warns, naming the worst tie; the network fits every crossover |
| A tie 60 nT out over its last two crossovers | least squares shifts those two lines by > 5 nT; `network_robust` levels every line within 0.05 nT, giving the two crossovers weights < 0.05 |
| ±5 nT errors on lines and ties (the default method, `network_robust`) | levelled = truth + constant, std < 0.01 nT; `ties_fixed_constant` leaves std 0.83 nT. The method is recorded in the history even when not given |
| Two blocks that no line or tie joins | 2 separate networks reported and warned about; each block levelled to std < 0.01 nT |
| Airborne example, all four methods | RMS misfit 3.69 nT → `ties_fixed_constant` 1.07, `ties_fixed_linear` 1.03, `network_least_squares` 0.20, `network_robust` 0.20 nT (the example's ties have 1 nT level errors) |

## Interpretation aids

| Check | Measured | Tolerance |
|---|---|---|
| Euler, sphere at 250 m, SI = 3 | median depth 251.6 m (13 solutions) | 10 % |
| Euler depth increases with SI | satisfied | — |
| THD maxima vs true block edges (20 m cells) | median distance 0.12 m (192 maxima) | 40 m (2 cells) |

## Profile models

A synthetic profile with two bodies, a regional and 1 nT noise:

| Fitted | Result | Truth |
|---|---|---|
| Susceptibility of the dyke / the block | 0.03998 / 0.01502 SI | 0.04 / 0.015 |
| Regional: constant / slope | 12.005 nT / 0.0198 nT per m | 12 / 0.02 |
| Position | within 0.04 m (dyke) and 0.28 m (block) | stated standard deviations 0.06–0.63 m |
| Depth and susceptibility of the block | correlation 0.95, named in the result | — |

These numbers hold because the shapes are right. With shapes that are not, see theory note
5.7: on the example survey's gridded dyke (top at 10 m) four models with different shapes put
the top at 12.0–13.4 m, and thickness and susceptibility cannot be separated.

## 3-D susceptibility inversion

**The solver** agrees with SciPy's bounded least squares (`lsq_linear`, BVLS) on a small problem to
1e-5 of the largest susceptibility. Its forward operator, by FFT, equals the sum of prisms.

**What it recovers.** One block (120 × 120 × 100 m, 0.05 SI), 1 % noise, default settings,
inclinations 90°, 60° and 10°:

| Depth of the block's centre | Depth of the strongest cell | Its susceptibility | Susceptibility × volume |
|---|---|---|---|
| 80 m | 116 m | 0.060–0.065 SI | 1.4–2.7 times the truth over all nine cases |
| 130 m | 139–164 m | 0.020–0.022 SI | |
| 200 m | 222 m | 0.007 SI | |

On the map, the strongest cell lay on the block's centre in all nine. Place and rough depth can be
used; susceptibility, volume and the faint deep parts cannot. The program says this with each result.

**Reversed magnetisation.** The example survey holds a sphere, a dyke and a block magnetised against
the field:

| Run | Result |
|---|---|
| Susceptibility ≥ 0, data error 1 nT | misfit reached (1.05), model **wrong**: the strongest body, 0.14 SI at 75 m, lies at the survey's southern edge, where there is none; the sphere is at 44 m. The program warned about the depth of the lows, cells at the model's base, anomalies cut at the edge and the high susceptibility |
| Susceptibility ≥ −1 SI, data error 1 nT | sphere at 23 m (true centre 18 m), 1 m off on the map; dyke on its strike, strongest at 75 m, near its base (true 10–70 m); reversed block −0.018 SI at 44 m (true 12–35 m), 22 m off on the map |

The warning that compares the depth of the lows with a single induced body was calibrated on 6 shapes
at 8 inclinations: no false alarm in 48 induced cases; 38 of 42 reversed cases found away from 30°
inclination, and **none** at 30°.

**Data error.** The sphere's depth came out as 38, 28 and 23 m for a data error of 5.3, 1.5 and
0.6 nT. Overstating the error blurs the model and moves it down.

**Noticing too large a data error.** With the right error, the misfit should have little pattern. The
program measures it as the correlation between neighbouring cells and warns above 0.75. Three
synthetic line surveys (200 m lines, two spheres, gridded at 50 m, so that the grid's true error is
known; `examples/usgs_pea_ridge/misfit_pattern.py`) gave:

| Data error used | Correlation | Strongest cell | Warned |
|---|---|---|---|
| half the true error | 0.11–0.21 | 1–10 % below the sphere's centre | no |
| the true error | 0.59–0.66 | 23–33 % below | no, in all three |
| twice | 0.77–0.87 | 23–55 % below | yes, in all three |
| four times | 0.86–0.95 | 47–109 % below | yes, in all three |

With eight times the error the correlation was 0.92–0.98, and one model put the body at the surface.
The correlation is not 0 with the right error because a grid's own errors are alike between the lines.

## Reproducibility

- Recipes replay **bit-identically** (content hashes): 4-step airborne chain,
  11-step ground chain, and the CLI replay.
- Raw files are byte-identical after processing (SHA-256 verified).

## Real data: USGS Santa Fe East, raw line data processed end to end

Source: Bankey, V., Grauch, V. J. S., Drenth, B. J., & Geophex, Ltd. (2006), USGS
Open-File Report 2006-1170, <https://pubs.usgs.gov/of/2006/1170/> (public domain;
not redistributed).

The survey is a helicopter survey flown in December 2005 east of Santa Fe, New
Mexico:

- 268 east–west lines, 200 m apart, and six north–south tie lines;
- the raw line data `sfelinedata.xyz`, with the contractor's channels at each stage
  (`airmag` raw, `bmagf` base, `magd` diurnally corrected, `igrf`, `magdh` and
  `resmag_int` levelled, `miclev` microlevelled);
- the final grid `sfemag.gxf`, 50 m.

The scripts that produced these numbers are in
[examples/usgs_santa_fe_east](../examples/usgs_santa_fe_east/). The run used a
12-thread AMD CPU (AMD64 Family 23 Model 96), Python 3.14 and the code released as
magsurvey 0.1.1:

- the 8 processing steps took 44–65 s;
- the whole script, with the comparison runs, took 74–105 s.

These are two runs on the same machine; every step was about 1.5 times slower in
the first.

| Step | Toolkit result | Compared with |
|---|---|---|
| Import | 553 943 records, 274 line tags, 0 malformed records; 17–26 s | — |
| CRS | the import warns that x/y and longitude/latitude are 52 m apart: different datums | documented: x/y NAD27 / UTM 13N, longitude/latitude WGS 84. With the 3-parameter shift named in the grid file, they agree to 0.40 m median (0.79 m largest) |
| QC | noise at the rounding level on 260 of 274 lines (≤ 0.0035 nT; values rounded to 0.01 nT); flags: 189 spikes, 94 327 missing field values, 107 missing positions, 2 records at (0, 0), 822 duplicate positions | — |
| Diurnal (base column `bmagf`, datum 50 700 nT) | equal to the contractor's `magd` within 0.01 nT (the file's rounding) on all 459 616 records with the three values | `magd` |
| IGRF-14 (2005-12-05, heights `galt`) | the contractor's channel equals ours + 169.10 nT; a plane fitted to the difference (slope 0.023 nT/km) leaves 0.018 nT std | `igrf`, labelled "IGRF 2000 value". IGRF-14 at epoch 2000.0 differs from it by 428.6 nT (std 0.82 nT), so it is not the model at 2000.0 either. The constant is unexplained |
| Contractor's residual | `resmag_int` = `magdh` − `igrf` within 0.01 nT on all 459 526 positioned records | — |
| Levelling (`network_robust`) | RMS misfit 113.47 → 8.71 nT; median \|misfit\| 9.59 → 3.00 nT; 1 343 crossovers; 341 down-weighted | contractor's levelled channel: 9.73 nT RMS, 3.76 nT median. Relative tie levels agree with the contractor's tie corrections within 8.2 nT |
| Levelled vs contractor | per-line median difference: std 3.20 nT about the constant | `resmag_int` |
| Gridding (minimum curvature, 50 m, blanking 300 m, traverse lines only) | 408 627 points, 185 110 nodes, data misfit 0.27 nT RMS, 5.7 % blanked; 9–12 s | — |
| Microlevelling (2 nT limit) | removed 1.49 nT RMS; 40 % of nodes clipped; correlation with what the USGS removed 0.42 | `resmag_int − miclev` |
| **Final grid** | equals the USGS grid + 82.0 nT: std 3.29 nT, correlation 0.9996, 165 763 common nodes | `sfemag.gxf` |
| Our grid of the USGS's own `miclev` channel | median −0.01 nT, std 1.41 nT, correlation 0.99993 | `sfemag.gxf` |
| Recipe | 8 steps; raw files verified unchanged (SHA-256) | — |

What the numbers mean:

- **The constant of 82.0 nT** has two parts. The main field accounts for 169.1 nT.
  The levelling datum accounts for −87.3 nT: the network keeps the mean tie
  correction at zero, which moved the lines by −87.3 nT (median).
- **The 3.29 nT scatter** is mostly levelling: the per-line differences from the
  contractor's levelled channel have a std of 3.20 nT.
- **Gridding** alone accounts for 1.41 nT. That is the std when the toolkit grids
  the USGS's own final channel. Its differences above 5 nT (2 041 nodes) sit on steep
  gradients: their median horizontal gradient is 503 nT/km, against 87 nT/km
  overall.
- **Levelling methods:**

  | Method | RMS misfit (nT) | Median \|misfit\| (nT) | Final grid vs USGS (std) |
  |---|---|---|---|
  | `ties_fixed_constant` | 112.29 | 10.45, with a warning | — |
  | `ties_fixed_linear` | 85.71 | 76.18, with a warning | — |
  | `network_least_squares` | 8.16 | 3.77 | 4.49 nT |
  | `network_robust` | 8.71 | 3.00 | 3.29 nT |

  Tie 2712's level error changes along the tie, and the robust weights limit its
  pull on the northern lines (`docs/theory/02_corrections.md`, section 2.5).
- **Tie lines in the grid:** the USGS grid leaves them out. Gridding them as well
  raised the final std from 3.29 to 4.13 nT, with a streak along tie 2712.
- **Microlevelling** on the same input as the USGS (`resmag_int`) correlates 0.55
  with what the USGS removed; across-line high-pass only gives 0.46. The USGS
  procedure is not described fully enough to reproduce.

![Santa Fe East: the toolkit's final grid, the USGS grid and their difference](images/sfe_validation.png)

## Real data: ASEG-GDF2 example file sets

Source: the ASEG's example files,
<https://www.aseg.org.au/public/200/files/Example_Files_ASEG_GDF2.zip>, published
with the ASEG-GDF2 standard (Pratt, 2003). They are not redistributed.

| File set | Records read as | Records | Notes |
|---|---|---|---|
| AeroMag MuppetTown 2009 | fixed width | 1 050 | 1 malformed: line 1051 is a 4-character fragment, excluded and reported. `ST=RECORD`. x/y agree with lon/lat in EPSG:28355 (0.48 m) |
| Gravity LooneyTunesValley 1930 | space-delimited (the `.dfn` widths misread 3 814 values) | 50 | NULLs in 5 columns; x/y agree with lon/lat in EPSG:32754 (< 0.01 m) |
| Gravity NeverNeverLand 1904 | space-delimited | 265 | PROJ names "GDA94 / UTM zone 54S", which is not an EPSG name: no CRS suggested |
| Gravity Springfield 1989 | tab-delimited | 56 | — |
| GroundMag Bedrock 6000BC | tab-delimited | 304 | fields under `RT=DATA` and `RT=`; NULLs counted |
| GroundMag HillValley 1985 | tab-delimited | 2 055 | as above |
| Mag Gondwana 200Ma | fixed width | 254 | records longer than the `.dfn` width. **PROJ names the wrong CRS:** 579 km off. AGD66 / AMG zone 54, which the description file gives, agrees to 0.42 m (so does AGD84, on the same ellipsoid) |
| Mag HillValley 1985 | fixed width | 1 047 | DEFN numbers repeated |
| Rad256 SeasameSt 2008 | fixed width | 84 | 256-channel spectrum array skipped, width kept |
| Rad BowsersCastle 2012 | fixed width | 94 | **PROJ names the wrong zone:** 583 km off; GDA94 / MGA zone 56 agrees to 0.05 m, as the column names say |

### The chunked reader against the text reader

Large files are read in chunks, with numbers converted as they are read
(`read_dat_file`, see [theory note 1](theory/01_import_and_qc.md)). It was compared
with the text reader followed by the importer's numeric conversion on every real
file set available: the ten ASEG examples above and Geoscience Australia's AWAGS
2010 line sets P431 and P432. The comparison covered every value (NaN for NaN), the
`.dat` line number of every record, the missing, NULL and non-numeric counts, the
malformed records and the notes.

| File sets | Chunk sizes | Result |
|---|---|---|
| 10 ASEG examples (fixed width, space- and tab-delimited, `DATA` prefixes, text fields) | 50 KB and 32 MB | identical |
| AWAGS P431 (531 702 records) and P432 (820 097 records) | 1.37 MB and 32 MB | identical; 1.3 s and 2.1 s against 8.0 s and 11.9 s for the text reader alone |

The tests repeat this on synthetic files with what the real ones lack: CR LF line
ends, a byte-order mark, no final newline, old Macintosh line ends, `*`, blanks,
`NaN` and text in numeric fields, Latin-1 text, and chunks of 1, 7 and 64 bytes,
which cut records across chunk boundaries.

## Real data: Geoscience Australia Yathong survey (24 million records)

Source: Geoscience Australia (2023), *Yathong Magnetic Gradient and Radiometric
Survey, NSW, 2023, (P5023), Magnetic Line Data - Reduced*, eCat 149221,
<http://pid.geoscience.gov.au/dataset/ga/149221>. The survey was flown by MAGSPEC
Airborne Surveys for the Geological Survey of New South Wales, from 22 May to 14
September 2023:

- 753 east–west traverse lines 200 m apart and 49 north–south tie lines 2 km apart;
- 80 m terrain clearance, sampled at 20 Hz (2.7 m);
- one ASEG-GDF2 file of 24 029 501 records (7.7 GB).

The data are not redistributed. The scripts are in
[examples/ga_yathong](../examples/ga_yathong); every number below is in their
`results.json`.

The file has no raw total field. Its channels are the anomaly after the
contractor's diurnal and main-field corrections, the same after tie-line levelling,
and after microlevelling. The toolkit levels and microlevels the first, and each
result is compared with the contractor's.

| Check | Result |
|---|---|
| Import | 24 029 501 records, as the `.des` states; 0 malformed; no value missing in the 12 columns imported; 1 duplicated position |
| CRS from the file | No PROJ record. The field attributes give EPSG:7855 (GDA2020 / MGA zone 55) for the x/y; suggested, not applied. The latitude and longitude fields are each described two ways, `epsgcode=4283` (GDA94) and `IntrepidDatumString=GDA2020`, and the import reports this |
| x/y against longitude/latitude | In EPSG:7855 they are 1.58 m apart on every record (0.58 m west, 1.47 m south). Taken as GDA94 and transformed to GDA2020, they match to 0.005 m: the longitude/latitude are GDA94 |
| Line types | `line_type` 4 marks the 49 north–south lines and 2 the 753 east–west ones; the code and the line directions agree on all 802 lines |
| QC | 19 859 records flagged as possible spikes (0.08 %). The values are rounded to 0.001 nT, and the noise estimate (median 0.0007 nT) is no more than that rounding: these are processed channels |

**The main field.** The `igrf` channel against IGRF-14 and IGRF-13 (the IAGA table,
<https://www.ngdc.noaa.gov/IAGA/vmod/coeffs/igrf13coeffs.txt>), evaluated with the
toolkit's synthesis code at every 200th record (120 148 points) with the GNSS
heights:

| Model | Evaluated at | Model − contractor | Left after a plane |
|---|---|---|---|
| IGRF-14 | each record's date | −43.06 nT (std 0.80) | 0.68 nT |
| IGRF-14 | 2023.0 | −39.29 nT (std 0.44) | 0.009 nT |
| IGRF-14 | 2023.5 | −42.73 nT (std 0.38) | 0.008 nT |
| IGRF-13 | each record's date | −3.65 nT (std 0.45) | 0.44 nT |
| IGRF-13 | 2023.0 | −6.03 nT (std 0.21) | 0.005 nT |
| IGRF-13 | 2023.5 | −3.86 nT (std 0.10) | 0.005 nT |

The contractor's channel is a main-field model evaluated at **one date** for the
whole survey, and its level is that of **IGRF-13**. IGRF-13 and IGRF-14 agree to
0.4 nT in 2020 at the survey centre. But IGRF-13 forecast the field there to rise
by 4.35 nT a year, while IGRF-14, fitted to the field later observed, has it falling
by 6.87 nT a year. The remaining 3.9 nT depends on the date and height reference,
which the file does not state.

**Levelling** (`network_robust`, tie lines from `line_type` = 4), against the
contractor's tie-levelled channel:

| | Crossover misfit, RMS | Median absolute |
|---|---|---|
| Before levelling (29 957 crossovers) | 3.41 nT | 2.68 nT |
| The toolkit, `network_robust` | 0.56 nT | 0.32 nT |
| The toolkit, `ties_fixed_constant` | 1.09 nT | 0.73 nT |
| The contractor's tie-levelled channel | 0.48 nT | 0.22 nT |
| The contractor's microlevelled channel | 0.23 nT | 0.07 nT |

- **Line by line** (median of toolkit − contractor per line, after removing the
  survey-wide median), the std is 0.03 nT. No traverse line differs by more than
  0.09 nT, and no tie by more than 0.20 nT. The per-line corrections correlate at
  0.9999.
- **The ties.** The contractor adjusted the tie lines as well (relative tie
  corrections from −2.1 to +2.4 nT, std 1.01 nT). The toolkit's network adjustment
  gives nearly the same ties (std 1.00 nT, correlation 0.997). This is why holding
  the ties fixed does worse here.
- **What a constant per line misses.** 94 % of the contractor's line corrections
  are a single constant (they vary by under 0.01 nT along the line). The other 6 %
  vary along the line by up to 5 nT. The toolkit's methods do not model that, which
  is why the contractor's misfit is a little lower.

**Grids.** The contractor's channels were gridded by the toolkit with the same
settings as its own result: minimum curvature, 100 m cells, blanking 400 m, traverse
lines only, 1 381 500 nodes. The grid difference therefore shows the processing,
not the gridding.

| Comparison (1 203 946 common nodes) | Mean | Std about it | Correlation |
|---|---|---|---|
| Toolkit levelled − contractor tie-levelled | −1.21 nT | 0.026 nT | 0.9999995 |
| Toolkit final − contractor microlevelled | −1.21 nT | 0.43 nT | 0.99988 |
| Contractor microlevelled − contractor tie-levelled | 0.005 nT | 0.44 nT | 0.99987 |

The levelled grids agree to 0.026 nT. The final grids differ by about as much as
the contractor's microlevelling changed its own grid: the difference between them is
the difference between the two microlevellings.

**Microlevelling** (azimuth 90°, line spacing 200 m, factor 4, amplitude limit
2 nT) cannot be checked exactly: the file does not say how the contractor's was
done. At the 21.8 million traverse-line records the toolkit removed 0.32 nT RMS,
the contractor 0.43 nT, and the two correlate at 0.43; 0.4 % of the nodes were
clipped at 2 nT. Other settings, compared at every 20th traverse-line record
(1 092 031 records; the contractor removed 0.43 nT RMS there):

| Across-line cut-off | Amplitude limit | Correlation | RMS removed | Largest removed | RMS of the difference |
|---|---|---|---|---|---|
| 2 × line spacing | none | 0.35 | 0.13 nT | 3.5 nT | 0.40 nT |
| 2 × line spacing | 2 nT | 0.35 | 0.13 nT | 2.0 nT | 0.40 nT |
| 3 × line spacing | none | 0.38 | 0.27 nT | 7.9 nT | 0.41 nT |
| 3 × line spacing | 2 nT | 0.40 | 0.25 nT | 2.0 nT | 0.40 nT |
| 4 × line spacing | none | 0.39 | 0.36 nT | 11.5 nT | 0.44 nT |
| **4 × line spacing** | **2 nT** | **0.43** | **0.32 nT** | **2.0 nT** | **0.41 nT** |
| 6 × line spacing | none | 0.37 | 0.48 nT | 19.6 nT | 0.51 nT |
| 6 × line spacing | 2 nT | 0.44 | 0.39 nT | 2.0 nT | 0.44 nT |

No setting reproduces the contractor's values: the difference is as large as what
was removed. As at Santa Fe East (correlations 0.46–0.55), a microlevelling cannot
be reproduced without its exact description. Without an amplitude limit the filter
removes up to 8–20 nT at a few points on the strongest anomalies; the limit is
needed.

![Yathong: the toolkit's final grid, the contractor's final channel gridded the same way, and their difference](images/yathong_validation.png)

**Time and memory** (AMD Ryzen 5 PRO 4650U, 6 cores, 23 GB; Windows 11). Reading all
21 columns of the file takes 53 s and at most 4.8 GB, for a 4.2 GB table; the whole
import with its checks takes 77 s and 5.6 GB. The text reader it replaced needed about
15 times the file's size in memory and could not read the file. The pipeline (12
columns) takes 16 minutes, with the most memory in use during each step sampled every
0.2 s:

| Step | Time | Memory in use, at most |
|---|---|---|
| Import (copying and hashing the 7.7 GB raw file, reading, checks, storing) | 163 s | 3.6 GB |
| QC | 55 s | 4.6 GB |
| Levelling (`network_robust`) | 119 s | 8.0 GB |
| Gridding, 21.8 million points to 1.38 million nodes | 117 s | 9.6 GB |
| Microlevelling | 3 s | 2.8 GB |
| Sampling a grid at 24 million points | 43 s | 9.2 GB |

Before two fixes found on this run (grid sampling in blocks; reading a dataset back
from the project without a second copy in memory), the sampling step needed 13.5 GB.
Each operation still copies the whole table to add its columns, so a step on 24
million records needs two to three times the table's size.

## Real data: Geosoft files of the USGS GeoDAWN survey

The USGS publishes the airborne magnetic and radiometric data of its GeoDAWN survey (northwestern
Great Basin, Nevada and California) as Geosoft files *and* in open formats, so the readers can be
checked value by value.

| Check | Result |
|---|---|
| Database of block A1: 2 914 257 records, 280 lines, 27 channels, against the published CSV | every numeric value equal (largest relative difference 5.2e-15), the same blanks |
| Time channel (decimal hours) | within ±0.5 s of the CSV, which rounds to 1 s (400 000 records) |
| 13 binary grids against the published GeoTIFFs and against Harmonica's reader | identical values, blanks, extent and CRS |
| Import into a project | 20 s including the copy of the file; the first look takes 0.4 s |

The test suite contains a small writer for both formats, which covers what these files do not:
the other data types, both compressions, superseded blocks and damaged files. A test file written
from the same description as the reader cannot prove that the description is right; the real files
do, for what they contain.

## Real data: USGS Boulder observatory (IAGA-2002)

Source: the USGS geomagnetism web service, one-minute data for BOU,
2024-03-01 00:00–05:59 UTC:
`https://geomag.usgs.gov/ws/data/?id=BOU&starttime=2024-03-01T00:00:00Z&endtime=2024-03-01T05:59:00Z&elements=X,Y,Z,F&type=<type>&sampling_period=60&format=iaga2002`.

| Data type | Result |
|---|---|
| variation | 360 records; scalar F, median 51 350.01 nT |
| adjusted | 360 records; scalar F, median 51 328.01 nT, range 10.87 nT. Variation F − adjusted F = 22.000 nT at every minute (std 0.0000) |
| quasi-definitive | the F column is all 99999, so F is computed from the vector: median 51 327.72 nT; vector F − adjusted F = −0.27 nT (std 0.08) |
| definitive (2022-03-01, 2024-03-01) | every value 99999: refused, with the reason given |
| variation with F from the vector | accepted with a warning; the field kind is left unknown, because variation vectors have no baselines |

## Real data: sheets 266–267 residual magnetic intensity (Nigeria)

Source: Oni & Aizebeokhai (2021), Mendeley Data, doi:10.17632/g7g6rrjw9j.1 (CC BY 4.0;
not redistributed). The dataset provides `266267DB.csv` (X, Y, Z) and a published
JPEG map in WGS 84 geographic coordinates.

| Check | Result |
|---|---|
| Import | 611 306 records, 0 malformed, 3.8 s; Z suggested as field; flagged as a grid exported as points |
| Lattice | 100 m × 100 m, 1108 × 559 nodes, 99 % filled; exact gridding reproduces every input value |
| CRS | with EPSG:32632 the corners are exactly 6.0000–7.0000°E, 7.0000–7.5000°N (the published frame); EPSG:32631 gives 0–1°E (rejected) |
| Value range | −428.1 to +400.8 nT vs the published colour bar −431.4 to +399.8 nT (that map was probably drawn from the companion GRD file) |
| Pattern | visual comparison: NE-trending linear feature, eastern high, south-eastern low, central low and high-frequency northern zone all match |
| Declaration check | declaring the values as an absolute total field is now flagged (median 4.1 nT) |

This is a *visual and range* comparison with a published map, not a numerical
comparison with the original grid.

## Real data: EMAG2v3 extract over Nigeria

Source: Osagie (2020), "Aeromagnetic data over Nigeria", Mendeley Data V2,
doi:10.17632/vyjc972kzb.2 (CC BY 4.0; not redistributed): an extract of EMAG2v3, WGS 84.

| Check | Result |
|---|---|
| Roles suggested automatically | lat = LAT(DEG), lon = LON(DEG), field = MAG4(nT) (by name + unit); MAG_SEA listed as alternative; LON-I/LAT-I rejected |
| No-data detection | MAG4 = 500 in 6 433 records (all CODE 999) and MAG_SEA = 500 in 89 710 records (86.5 %) detected; after declaring 500 as no-data the MAG4 maximum is 208.2 nT |
| Lattice | 289 × 359 nodes at exactly 1/30° (2 arc-minutes), 100 % filled, despite 5-decimal coordinates |
| Processing | projected to UTM 32N (auto), minimum curvature at 3.7 km: 360 × 291 nodes in 4.6 s; no-data regions blanked |

## Real data: 3-D inversion over a mined orebody (USGS Pea Ridge)

Source: McCafferty, A. E. (2016), USGS data release, <https://doi.org/10.5066/F78P5XM4> (public
domain; not included in the repository). 210 688 records, helicopter, lines 400 m apart, flown in
March 2014. Scripts, sources of the known geology and the full tables:
[`examples/usgs_pea_ridge/`](../examples/usgs_pea_ridge/README.md). The criteria were written down
before the first inversion.

![The anomaly, a layer of the model and two sections, with the mapped ore](images/pea_ridge_inversion.png)

*Black: the ore mapped in the mine (maps) and drilled (solid line in the sections; dashed: a published
model). It was not used by the inversion.*

| Check | Result | |
|---|---|---|
| Anomaly (IGRF-14) against the contractor's (IGRF-2010) | constant 36.5 nT, scatter 1.7 nT | |
| Grid of the traverse lines against the tie lines it has not seen | 21.3 nT RMS, median 3.6 nT | |
| Strongest cell within 400 m of the mapped ore's centre | 155 m, in all 12 runs | pass |
| ... of the nearest public mine record, the first reference chosen | 571 m | **fail** |
| Strike within 25° of N 60° E | 64–66° | pass |
| Strongest cell at 400–1 500 m, data error left empty (87 nT assumed) | 1 684 m | **fail** |
| ... data error measured on the tie lines (21 nT) | 1 442 m | pass |
| Depth above which 10 % of the model lies: not less than 250 m | 1 081 m and 932 m | pass |
| Profile model, top at 320–600 m | 419, 420 and 335 m with a free outline; 550–813 m with parallel sides | pass / mostly **fail** |
| Profile model, 0.2–0.7 SI for a body 50–180 m wide | 1.4–12.7 SI | **fail** |

- **The warning works on real data.** With the assumed error the misfit had a correlation of 0.89, and
  the program advised a smaller error. Following the advice ends at 21.8 nT; the tie lines measure
  21.3 nT. Neither uses the geology.
- **The model is not the orebody.** Where the ore is 50–180 m wide, the model is 0.5–1.2 km wide (at half
  its maximum, data error 21 nT). Below that it widens to 1.3 km, and it reaches 3 km. Vatankhah et al. (2023) inverted the same survey with a method that favours compact bodies;
  their body reaches from 250 m to more than 4 km.
- **The mapped ore at 0.5 SI gives 383 nT of the 3 811 nT observed.** Either the massive ore is much more
  magnetic than the published samples (0.05–0.5 SI), or magnetic rock reaches far beyond the mapped
  ore. The data cannot tell.

## Not yet validated / known gaps

- **Few real files tested.** Real files tested so far:
  - three airborne line-data sets: USGS Santa Fe East (raw, 553 943 records), USGS Pea Ridge
    (210 688 records) and Geoscience Australia's Yathong (reduced channels, 24 million records);
  - the ten ASEG-GDF2 example sets and two Geoscience Australia AWAGS line sets;
  - one observatory's IAGA-2002 files;
  - two grid-as-XYZ files.

  State-survey and marine data have not been tried. Yathong has no raw total
  field, so its diurnal and main-field corrections could be checked only against
  the contractor's channels, not redone. GXF import (via GDAL) stays experimental:
  one real file (`sfemag.gxf`) is read correctly after a fix for its blank nodes.
- **3-D inversion** has been checked on one field survey with known geology (Pea Ridge), and not
  against MAG3D or SimPEG. It assumes flat ground and one sensor height, and neglects
  self-demagnetisation, which matters over an orebody like that one. Its check for reversed
  magnetisation does not work at inclinations near 30°.
- **Profile models** neglect self-demagnetisation and topography. They have not been compared
  with another program on a field profile.
- **Geosoft files** come from one producer (the USGS GeoDAWN survey). Databases written by other
  versions of Oasis montaj may use features not seen there; the reader refuses or reports what it
  does not understand. Writing these formats is not supported.
- **Large delimited text files** (CSV/XYZ) are still read whole into memory; only
  ASEG-GDF2 files are read in chunks.
- **Microlevelling** could not be checked exactly against either contractor. The
  USGS description lacks the details needed to reproduce it, and the Yathong file
  does not describe it at all. The toolkit's filter removes similar amounts, but
  correlates only 0.35–0.55 with what they removed.
- **Levelling** does not model a level error that changes along a tie or a line;
  `network_robust` only limits its effect. 6 % of the Yathong contractor's line
  corrections change along the line (by up to 5 nT).
- **Lag** is not estimated from the data; the tests use synthetic lines only.
- **The x/y–longitude/latitude check** finds a wrong zone only among EPSG systems
  named by zone (UTM, MGA, AMG and similar). It names the datum that explains a
  steady offset only if PROJ has a transformation between the two; datums PROJ
  treats as identical (WGS 84 and the GDA datums, to about 3 m) cannot be told
  apart. The data give only the shift between the two pairs, not which pair is
  right.
- Euler deconvolution has been validated on isolated synthetic sources only, not on
  interfering sources or real data.
- **Kriging** has been checked against PyKrige and on synthetic random fields, not
  yet on a real irregular ground survey. Its standard deviation is calibrated only
  where the field behaves like a stationary random field at the neighbourhood's
  scale; the cross-validation says when it does not.
- **Equivalent sources** use a dense solver, limited to 4 000 sources: large surveys
  get a coarser source spacing, which smooths their shortest wavelengths. They have
  not yet been run on a real drape survey.
- Minimum-curvature gridding has been timed on one large case only: 21.8 million
  points to 1.38 million nodes (Yathong, 100 m) in about 2.5 minutes. A 50 m grid
  of that survey (about 5.5 million nodes) is refused by the 4 million node limit.
- GUI testing is automated and headless: the tests drive the real widgets (import
  dialog checklist, suggestions, operation forms, comparison view, command palette,
  both themes). Layouts were also checked visually on offscreen renders at 1280 × 720
  and 1440 × 860. No usability study with students has been done yet.
- The next-step guidance encodes ordinary processing practice; it was checked on the
  synthetic examples (tests/test_guidance.py), not against expert decisions on real
  surveys.
- The diurnal model used in synthetic tests is not a physical Sq model.
