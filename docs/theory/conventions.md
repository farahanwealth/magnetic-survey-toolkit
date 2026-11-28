# Conventions

Sign conventions cause more wrong magnetic maps than any other bug. These are
the toolkit's conventions, and the tests that pin them down.

| Quantity | Convention | Pinned by |
|---|---|---|
| Geometry | x = easting, y = northing, **z = up** (heights/elevations) | `test_modelling.py` |
| Depth (user input, Euler output) | positive **down** below the datum z = 0 | `test_interpretation.py` |
| Inclination I | angle below horizontal, **positive down** (northern magnetic hemisphere) | `test_direction_roundtrip` |
| Declination D | degrees **east of grid/true north** | `test_direction_roundtrip` |
| Field direction unit vector | (cos I sin D, cos I cos D, −sin I) in (E, N, Up) | `core/directions.py` |
| Total-field anomaly | ΔT ≈ f̂·ΔB (projection on the main-field direction) | `test_exact_vs_projected_tmi` |
| Field unit | **nT** internally (1 nT = 1 γ); conversions are explicit | `test_units` |
| Vertical derivative | derivative w.r.t. **depth**: operator \|k\|ⁿ; positive over positive anomalies; = −∂T/∂h | `test_vertical_derivative_matches_analytical` |
| Harmonica's `derivative_upward` | (−\|k\|)ⁿ, i.e. **opposite sign for odd n** | `test_fft_operators_match_harmonica` |
| Wavenumber | angular, k = 2π/λ (rad per unit length) | `transforms/fft.py` |
| Fourier sign | NumPy: F(k) = Σ f e^(−ikx), so ∂/∂x ↔ ik | `test_horizontal_derivative_fft_vs_fd` |
| Grids | node registered; `values[i, j]` at (x0 + j·dx, y0 + i·dy); **row 0 = south**; no-data = NaN | `test_raster_roundtrip_preserves_registration` |
| Raster export | pixel-is-area, north-up; pixel centres coincide with nodes | same |
| Time | stored in **UTC** when a time zone is declared; otherwise naive, flagged | `test_time_zone_conversion_and_rollover` |
| Base-station datum | T_corr = T_obs − (B(t) − B₀), B₀ declared (median by default) | `test_diurnal_exact_recovery_and_no_extrapolation` |
| Crossover misfit | δ = T_tie − T_line | `levelling.py` |
