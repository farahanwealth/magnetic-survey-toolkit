# 2. Magnetic corrections

Code: `corrections/diurnal.py`, `corrections/igrf.py`, `corrections/levelling.py`,
`transforms/microlevel.py`.

A total-field magnetometer measures |**B**|, the magnitude of the sum of:

- the **core (main) field** (~22 000–67 000 nT, varying slowly in space and over years);
- the **crustal field**, which is what we want (typically 1–1000 nT);
- the **external field**: ionospheric and magnetospheric currents, from daily
  variation (tens of nT) to storms (hundreds of nT);
- **platform and system errors**: heading, lag, levelling errors.

The order of corrections matters: **edit spikes → diurnal → main field → levelling
→ microlevelling**. This is the standard sequence (Luyendyk, 1997).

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

- with distance (≳ 100 km);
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

---

## 2.2 Main-field removal (IGRF-14)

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

---

## 2.3 Tie-line levelling

**Principle.** Traverse lines and perpendicular tie lines cross at crossover points.
There the misfit δ = T_tie − T_line measures the relative level error. The crossovers
are found by exact segment intersection, with values interpolated along each line.

| Method | Model | Assumes |
|---|---|---|
| `ties_fixed_constant` | each line shifted by the median of its δ | ties are correct |
| `ties_fixed_linear` | δ = a + b·distance per line; held constant beyond the end crossovers | ties are correct; ≥ 2 crossovers |
| `network_least_squares` | offsets c for all lines **and** ties: c_line − c_tie = δ, with mean tie offset 0 | constant level errors |

**Limitations.**

- Steep gradients at a crossover cause interpolation misfits that are not level
  errors (the median reduces their weight).
- Height differences between line and tie are not modelled.
- The absolute level is unrecoverable.

**Validation.** On a synthetic survey with ±5 nT random line offsets, the RMS
crossover misfit drops by more than 95 %, and the levelled data equal the truth to
within a constant (std < 0.1 nT). On the airborne example, network adjustment
reduced the misfit from 3.69 to 0.20 nT RMS.

---

## 2.4 Microlevelling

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
