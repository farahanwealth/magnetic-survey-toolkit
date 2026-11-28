# Roadmap

Priorities follow user value and scientific risk. Every item needs a reference and a
validation test before it is marked done.

## 0.2 — field-data readiness

- Test with real public survey deliverables (national survey XYZ/grids) and record
  format quirks; promote GXF from experimental once validated.
- Base-station **loop/re-occupation drift correction** for single-magnetometer ground surveys.
- **IAGA-2002** observatory data import (INTERMAGNET) for diurnal correction without a local base.
- Lag (parallax) correction for airborne and marine data.
- Grid colour/stretch presets per field kind; contour labels; profile export.
- A user-testing session with geophysics students on the redesigned interface
  (workflow rail, next-step guidance, Learn notes), and usability fixes.
- Interface: keyboard navigation and screen-reader review (WCAG-style), a guided
  first-run tour, and a log of declined suggestions in the report.

## 0.3 — interpretation

- Tilt-depth (Salem et al., 2007) and analytic-signal depth estimates.
- Euler solution clustering and filtering; extended Euler for SI = 0.
- 2.5-D polygon forward modelling along profiles (Talwani-type), with an interactive editor.
- Structural-trend summaries (rose diagrams of edge orientations).

## 0.4 — advanced processing

- Equivalent-source gridding and processing (optional Harmonica back-end) for
  irregular data and variable observation heights.
- Bi-directional gridding for very anisotropic line data; trend enforcement.
- Optional kriging (PyKrige) with variogram tools.
- Grid merging/suturing.
- Magnetic gradiometer data (vertical/horizontal gradients).

## 1.0 — distribution

- Windows installer (PyInstaller/Briefcase), with Qt shipped as separate shared
  libraries for LGPL compliance.
- Documentation website; tutorials as notebooks.
- Performance: chunked import for > 10⁷ records; multigrid minimum curvature.

## Explicitly postponed (with reasons)

- **AI-assisted interpretation**: only if optional, transparent and labelled as a
  hypothesis generator; never presented as conclusions.
- **Heading correction / aircraft compensation**: requires cloverleaf/calibration
  data that the software cannot infer.
- **Inversion**: use SimPEG; a future bridge may export models.
