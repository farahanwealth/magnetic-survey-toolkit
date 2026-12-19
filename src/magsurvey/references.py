"""Reference register: the scientific basis of every implemented method.

Keys are cited by operations (``OperationSpec.references``) and in docstrings.
``verified`` records how the bibliographic details were checked:

* ``"web"``     – confirmed against a publisher/catalogue record during development;
* ``"oracle"``  – a software reference whose implementation was used as a test oracle;
* ``"standard"`` – a standard textbook/paper whose details are from the developers'
  knowledge and should be checked against the publisher record before formal
  citation.

``docs/REFERENCES.md`` is generated from this module.
"""

from __future__ import annotations

REFERENCES: dict[str, dict[str, str]] = {
    "Alken2021": {"citation": "Alken, P., Thébault, E., Beggan, C. D., et al. (2021). International Geomagnetic "
                  "Reference Field: the thirteenth generation. Earth, Planets and Space, 73, 49.",
                  "used_for": "IGRF background (previous generation)", "verified": "standard"},
    "Beggan2026": {"citation": "Beggan, C. D., et al. (2026). International Geomagnetic Reference Field: the "
                   "fourteenth generation. Earth, Planets and Space, 78, 127. doi:10.1186/s40623-025-02360-0. "
                   "Coefficients: IAGA V-MOD, NOAA NCEI igrf14coeffs.txt; Zenodo doi:10.5281/zenodo.14012302.",
                   "used_for": "IGRF-14 main-field model and coefficient file", "verified": "web"},
    "Baranov1957": {"citation": "Baranov, V. (1957). A new method for interpretation of aeromagnetic maps: "
                    "pseudo-gravimetric anomalies. Geophysics, 22(2), 359–383.",
                    "used_for": "Reduction to the pole", "verified": "standard"},
    "BaranovNaudy1964": {"citation": "Baranov, V., & Naudy, H. (1964). Numerical calculation of the formula of "
                         "reduction to the magnetic pole. Geophysics, 29(1), 67–79.",
                         "used_for": "Reduction to the pole", "verified": "standard"},
    "BeatonTukey1974": {"citation": "Beaton, A. E., & Tukey, J. W. (1974). The fitting of power series, meaning "
                        "polynomials, illustrated on band-spectroscopic data. Technometrics, 16(2), 147–185.",
                        "used_for": "Bisquare robust regression (polynomial regional)", "verified": "standard"},
    "Bhattacharyya1964": {"citation": "Bhattacharyya, B. K. (1964). Magnetic anomalies due to prism-shaped bodies "
                          "with arbitrary polarization. Geophysics, 29(4), 517–531.",
                          "used_for": "Prism forward model", "verified": "standard"},
    "Blakely1995": {"citation": "Blakely, R. J. (1995). Potential Theory in Gravity and Magnetic Applications. "
                    "Cambridge University Press.",
                    "used_for": "Dipole field, wavenumber-domain filters, continuation, RTP, FFT practice",
                    "verified": "standard"},
    "BlakelySimpson1986": {"citation": "Blakely, R. J., & Simpson, R. W. (1986). Approximating edges of source "
                           "bodies from magnetic or gravity anomalies. Geophysics, 51(7), 1494–1498.",
                           "used_for": "Horizontal-gradient maxima", "verified": "standard"},
    "Briggs1974": {"citation": "Briggs, I. C. (1974). Machine contouring using minimum curvature. Geophysics, "
                   "39(1), 39–48.", "used_for": "Minimum-curvature gridding", "verified": "standard"},
    "CordellGrauch1985": {"citation": "Cordell, L., & Grauch, V. J. S. (1985). Mapping basement magnetization zones "
                          "from aeromagnetic data in the San Juan Basin, New Mexico. In W. J. Hinze (Ed.), The "
                          "Utility of Regional Gravity and Magnetic Anomaly Maps (pp. 181–197). SEG.",
                          "used_for": "Horizontal gradient over contacts", "verified": "standard"},
    "Hampel1974": {"citation": "Hampel, F. R. (1974). The influence curve and its role in robust estimation. "
                   "Journal of the American Statistical Association, 69(346), 383–393.",
                   "used_for": "Hampel spike test", "verified": "standard"},
    "IglewiczHoaglin1993": {"citation": "Iglewicz, B., & Hoaglin, D. C. (1993). How to Detect and Handle Outliers. "
                            "ASQC Quality Press.", "used_for": "Modified z-score", "verified": "standard"},
    "Leys2013": {"citation": "Leys, C., Ley, C., Klein, O., Bernard, P., & Licata, L. (2013). Detecting outliers: "
                 "Do not use standard deviation around the mean, use absolute deviation around the median. Journal "
                 "of Experimental Social Psychology, 49(4), 764–766.", "used_for": "MAD-based scale",
                 "verified": "standard"},
    "Li2008": {"citation": "Li, X. (2008). Magnetic reduction-to-the-pole at low latitudes: Observations and "
               "considerations. The Leading Edge, 27(8), 990–1002.", "used_for": "Low-latitude RTP discussion",
               "verified": "standard"},
    "Luyendyk1997": {"citation": "Luyendyk, A. P. J. (1997). Processing of airborne magnetic data. AGSO Journal of "
                     "Australian Geology & Geophysics, 17(2), 31–38.",
                     "used_for": "Processing sequence, diurnal correction, tie-line levelling", "verified": "web"},
    "MacLeod1993": {"citation": "MacLeod, I. N., Jones, K., & Dai, T. F. (1993). 3-D analytic signal in the "
                    "interpretation of total magnetic field data at low magnetic latitudes. Exploration Geophysics, "
                    "24(4), 679–688. doi:10.1071/EG993679.",
                    "used_for": "Analytic signal at low latitude; pseudo-inclination concept", "verified": "web"},
    "MillerSingh1994": {"citation": "Miller, H. G., & Singh, V. (1994). Potential field tilt — a new concept for "
                        "location of potential field sources. Journal of Applied Geophysics, 32(2–3), 213–217.",
                        "used_for": "Tilt derivative", "verified": "standard"},
    "Minty1991": {"citation": "Minty, B. R. S. (1991). Simple micro-levelling for aeromagnetic data. Exploration "
                  "Geophysics, 22(4), 591–592. doi:10.1071/EG991591.", "used_for": "Microlevelling",
                  "verified": "web"},
    "Nabighian1972": {"citation": "Nabighian, M. N. (1972). The analytic signal of two-dimensional magnetic bodies "
                      "with polygonal cross-section: its properties and use for automated anomaly interpretation. "
                      "Geophysics, 37(3), 507–517.", "used_for": "Analytic signal", "verified": "standard"},
    "Nagy2000": {"citation": "Nagy, D., Papp, G., & Benedek, J. (2000). The gravitational potential and its "
                 "derivatives for the prism. Journal of Geodesy, 74, 552–560.",
                 "used_for": "Closed-form prism kernels", "verified": "standard"},
    "Oni2021": {"citation": "Oni, O. A., & Aizebeokhai, A. P. (2021). Aeromagnetic data for investigating mineral "
                "and groundwater resource potential in the Benin-arm, Anambra basin Nigeria. Mendeley Data, V1. "
                "doi:10.17632/g7g6rrjw9j.1 (CC BY 4.0).",
                "used_for": "Real-data check: sheets 266-267 residual magnetic intensity (not redistributed)",
                "verified": "web"},
    "Osagie2020": {"citation": "Osagie, A. (2020). Aeromagnetic data over Nigeria (extract of EMAG2v3). Mendeley "
                   "Data, V2. doi:10.17632/vyjc972kzb.2 (CC BY 4.0).",
                   "used_for": "Real-data check: role suggestion, no-data detection, geographic lattice",
                   "verified": "web"},
    "Reeves2005": {"citation": "Reeves, C. (2005). Aeromagnetic Surveys: Principles, Practice and Interpretation. "
                   "Geosoft (e-book).", "used_for": "Survey practice, cell-size rule of thumb",
                   "verified": "standard"},
    "Reid1990": {"citation": "Reid, A. B., Allsop, J. M., Granser, H., Millett, A. J., & Somerton, I. W. (1990). "
                 "Magnetic interpretation in three dimensions using Euler deconvolution. Geophysics, 55(1), 80–91.",
                 "used_for": "Euler deconvolution", "verified": "standard"},
    "Roest1992": {"citation": "Roest, W. R., Verhoef, J., & Pilkington, M. (1992). Magnetic interpretation using "
                  "the 3-D analytic signal. Geophysics, 57(1), 116–125.", "used_for": "3-D analytic signal",
                  "verified": "standard"},
    "Salem2007": {"citation": "Salem, A., Williams, S., Fairhead, J. D., Ravat, D., & Smith, R. (2007). Tilt-depth "
                  "method: A simple depth estimation method using first-order magnetic derivatives. The Leading "
                  "Edge, 26(12), 1502–1505.", "used_for": "Tilt zero contour over contacts",
                  "verified": "standard"},
    "SmithWessel1990": {"citation": "Smith, W. H. F., & Wessel, P. (1990). Gridding with continuous curvature "
                        "splines in tension. Geophysics, 55(3), 293–305.", "used_for": "Tension in gridding",
                        "verified": "standard"},
    "SpectorGrant1970": {"citation": "Spector, A., & Grant, F. S. (1970). Statistical models for interpreting "
                         "aeromagnetic data. Geophysics, 35(2), 293–302.",
                         "used_for": "Radially averaged power spectrum and spectral depth", "verified": "standard"},
    "Thompson1982": {"citation": "Thompson, D. T. (1982). EULDPH: A new technique for making computer-assisted "
                     "depth estimates from magnetic data. Geophysics, 47(1), 31–37.",
                     "used_for": "Euler deconvolution (profiles)", "verified": "standard"},
    "Tukey1977": {"citation": "Tukey, J. W. (1977). Exploratory Data Analysis. Addison-Wesley.",
                  "used_for": "Running medians (median-of-3 spike test)", "verified": "standard"},
    "Verduzco2004": {"citation": "Verduzco, B., Fairhead, J. D., Green, C. M., & MacKenzie, C. (2004). New insights "
                     "into magnetic derivatives for structural mapping. The Leading Edge, 23(2), 116–119.",
                     "used_for": "Horizontal derivative of tilt", "verified": "standard"},
    "Wijns2005": {"citation": "Wijns, C., Perez, C., & Kowalczyk, P. (2005). Theta map: Edge detection in magnetic "
                  "data. Geophysics, 70(4), L39–L43.", "used_for": "Theta map", "verified": "standard"},
    "Yarger1978": {"citation": "Yarger, H. L., Robertson, R. R., & Wentland, R. L. (1978). Diurnal drift removal "
                   "from aeromagnetic data using least squares. Geophysics, 43(6), 1148–1156.",
                   "used_for": "Least-squares network adjustment of line levels", "verified": "standard"},
    "Huber1964": {"citation": "Huber, P. J. (1964). Robust estimation of a location parameter. The Annals of "
                  "Mathematical Statistics, 35(1), 73–101. doi:10.1214/aoms/1177703732",
                  "used_for": "Huber weights in the robust network levelling", "verified": "standard"},
    "Pratt2003": {"citation": "Pratt, D. A. (2003). The ASEG-GDF2 standard for point located data, Draft 4.0 "
                  "(27 January 2003). ASEG Standards Committee, Australian Society of Exploration Geophysicists. "
                  "https://www.aseg.org.au/public/200/files/ASEG-GDF2-REV4.pdf",
                  "used_for": "ASEG-GDF2 import (.dfn definitions, Fortran formats, NULL, PROJ record)",
                  "verified": "web"},
    "IAGA2002": {"citation": "IAGA Division V-DAT Working Group (2001; additions 2003, 2011, 2015). IAGA-2002 Data "
                 "Exchange Format. NOAA National Centers for Environmental Information. "
                 "https://www.ncei.noaa.gov/services/world-data-system/v-dat-working-group/iaga-2002-data-exchange-format",
                 "used_for": "IAGA-2002 observatory-data import (records, 99999/88888 markers, units)",
                 "verified": "web"},
    "INTERMAGNET2026": {"citation": "Bracke, S. (Ed.), INTERMAGNET Operations Committee and Executive Council "
                        "(2026). INTERMAGNET Technical Reference Manual, Version 6.0.0. https://tech-man.intermagnet.org",
                        "used_for": "UTC time stamps of observatory data; WGS-84 station positions; data-type "
                                    "equivalences (reported = variation, adjusted = provisional)",
                        "verified": "web"},
    "Telford1990": {"citation": "Telford, W. M., Geldart, L. P., & Sheriff, R. E. (1990). Applied Geophysics "
                    "(2nd ed.). Cambridge University Press.",
                    "used_for": "Field procedures: base-station re-occupation for drift and diurnal control",
                    "verified": "standard"},
    "MilsomEriksen2011": {"citation": "Milsom, J., & Eriksen, A. (2011). Field Geophysics (4th ed.). "
                          "Wiley-Blackwell.",
                          "used_for": "Field procedures: base stations, loops and drift",
                          "verified": "standard"},
    "Bankey2006": {"citation": "Bankey, V., Grauch, V. J. S., Drenth, B. J., & Geophex, Ltd. (2006). Digital data "
                   "from the Questa-San Luis and Santa Fe East helicopter magnetic surveys in Santa Fe and Taos "
                   "Counties, New Mexico, and Costilla County, Colorado. U.S. Geological Survey Open-File Report "
                   "2006-1170. https://pubs.usgs.gov/of/2006/1170/",
                   "used_for": "Real raw line data processed end to end (validation)", "verified": "web"},
    "McCafferty2016data": {"citation": "McCafferty, A. E. (2016). Helicopter magnetic and gravity gradiometry survey "
                                       "over the Pea Ridge iron mine and surrounding area, southeast Missouri, 2014. U.S. "
                                       "Geological Survey data release. doi:10.5066/F78P5XM4.",
                           "used_for": "Real survey over a known orebody, inverted (validation)", "verified": "web"},
    "Seeger2001": {"citation": "Seeger, C. M., Nuelle, L. M., Day, W. C., Sidder, G. B., Marikos, M. A., & Smith, D. C. "
                               "(2001). Geologic maps and cross sections of mine levels at the Pea Ridge iron mine, "
                               "Washington County, Missouri. U.S. Geological Survey Miscellaneous Field Studies Map "
                               "MF-2353. https://pubs.usgs.gov/publication/mf2353",
                   "used_for": "The mapped ore that the Pea Ridge models are compared with (validation)", "verified": "web"},
    "Vatankhah2023": {"citation": "Vatankhah, S., Huang, X., Renaut, R. A., Mickus, K., & Lin, J. (2023). Joint Gramian "
                                  "inversion of gravity, magnetic and gravity gradient tensor data for the modelling of "
                                  "Mesoproterozoic iron oxide deposits, southeast Missouri, USA. Geophysical Journal "
                                  "International, 235(2), 1064–1085. doi:10.1093/gji/ggad290.",
                      "used_for": "Published inversion of the Pea Ridge survey and susceptibilities of its ore (validation)",
                      "verified": "web"},
    "Crameri2020": {"citation": "Crameri, F., Shephard, G. E., & Heron, P. J. (2020). The misuse of colour in "
                    "science communication. Nature Communications, 11, 5444. doi:10.1038/s41467-020-19160-7",
                    "used_for": "Notes on the default aeromagnetic rainbow (false edges); perceptually uniform maps offered",
                    "verified": "standard"},
    "GA2023Yathong": {"citation": "Geoscience Australia (2023). Yathong Magnetic Gradient and Radiometric Survey, "
                      "NSW, 2023, (P5023), Magnetic Line Data - Reduced. eCat 149221. "
                      "http://pid.geoscience.gov.au/dataset/ga/149221",
                      "used_for": "Real line data of 24 million records: large-file import, levelling compared with "
                                  "the contractor's (validation)", "verified": "web"},
    "Harmonica": {"citation": "Fatiando a Terra Project et al. Harmonica: forward modelling, inversion and "
                  "processing of gravity and magnetic data (v0.7). https://www.fatiando.org/harmonica",
                  "used_for": "Independent test oracle (prism, dipole, FFT filters)", "verified": "oracle"},
    "ppigrf": {"citation": "Laundal, K. M. ppigrf: Pure Python IGRF (v2.1). https://github.com/IAGA-VMOD/ppigrf",
               "used_for": "Independent test oracle (IGRF-14)", "verified": "oracle"},
    "PyKrige": {"citation": "Murphy, B., Yurchak, R., Müller, S., et al. PyKrige: kriging toolkit for Python "
                            "(v1.7). https://github.com/GeoStat-Framework/PyKrige",
                "used_for": "Independent test oracle (ordinary kriging estimates and variances; variogram model "
                            "conventions)", "verified": "oracle"},
    "SullivanKaszynski2019": {"citation": "Sullivan, C. B., & Kaszynski, A. A. (2019). PyVista: 3D plotting and "
                                          "mesh analysis through a streamlined interface for the Visualization "
                                          "Toolkit (VTK). Journal of Open Source Software, 4(37), 1450.",
                              "used_for": "The GPU 3D view (rendering with VTK)", "verified": "standard"},
    "Matheron1963": {"citation": "Matheron, G. (1963). Principles of geostatistics. Economic Geology, 58(8), "
                                 "1246–1266.",
                     "used_for": "Kriging; the semivariogram and its estimator", "verified": "standard"},
    "Cressie1985": {"citation": "Cressie, N. (1985). Fitting variogram models by weighted least squares. "
                                "Mathematical Geology, 17(5), 563–586.",
                    "used_for": "Weighted least-squares variogram fitting", "verified": "standard"},
    "IsaaksSrivastava1989": {"citation": "Isaaks, E. H., & Srivastava, R. M. (1989). An Introduction to Applied "
                                         "Geostatistics. Oxford University Press.",
                             "used_for": "Ordinary kriging equations and variance; search neighbourhoods; "
                                         "cross-validation", "verified": "standard"},
    "Dampney1969": {"citation": "Dampney, C. N. G. (1969). The equivalent source technique. Geophysics, 34(1), "
                                "39–53.",
                    "used_for": "Equivalent-source gridding", "verified": "standard"},
    "Cordell1992": {"citation": "Cordell, L. (1992). A scattered equivalent-source method for interpolation and "
                                "gridding of potential-field data in three dimensions. Geophysics, 57(4), 629–636.",
                    "used_for": "Equivalent sources for scattered data at different heights", "verified": "standard"},
    "SolerUieda2021": {"citation": "Soler, S. R., & Uieda, L. (2021). Gradient-boosted equivalent sources. "
                                   "Geophysical Journal International, 227(3), 1768–1783.",
                       "used_for": "Block-averaged sources; damping by cross-validation; limits of dense solvers",
                       "verified": "standard"},
    "TalwaniHeirtzler1964": {"citation": "Talwani, M., & Heirtzler, J. R. (1964). Computation of magnetic anomalies "
                                         "caused by two-dimensional structures of arbitrary shape. In G. A. Parks (Ed.), "
                                         "Computers in the Mineral Industries, Part 1 (Stanford University Publications, "
                                         "Geological Sciences, 9), 464–480.",
                             "used_for": "Modelling a profile with polygonal bodies (the idea; the formulas used here are "
                                         "derived for bodies of limited strike length)", "verified": "standard"},
    "LiOldenburg1996": {"citation": "Li, Y., & Oldenburg, D. W. (1996). 3-D inversion of magnetic data. Geophysics, "
                                    "61(2), 394–408. doi:10.1190/1.1443968.",
                        "used_for": "3-D susceptibility inversion: depth weighting, smoothness, choice of the trade-off "
                                    "by the misfit", "verified": "web"},
    "MoreToraldo1991": {"citation": "Moré, J. J., & Toraldo, G. (1991). On the solution of large quadratic programming "
                                    "problems with bound constraints. SIAM Journal on Optimization, 1(1), 93–113. "
                                    "doi:10.1137/0801008.",
                        "used_for": "Solver of the 3-D inversion: conjugate gradients with limits on the susceptibility",
                        "verified": "web"},
    "Capriotti2026": {"citation": "Capriotti, J. (2026). python-gdb: the Geosoft .gdb binary format, reference "
                                  "specification (MIT licence). https://pypi.org/project/python-gdb/.",
                      "used_for": "Layout of Geosoft databases. The reader was written from this description; the "
                                  "project's code is not used", "verified": "web"},
    "Williams1991": {"citation": "Williams, R. N. (1991). An extremely fast Ziv-Lempel data compression algorithm. "
                                 "Proceedings of the Data Compression Conference, Snowbird, Utah, 362–371.",
                     "used_for": "LZRW1, the 'speed' compression inside Geosoft files", "verified": "standard"},
    "GlenEarney2024": {"citation": "Glen, J. M., & Earney, T. E. (2024). GeoDAWN: Airborne magnetic and radiometric "
                                   "surveys of the northwestern Great Basin, Nevada and California. U.S. Geological Survey "
                                   "data release. doi:10.5066/P93LGLVQ (CC0 1.0).",
                       "used_for": "Validation of the Geosoft readers: the same survey is published as GDB and CSV, and "
                                   "as GRD and GeoTIFF", "verified": "web"},
}


def cite(key: str) -> str:
    return REFERENCES.get(key, {}).get("citation", key)


def register_markdown() -> str:
    lines = ["# Reference register", "",
             "Generated from `src/magsurvey/references.py`. Verification: **web** = confirmed against a publisher "
             "or catalogue record during development; **oracle** = software used as an independent test oracle; "
             "**standard** = standard reference whose bibliographic details should be checked against the "
             "publisher record before formal citation.", "",
             "| Key | Reference | Used for | Verification |", "|---|---|---|---|"]
    for k in sorted(REFERENCES):
        r = REFERENCES[k]
        lines.append(f"| {k} | {r['citation']} | {r['used_for']} | {r['verified']} |")
    return "\n".join(lines) + "\n"
