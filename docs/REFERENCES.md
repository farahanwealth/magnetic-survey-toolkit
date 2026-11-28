# Reference register

Generated from `src/magsurvey/references.py`. Verification: **web** = confirmed against a publisher or catalogue record during development; **oracle** = software used as an independent test oracle; **standard** = standard reference whose bibliographic details should be checked against the publisher record before formal citation.

| Key | Reference | Used for | Verification |
|---|---|---|---|
| Alken2021 | Alken, P., Thébault, E., Beggan, C. D., et al. (2021). International Geomagnetic Reference Field: the thirteenth generation. Earth, Planets and Space, 73, 49. | IGRF background (previous generation) | standard |
| Baranov1957 | Baranov, V. (1957). A new method for interpretation of aeromagnetic maps: pseudo-gravimetric anomalies. Geophysics, 22(2), 359–383. | Reduction to the pole | standard |
| BaranovNaudy1964 | Baranov, V., & Naudy, H. (1964). Numerical calculation of the formula of reduction to the magnetic pole. Geophysics, 29(1), 67–79. | Reduction to the pole | standard |
| BeatonTukey1974 | Beaton, A. E., & Tukey, J. W. (1974). The fitting of power series, meaning polynomials, illustrated on band-spectroscopic data. Technometrics, 16(2), 147–185. | Bisquare robust regression (polynomial regional) | standard |
| Beggan2026 | Beggan, C. D., et al. (2026). International Geomagnetic Reference Field: the fourteenth generation. Earth, Planets and Space, 78, 127. doi:10.1186/s40623-025-02360-0. Coefficients: IAGA V-MOD, NOAA NCEI igrf14coeffs.txt; Zenodo doi:10.5281/zenodo.14012302. | IGRF-14 main-field model and coefficient file | web |
| Bhattacharyya1964 | Bhattacharyya, B. K. (1964). Magnetic anomalies due to prism-shaped bodies with arbitrary polarization. Geophysics, 29(4), 517–531. | Prism forward model | standard |
| Blakely1995 | Blakely, R. J. (1995). Potential Theory in Gravity and Magnetic Applications. Cambridge University Press. | Dipole field, wavenumber-domain filters, continuation, RTP, FFT practice | standard |
| BlakelySimpson1986 | Blakely, R. J., & Simpson, R. W. (1986). Approximating edges of source bodies from magnetic or gravity anomalies. Geophysics, 51(7), 1494–1498. | Horizontal-gradient maxima | standard |
| Briggs1974 | Briggs, I. C. (1974). Machine contouring using minimum curvature. Geophysics, 39(1), 39–48. | Minimum-curvature gridding | standard |
| CordellGrauch1985 | Cordell, L., & Grauch, V. J. S. (1985). Mapping basement magnetization zones from aeromagnetic data in the San Juan Basin, New Mexico. In W. J. Hinze (Ed.), The Utility of Regional Gravity and Magnetic Anomaly Maps (pp. 181–197). SEG. | Horizontal gradient over contacts | standard |
| Hampel1974 | Hampel, F. R. (1974). The influence curve and its role in robust estimation. Journal of the American Statistical Association, 69(346), 383–393. | Hampel spike test | standard |
| Harmonica | Fatiando a Terra Project et al. Harmonica: forward modelling, inversion and processing of gravity and magnetic data (v0.7). https://www.fatiando.org/harmonica | Independent test oracle (prism, dipole, FFT filters) | oracle |
| IglewiczHoaglin1993 | Iglewicz, B., & Hoaglin, D. C. (1993). How to Detect and Handle Outliers. ASQC Quality Press. | Modified z-score | standard |
| Leys2013 | Leys, C., Ley, C., Klein, O., Bernard, P., & Licata, L. (2013). Detecting outliers: Do not use standard deviation around the mean, use absolute deviation around the median. Journal of Experimental Social Psychology, 49(4), 764–766. | MAD-based scale | standard |
| Li2008 | Li, X. (2008). Magnetic reduction-to-the-pole at low latitudes: Observations and considerations. The Leading Edge, 27(8), 990–1002. | Low-latitude RTP discussion | standard |
| Luyendyk1997 | Luyendyk, A. P. J. (1997). Processing of airborne magnetic data. AGSO Journal of Australian Geology & Geophysics, 17(2), 31–38. | Processing sequence, diurnal correction, tie-line levelling | web |
| MacLeod1993 | MacLeod, I. N., Jones, K., & Dai, T. F. (1993). 3-D analytic signal in the interpretation of total magnetic field data at low magnetic latitudes. Exploration Geophysics, 24(4), 679–688. doi:10.1071/EG993679. | Analytic signal at low latitude; pseudo-inclination concept | web |
| MillerSingh1994 | Miller, H. G., & Singh, V. (1994). Potential field tilt — a new concept for location of potential field sources. Journal of Applied Geophysics, 32(2–3), 213–217. | Tilt derivative | standard |
| Minty1991 | Minty, B. R. S. (1991). Simple micro-levelling for aeromagnetic data. Exploration Geophysics, 22(4), 591–592. doi:10.1071/EG991591. | Microlevelling | web |
| Nabighian1972 | Nabighian, M. N. (1972). The analytic signal of two-dimensional magnetic bodies with polygonal cross-section: its properties and use for automated anomaly interpretation. Geophysics, 37(3), 507–517. | Analytic signal | standard |
| Nagy2000 | Nagy, D., Papp, G., & Benedek, J. (2000). The gravitational potential and its derivatives for the prism. Journal of Geodesy, 74, 552–560. | Closed-form prism kernels | standard |
| Oni2021 | Oni, O. A., & Aizebeokhai, A. P. (2021). Aeromagnetic data for investigating mineral and groundwater resource potential in the Benin-arm, Anambra basin Nigeria. Mendeley Data, V1. doi:10.17632/g7g6rrjw9j.1 (CC BY 4.0). | Real-data check: sheets 266-267 residual magnetic intensity (not redistributed) | web |
| Osagie2020 | Osagie, A. (2020). Aeromagnetic data over Nigeria (extract of EMAG2v3). Mendeley Data, V2. doi:10.17632/vyjc972kzb.2 (CC BY 4.0). | Real-data check: role suggestion, no-data detection, geographic lattice | web |
| Reeves2005 | Reeves, C. (2005). Aeromagnetic Surveys: Principles, Practice and Interpretation. Geosoft (e-book). | Survey practice, cell-size rule of thumb | standard |
| Reid1990 | Reid, A. B., Allsop, J. M., Granser, H., Millett, A. J., & Somerton, I. W. (1990). Magnetic interpretation in three dimensions using Euler deconvolution. Geophysics, 55(1), 80–91. | Euler deconvolution | standard |
| Roest1992 | Roest, W. R., Verhoef, J., & Pilkington, M. (1992). Magnetic interpretation using the 3-D analytic signal. Geophysics, 57(1), 116–125. | 3-D analytic signal | standard |
| Salem2007 | Salem, A., Williams, S., Fairhead, J. D., Ravat, D., & Smith, R. (2007). Tilt-depth method: A simple depth estimation method using first-order magnetic derivatives. The Leading Edge, 26(12), 1502–1505. | Tilt zero contour over contacts | standard |
| SmithWessel1990 | Smith, W. H. F., & Wessel, P. (1990). Gridding with continuous curvature splines in tension. Geophysics, 55(3), 293–305. | Tension in gridding | standard |
| SpectorGrant1970 | Spector, A., & Grant, F. S. (1970). Statistical models for interpreting aeromagnetic data. Geophysics, 35(2), 293–302. | Radially averaged power spectrum and spectral depth | standard |
| Thompson1982 | Thompson, D. T. (1982). EULDPH: A new technique for making computer-assisted depth estimates from magnetic data. Geophysics, 47(1), 31–37. | Euler deconvolution (profiles) | standard |
| Tukey1977 | Tukey, J. W. (1977). Exploratory Data Analysis. Addison-Wesley. | Running medians (median-of-3 spike test) | standard |
| Verduzco2004 | Verduzco, B., Fairhead, J. D., Green, C. M., & MacKenzie, C. (2004). New insights into magnetic derivatives for structural mapping. The Leading Edge, 23(2), 116–119. | Horizontal derivative of tilt | standard |
| Wijns2005 | Wijns, C., Perez, C., & Kowalczyk, P. (2005). Theta map: Edge detection in magnetic data. Geophysics, 70(4), L39–L43. | Theta map | standard |
| Yarger1978 | Yarger, H. L., Robertson, R. R., & Wentland, R. L. (1978). Diurnal drift removal from aeromagnetic data using least squares. Geophysics, 43(6), 1148–1156. | Least-squares network adjustment of line levels | standard |
| ppigrf | Laundal, K. M. ppigrf: Pure Python IGRF (v2.1). https://github.com/IAGA-VMOD/ppigrf | Independent test oracle (IGRF-14) | oracle |
