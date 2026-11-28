# Validation report

**Scope.** This report covers what has been verified, against what, with which
tolerance, and why that tolerance is appropriate. All numbers below were
*measured* with the test suite and equivalent development scripts
(magsurvey 0.1.0, Python 3.14, NumPy 2.5, SciPy 1.18, Windows 11). Run `pytest`
to reproduce them; any failure is a regression.

**What "verified" means here.** A feature counts as verified only when its output
has been compared quantitatively with something independent: an analytical
solution, an exact identity, an independently written implementation (Harmonica,
ppigrf), or a synthetic dataset whose truth is known. Running without error is
not verification.

**Test suite status:** 171 tests, all passing
(`pytest -q`, ≈ 65 s). Oracle tests run when Harmonica and ppigrf are installed;
they were run.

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
| minimum curvature | 1.25 nT |
| cubic | 1.19 nT |
| linear | 1.66 nT |
| IDW | 2.12 nT |
| nearest | 3.17 nT |

Test thresholds are ≈ 1.5 × these values, to catch regressions without being
fragile. Error is dominated by across-line undersampling.

Exact checks:

- planes reproduced (linear, cubic, minimum curvature with T = 0) to 3e-5;
- IDW and nearest exact at nodes;
- tension flattens slopes away from data;
- coarse-to-fine solver agrees with the direct solver within 1 % of the field's std.

## QC

| Check | Measured |
|---|---|
| Median-of-3 on 6 planted spikes (example ground survey) | 6/6 found, 10 false alarms of 2508 records |
| Hampel (window 11, 4σ) on the same data | 6/6 found, 310 false alarms (flags steep flanks) |
| Steep 400 nT step + 3 spikes | median-of-3 flags exactly the 3 spikes |
| Fourth-difference σ (white noise σ = 0.5 nT, 5000 samples) | within 5 % |
| Malformed records, sentinels, duplicates, time reversals, speed | exact counts |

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

## Interpretation aids

| Check | Measured | Tolerance |
|---|---|---|
| Euler, sphere at 250 m, SI = 3 | median depth 251.6 m (13 solutions) | 10 % |
| Euler depth increases with SI | satisfied | — |
| THD maxima vs true block edges (20 m cells) | median distance 0.12 m (192 maxima) | 40 m (2 cells) |

## Reproducibility

- Recipes replay **bit-identically** (content hashes): 4-step airborne chain,
  11-step ground chain, and the CLI replay.
- Raw files are byte-identical after processing (SHA-256 verified).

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

## Not yet validated / known gaps

- **Few real files tested.** Only one real public grid-as-XYZ file so far (above);
  no raw line data from commercial deliveries yet. GXF import (via GDAL) is marked
  experimental for this reason.
- Euler deconvolution has been validated on isolated synthetic sources only, not on
  interfering sources or real data.
- Minimum-curvature performance on grids above ~1 million nodes has not been
  benchmarked systematically.
- GUI testing is automated and headless: the tests drive the real widgets (import
  dialog checklist, suggestions, operation forms, comparison view, command palette,
  both themes). Layouts were also checked visually on offscreen renders at 1280 × 720
  and 1440 × 860. No usability study with students has been done yet.
- The next-step guidance encodes ordinary processing practice; it was checked on the
  synthetic examples (tests/test_guidance.py), not against expert decisions on real
  surveys.
- The diurnal model used in synthetic tests is not a physical Sq model.
