# A large real survey: Geoscience Australia's Yathong line data

These scripts run a real airborne survey of **24 million records** through magsurvey
and compare each stage with the contractor's own processing. The survey is Yathong
(P5023): 802 lines, 200 m line spacing, flown in 2023 for the Geological Survey of
New South Wales. The results are in [docs/VALIDATION.md](../../docs/VALIDATION.md).
The lessons are in [docs/theory/01_import_and_qc.md](../../docs/theory/01_import_and_qc.md)
(large files, datums) and [docs/theory/02_corrections.md](../../docs/theory/02_corrections.md)
(the main-field model, levelling).

## The data

Geoscience Australia (2023). *Yathong Magnetic Gradient and Radiometric Survey, NSW,
2023, (P5023), Magnetic Line Data - Reduced.* eCat 149221.
<http://pid.geoscience.gov.au/dataset/ga/149221>

Licence holders: Commonwealth of Australia (Geoscience Australia) and State of New South
Wales (Department of Regional New South Wales). Read the licence file that comes with
the delivery. The data are not included in this repository.

1. Request the line data from Geoscience Australia's Geophysical Archive Data Delivery
   System (GADDS): method *magnetic*, dataset type *line*, the dataset above. The
   delivery is a zip of about 1.2 GB, available for 48 hours from the link in the
   e-mail.
2. Unzip it, then unzip `P5023_magnetic_gradient_reduced_ASEG_GDF2.zip` inside it.
   Put `P5023_magnetic_gradient_reduced.dat` (7.7 GB of text), `.dfn` and `.des` in
   one folder, the *data folder*. Read the `.des` first: it describes the survey and
   its channels.
3. Optional: the IGRF-13 coefficient table,
   <https://www.ngdc.noaa.gov/IAGA/vmod/coeffs/igrf13coeffs.txt>, to test which
   main-field model the contractor used.

The file has no raw total field. Its channels are the anomaly after the contractor's
diurnal and main-field corrections (`mag_1_diur_igrf`), the same after tie-line
levelling (`_tie`) and after microlevelling (`_tie_micro`). The toolkit levels and
microlevels the first; each result is compared with the contractor's.

## Run

```bash
python yathong_pipeline.py <data folder> <work folder> [igrf13coeffs.txt]
python yathong_figure.py <work folder> yathong_validation.png
```

`<work folder>` needs about 12 GB of free disk space: the raw file is copied into the
project, and each processing step stores its dataset. On a 6-core laptop (AMD Ryzen 5
PRO 4650U, 23 GB) the pipeline takes 16 minutes and uses at most 9.6 GB of memory
(during gridding), so it needs a computer with 16 GB or more. Every number goes to
`<work folder>/results.json`, including the time and memory of each step.

| Step | Settings | Why |
|---|---|---|
| Import | the `.dat`; 12 of the 21 columns; field `mag_1_diur_igrf`, **anomaly**; CRS **EPSG:7855** (GDA2020 / MGA zone 55) | the CRS box is filled from the field attributes; the check shows the longitude/latitude are GDA94 |
| Line types | `line_type` 2 = traverse, 4 = tie: **Tie-line values `4`** | the code matches the line directions on all 802 lines |
| Levelling | **network_robust** | compared with the contractor's `_tie` channel |
| Gridding | minimum curvature, 100 m, blanking 400 m, **Grid traverse lines only** | a 50 m grid of this survey would exceed the toolkit's 4 million node limit |
| Microlevelling | azimuth 90°, line spacing 200 m, factor 4 | compared with what the contractor removed |

## What you should get

| Result | Value |
|---|---|
| Records imported | 24 029 501 (0 malformed) |
| CRS check | x/y and longitude/latitude 1.58 m apart in EPSG:7855; as GDA94 transformed to GDA2020, 0.005 m |
| Line types | 753 traverse lines (code 2), 49 tie lines (code 4); the codes agree with the line directions |
| `igrf` channel | IGRF-14 at 2023.5 − contractor = −42.7 nT; IGRF-13 at 2023.5 − contractor = −3.9 nT; 0.005–0.008 nT left after a plane for any single date |
| Crossover misfit (29 957) | 3.41 nT RMS before; 0.56 nT after `network_robust`; 0.48 nT in the contractor's tie-levelled channel |
| Levelling, per line | toolkit − contractor: std 0.03 nT; correlation of the corrections 0.9999 |
| Levelled grids | toolkit − contractor: −1.21 nT, std 0.026 nT about it |
| Microlevelling | toolkit removed 0.32 nT RMS, contractor 0.43 nT; correlation 0.43 |
| Final grids | toolkit − contractor: −1.21 nT, std 0.43 nT about it; correlation 0.99988 |

The figure shows the two final grids and their difference.

![Yathong: the toolkit's final grid, the contractor's final channel gridded the same way, and their difference](../../docs/images/yathong_validation.png)
