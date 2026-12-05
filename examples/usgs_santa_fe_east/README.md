# Real airborne line data, end to end: USGS Santa Fe East

These scripts take the raw line data of a real helicopter survey through the whole
processing chain with magsurvey. They compare every stage with the contractor's own
channels and the final grid with the one the USGS published. The results are in
[docs/VALIDATION.md](../../docs/VALIDATION.md). The lessons are in
[docs/theory/02_corrections.md](../../docs/theory/02_corrections.md) (levelling,
microlevelling) and [docs/theory/03_gridding.md](../../docs/theory/03_gridding.md)
(tie lines).

## The data

Bankey, V., Grauch, V. J. S., Drenth, B. J., & Geophex, Ltd. (2006). *Digital data
from the Questa-San Luis and Santa Fe East helicopter magnetic surveys in Santa Fe and
Taos Counties, New Mexico, and Costilla County, Colorado.* U.S. Geological Survey
Open-File Report 2006-1170. <https://pubs.usgs.gov/of/2006/1170/>

USGS data are in the public domain. They are not included in this repository:
download them yourself.

1. <https://pubs.usgs.gov/of/2006/1170/downloads/linedata/sfelinedata.zip>: unzip
   `sfelinedata.xyz` (about 135 MB of text, 553 943 records).
2. <https://pubs.usgs.gov/of/2006/1170/downloads/grids/sfemaggrd.zip>: unzip
   `sfemag.gxf`, the published grid.

Put both files in one folder, the *data folder*. Read the survey report and
`LINEDATAINFO.TXT` (in *downloads → linedata*) for the meaning of the columns.

## Run

```bash
python sfe_pipeline.py <data folder> <work folder>        # 1 to 2 minutes
python sfe_checks.py <work folder>
python sfe_figure.py <work folder> sfe_validation.png
```

The scripts read the data files and never change them. The pipeline overwrites only
`<work folder>/proj`, and only if it is a magsurvey project left by an earlier run.

| Script | What it does | Writes |
|---|---|---|
| `sfe_pipeline.py` | Steps: import (EPSG:26713); QC; diurnal correction from the base column; IGRF-14; tie-line levelling (`network_robust`, and the other three methods for comparison); gridding of the traverse lines at 50 m; microlevelling; RTP. It compares each stage with the contractor's channels and the grid with `sfemag.gxf`, and saves the recipe | `results.json`, `sfe_recipe.json`, the project in `proj/` |
| `sfe_checks.py` | Checks how the USGS residual channel was made, compares two microlevelling filters on the USGS's own input, and checks the noise estimate against the rounding of the values | `checks.json` |
| `sfe_figure.py` | Draws the final grid, the USGS grid and their difference | the PNG |

## What to expect

These numbers were measured with magsurvey 0.1.0 plus the changes of the 0.2 work;
see `docs/VALIDATION.md` for the full table.

- Diurnal correction: equal to the contractor's `magd` within the file's 0.01 nT.
- Levelling: crossover misfit 113.47 → 8.71 nT RMS, median 3.00 nT. The
  contractor's levelled channel has 9.73 and 3.76 nT.
- Final grid: the USGS grid plus a constant 82.0 nT, with a std of 3.29 nT and a
  correlation of 0.9996.

The import warns that the x/y and the longitude/latitude columns are 52 m apart.
That is expected: the x/y are NAD27 and the longitude/latitude WGS 84.
