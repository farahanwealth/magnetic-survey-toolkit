# Example data

All example datasets are **synthetic**: they are computed from forward models with
known parameters, so the true answer is known and the files carry no
third-party licensing restrictions. Each file starts with a comment header saying
so. They are released under **CC0 1.0** (public domain dedication).

Regenerate them at any time:

```bash
magsurvey examples examples/data
```

| File | Content | How it was made |
|---|---|---|
| `ground_survey_raw.csv` | Walking survey, 31 N–S lines × 81 stations (20 m × 5 m), **absolute total field**, local time (Europe/Vienna), UTM 33N | IGRF-14 vector field at each reading + sphere, dipping dyke and remanent block (forward models) + synthetic diurnal variation + 0.3 nT noise; 6 planted spikes, 4 missing values (`*`), 3 truncated records |
| `base_station.csv` | Base magnetometer, 10 s sampling, with a 5-minute gap | Same diurnal function + IGRF at the base + 0.1 nT noise |
| `ground_survey_truth.csv` | True anomaly and diurnal at every station | For checking results |
| `ground_example_parameters.json` | Model parameters, spike/missing rows, seed | Provenance |
| `airborne_lines.xyz` | Geosoft-style XYZ, 41 E–W lines (200 m) + 6 ties (2 km), 80 m height, **anomaly** with per-line level errors, UTM 33N | Fault step, two dykes, deep sphere; level errors N(0, 4 nT) on lines, N(0, 1 nT) on ties; 0.15 nT noise |
| `airborne_truth.csv`, `airborne_example_parameters.json` | Truth and parameters | Provenance |

The diurnal signal is a teaching simplification (a sum of sinusoids), not a
physical model of the solar-quiet variation.

## Tutorials

- `tutorial_python.py` — the complete ground-survey workflow in Python.
- `docs/USER_GUIDE.md` — the same workflow in the GUI and CLI, plus the airborne
  levelling exercise.

## Real-data examples

- `usgs_santa_fe_east/` — scripts that process the raw line data of a USGS
  helicopter survey end to end and compare every stage with the published
  channels and grid. The data are public domain but not included: the folder's
  README says where to download them.
- `usgs_pea_ridge/` — scripts that invert a USGS helicopter survey over a mined
  orebody and compare the 3-D model, and bodies under a profile, with the mine maps.
  Criteria fixed beforehand; failures reported. The data are public domain but not included.
- `ga_yathong/` — scripts that import a Geoscience Australia survey of 24 million
  records (7.7 GB, ASEG-GDF2), level, grid and microlevel it, and compare each stage
  with the contractor's channels, including which main-field model it used. The
  data are not included: the folder's README says how to request them.

## Real data

Public magnetic data are available from national geological surveys, for example
Geoscience Australia, the USGS and the BGS. They are **not** redistributed here; check
each provider's licence and cite them as they request.
