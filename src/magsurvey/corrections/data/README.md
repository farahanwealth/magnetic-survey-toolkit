# IGRF-14 coefficient file

`igrf14coeffs.txt` — Schmidt semi-normalised Gauss coefficients of the 14th
generation International Geomagnetic Reference Field (degree/order 13; DGRF to
2020, IGRF 2025, predictive secular variation 2025–2030).

* Source: IAGA Division V, Working Group V-MOD; downloaded from NOAA NCEI,
  <https://www.ngdc.noaa.gov/IAGA/vmod/coeffs/igrf14coeffs.txt>, on 2026-11-27.
* Unmodified. SHA-256: `8f8d88403028fc4ee92c4f38d97b46e0a87e2cfc496045b43c9e26c1d6b0903c`.
* Reference: Beggan, C. D., et al. (2026). International Geomagnetic Reference
  Field: the fourteenth generation. *Earth, Planets and Space*, 78, 127.
  doi:10.1186/s40623-025-02360-0. Coefficients also on Zenodo,
  doi:10.5281/zenodo.14012302.

When IGRF-15 is released (expected around 2030), add its file, update
`COEFFICIENT_FILE`, `VALID_RANGE` and the epoch constants in `igrf.py`, and
bump the operation version of `corrections.igrf_removal`.
