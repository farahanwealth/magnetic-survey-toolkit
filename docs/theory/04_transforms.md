# 4. Potential-field transforms

Code: `transforms/fft.py`, `derivatives.py`, `continuation.py`, `reduction.py`,
`filters.py`, `enhancement.py`, `regional.py`, `spectrum.py`.

## 4.1 Why the wavenumber domain works

Above its sources, a magnetic anomaly satisfies **Laplace's equation**, ∇²T = 0.
For a Fourier component e^{i(k_x x + k_y y)} this forces the vertical dependence
e^{±|k|z}. So once the field is known on one plane, it is known everywhere above
it. Each transform is just a multiplication of the 2-D Fourier transform by an
operator H(k_x, k_y) (Blakely, 1995, ch. 12):

| Transform | H(k) | Gain behaviour |
|---|---|---|
| ∂/∂x, ∂/∂y | i k_x, i k_y | ∝ k |
| n-th vertical derivative (w.r.t. depth) | \|k\|ⁿ | ∝ kⁿ — amplifies noise |
| upward continuation by h | e^{−\|k\|h} | ≤ 1 — stable |
| downward continuation by h | e^{+\|k\|h} | unbounded — **ill-posed** |
| RTP | 1 / (Θ_m Θ_f) | up to 1/(sin I_f sin I_m) |
| Butterworth low-pass | 1/√(1+(k/k_c)^{2n}) | ≤ 1 |

with k = 2π/λ.

## 4.2 Edge effects and how they are handled

The discrete Fourier transform assumes the grid repeats periodically. Mismatched
edges and holes create artificial steps, which derivative-like operators amplify.
`apply_filter` therefore:

1. **fills gaps**: nearest value, then Laplace smoothing of the filled cells only;
2. removes a least-squares **plane** (`detrend`);
3. **pads** by mirror reflection (`pad_fraction` 0.5 each side) and **tapers** the
   padded zone to zero with a cosine window;
4. applies H, inverts and crops;
5. restores the trend where mathematically meaningful: fully for continuation and
   low-pass, as a constant slope for ∂/∂x, and not at all for vertical derivatives
   and high-pass;
6. **re-masks the gaps** with NaN.

The filled fraction and the maximum filter gain actually used are reported with
every result. Trust results least within a few cells of edges and holes.

## 4.3 Derivatives and enhancements

**Vertical derivative.** The toolkit reports the derivative with respect to *depth*
(|k|ⁿ), the usual industry convention, which is positive over positive anomalies.
(Harmonica's `derivative_upward` uses (−|k|)ⁿ, which is the same magnitude with the
opposite sign for odd n.) The second vertical derivative equals minus the horizontal
Laplacian, by Laplace's equation; a test checks this.

| Enhancement | Formula | Use |
|---|---|---|
| THD | √(T_x²+T_y²) | maxima over steep contacts (exactly for RTP data and vertical contacts) |
| Analytic signal | √(T_x²+T_y²+T_z²) | maxima over sources; nearly independent of magnetisation direction; preferred at low latitude |
| Tilt | atan(T_z/THD), ±90° | equalises weak and strong anomalies; zero contour ≈ contact (RTP data). **Also amplifies noise and gridding texture in quiet areas**: upward continue ~1 line spacing first |
| THD of tilt | \|∇ tilt\| | amplitude-independent edges |
| Theta map | THD/AS ∈ [0, 1] | edges |

## 4.4 Continuation

**Upward continuation** is the field as it would be measured h higher. It is a
physically meaningful, stable smoothing filter and the best regional-field estimator.

**Downward continuation** amplifies wavelength λ by e^{2πh/λ}. It is only offered
with a mandatory low-pass stabiliser, and the gain is reported. Measured on a
sphere anomaly (10.8 nT peak at 100 m) continued down 100 m:

| Noise added | Cut-off 80 m (gain 1.0e6) | 200 m (gain 686) | 400 m (gain 3.8) |
|---|---|---|---|
| none | 0.04 % error | 0.4 % | 13 % |
| 0.05 nT | 56 400 % | 37 % | 13 % |

The lesson: noise-free synthetics make downward continuation look perfect. With
real noise, you trade resolution for stability.

## 4.5 Reduction to the pole and equator

Anomalies of induced bodies are asymmetric dipolar pairs except at the poles. With
Θ_u = sin I_u + i (û_E k_x + û_N k_y)/|k| for a unit vector û:

$$\mathcal{F}[\Delta T_{RTP}] = \frac{\mathcal{F}[\Delta T]}{\Theta_m\,\Theta_f}$$

RTE uses horizontal target directions with the same declinations.

**Assumptions.**

- Magnetisation is induced, or its direction is known (remanence produces spurious
  lobes).
- The field direction is constant over the grid.

**Low latitudes.** For wavenumbers perpendicular to D, |Θ| → |sin I|. The maximum RTP
gain is 1/sin²I: 4 at 30°, 33 at 10°, and infinite at 0°. This is verified exactly
by a test.

Options:

- **pseudo-inclination**: the amplitude part of the operator uses I_a ≥ |I|, which
  caps the gain at ≈ 1/sin²I_a (concept described by MacLeod et al., 1993). North–south
  amplitudes are then only approximate.
- **RTE**, which is stable (gain ≤ 1, tested).
- the **analytic signal**.

**Validation.** RTP of a sphere anomaly at (I, D) = (30°, 10°), (60°, −20°) and
(−45°, 5°) matches the analytically computed pole anomaly within 1.0 % of peak; RTE
is within 0.9 %. The difference from Harmonica is 0.14 %, attributable to k = 0 and
Nyquist handling; against the truth, ours is 0.13 % and Harmonica's 0.27 %.

## 4.6 Filters and regional–residual separation

- **Butterworth** filters are power-complementary: LP² + HP² = 1 (tested). Higher
  order gives a sharper cut-off but more ringing.
- **Gaussian** filters have no ringing but a gradual transition. Gaussian LP + HP
  reconstructs the input exactly (tested).
- The **directional filter** H = 1 − |sin(φ − α)|ⁿ removes features striking along α.
  It removes real geology with that strike too.
- **Polynomial regional**: a robust (bisquare IRLS) fit follows the background
  instead of being pulled up by anomalies. A test shows OLS is biased by a single
  strong anomaly while the robust fit recovers the plane within 0.5 nT.
- **Choose cut-offs from the power spectrum**, not by trial and error.

## 4.7 Radially averaged power spectrum

For an ensemble of sources at depth h, P(k) ∝ e^{−2hk}, so h = −½ d(ln P)/dk
(Spector & Grant, 1970). Breaks in slope separate deep from shallow ensembles and
suggest cut-off wavelengths.

**Validation.** A random field continued by 60 m returns 59.7 m with the default
10 % taper. Without a taper, spectral leakage biases it to 53 m, which is why the
taper is on by default.

## Common mistakes

- RTP of an absolute total field (refused), or of data with unknown remanence.
- RTP near the equator without stabilisation (warned).
- Second vertical derivatives of noisy data (warned): upward continue a little first.
- Reading features at grid edges or next to blanked holes as geology.
