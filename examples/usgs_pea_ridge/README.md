# Inverting a real survey over a known orebody: Pea Ridge, Missouri

The Pea Ridge iron mine is a good test of a 3-D inversion. A modern helicopter survey
crosses it, and the orebody under it has been drilled, mined and mapped. These scripts
take the survey from the raw file to a 3-D model and to bodies under a profile, and
compare both with the mine maps.

**The success criteria were written down before the first inversion was run.** They are
in `pr_pipeline.py` (`CRITERIA`), and the ones that fail are reported as failures.

![The anomaly, a layer of the model and two sections, with the mapped ore](../../docs/images/pea_ridge_inversion.png)

## What came out

| Question | Known | Defaults (data error assumed: 87 nT) | Data error measured: 21 nT | |
|---|---|---|---|---|
| Where is it? (strongest cell) | centre of the mapped ore, ± 150 m | 155 m away | 155 m away | pass |
| The same, against the first reference | the nearest of two public mine records | 571 m away | 571 m away | **fail** |
| How deep is the strongest cell? | ore from 400–500 m to below 975 m | 1 684 m (**fail**) | 1 442 m (pass) | limit: 1 500 m |
| Which way does it run? | N 60–70° E | N 65° E | N 66° E | pass |
| How deep does it go? | > 975 m (drilled); 1.5 to > 4 km (published models) | half-maximum down to 3.5 km | half-maximum down to 3.1 km | not decided by the data |
| Which susceptibility? | 0.05–0.5 SI (samples) | 0.38 SI | 0.47 SI | the model is far wider than the ore, so this is no measurement |

Bodies under a profile across the ore:

| Body | Misfit | Susceptibility | Top |
|---|---|---|---|
| The ore as mapped (96 × 979 m), 0.5 SI | 1 206 nT | gives 383 nT of the 3 811 nT observed | 450 m |
| The same shape, susceptibility fitted | 469 nT | 5.0 SI | 450 m |
| The same shape, moved to fit | 96 nT | 12.7 SI | 813 m (**fail**) |
| 400 m wide, moved to fit | 76 nT | 2.1 SI | 686 m (**fail**) |
| Free outline, free susceptibility (two starts) | 43–44 nT | 1.4 and 6.6 SI | 419–420 m (pass) |
| Free outline, at most 0.5 SI | 39 nT | 0.5 SI | 335 m (pass) |

The free outlines widen downwards into cones, up to 0.3, 1.3 and 2.9 km wide at their base. That is
not how the ore looks. The criterion "0.2–0.7 SI for a body 50–180 m wide" **fails** for every fitted
body of that width.

## What to learn from it

1. **Position and strike can be trusted.** In all 12 runs the strongest cell stayed in the same place
   and the strike stayed at 64–66°.
2. **Depth depends on the data error you state.** With the assumed error the model was too
   deep. The program says so: the misfit still has a pattern, so use a smaller error.
   Following that advice ends at 21.8 nT. The tie lines, which the grid had not seen,
   measure 21.3 nT. Neither way uses the geology.
3. **The inverted body is much too wide.** At the ore's depth it is 0.5–1.2 km wide (at half its
   maximum); the ore is 50–180 m wide. It is the smoothest body that explains the data, not the
   orebody.
4. **Several very different bodies fit about equally well.** The data cannot tell a thin body of
   5–13 SI from a wide one of 0.5 SI.
5. **The mapped ore alone does not explain the anomaly** at the susceptibility quoted for its
   rock: it gives a tenth of it. Either the massive ore is much more magnetic than those
   samples (pure magnetite averages about 6 SI), or magnetic rock reaches far beyond the mapped
   ore. The magnetic data cannot say which.

Some agreement may be luck. The top read at half the maximum is 454 m here, and the ore is at
400–500 m. In synthetic tests (`misfit_pattern.py`) that reading was 35–48 % too shallow even with
the right data error.

## Limits of this test

- Flat ground and one sensor height (76.7 m) are assumed. The real clearance varied by ± 17 m
  and the ground by ± 31 m (standard deviations).
- Self-demagnetisation is neglected. It matters above about 0.1 SI.
- More than 50 million tonnes of ore had been mined by 2001, before this survey, and the top of the body is partly hematite, which is
  hardly magnetic. Both make the magnetic top deeper than the drilled top.
- The position of the mapped ore rests on public records of the shaft, 120 m apart.

## The data

McCafferty, A. E. (2016). *Helicopter magnetic and gravity gradiometry survey over the Pea
Ridge iron mine and surrounding area, southeast Missouri, 2014.* U.S. Geological Survey data
release. <https://doi.org/10.5066/F78P5XM4> (public domain)

The data are not included in this repository. From the
[ScienceBase page](https://www.sciencebase.gov/catalog/item/5730a3a0e4b0dae0d5db1eab) download
`USA-Southeast-Missouri-Region-AirborneMagnetics.csv` (56 MB).

## Run

```bash
python pr_pipeline.py <the csv file> <work folder>      # about 3 minutes
python pr_figure.py <work folder> pea_ridge.png
python misfit_pattern.py                                # about 1 minute, needs no data
```

| File | What it does |
|---|---|
| `pr_pipeline.py` | Import (EPSG:32615), IGRF-14 removal, comparison with the contractor's anomaly, gridding of the traverse lines at 100 m, the grid's error on the tie lines, 12 inversions, 8 profile models. Writes `results.json` and the project in `proj/` |
| `pr_figure.py` | Draws the figure above |
| `ore_outline.json` | The ore on the 2,475-foot level, digitised from the USGS mine map. It is used only to judge the result |
| `misfit_pattern.py` | The synthetic test behind the program's warning about too large a data error |

The numbers above were measured with magsurvey 0.1.1 plus the changes listed under
*Unreleased* in the changelog.

## Where the known geology comes from

- Ore outline, length, width and strike at 754 m: Seeger, C. M., Nuelle, L. M., Day, W. C.,
  Sidder, G. B., Marikos, M. A., & Smith, D. C. (2001). *Geologic maps and cross sections of mine
  levels at the Pea Ridge iron mine, Washington County, Missouri.* USGS Map
  [MF-2353](https://pubs.usgs.gov/publication/mf2353).
- Strike N 60° E, near-vertical dip: Whitten, C. W., & Yancey, R. J. (1990). *Characterization of
  the rare-earth mineralogy at the Pea Ridge deposit, Missouri.* U.S. Bureau of Mines
  [RI 9331](https://stacks.cdc.gov/view/cdc/10350/cdc_10350_DS1.pdf).
- Top of the ore, hematite cap, drilled depth: [PorterGeo](https://portergeo.com.au/database/mineinfo.php?mineid=mn186).
- Base of the 2.5-D model at 1.5 km: Ives, B. T., & Mickus, K. (2019). *Pure and Applied
  Geophysics*, 176, 297–314. [doi:10.1007/s00024-018-1967-x](https://doi.org/10.1007/s00024-018-1967-x)
- Sample susceptibilities of 0.05–0.5 SI (McCafferty et al., 2016, quoted there), and inversions of
  this same survey that reach from 250 m to more than 4 km: Vatankhah, S., Huang, X., Renaut, R. A.,
  Mickus, K., & Lin, J. (2023). *Geophysical Journal International*, 235(2), 1064–1085.
  [doi:10.1093/gji/ggad290](https://doi.org/10.1093/gji/ggad290)
- Susceptibility of pure magnetite, 6 SI on average:
  [University of British Columbia](https://www.eoas.ubc.ca/courses/eosc350/content/foundations/properties/magsuscept.htm).

The second reference for the position, the centre of the mapped ore, was added to the plan when the
mine maps showed that the public records mark the shaft and the settlement. That was also before the
first inversion.

One value had to be corrected after the default inversion had been run. The criterion's 0.2–0.7 SI came from a
search summary that could not be traced to a paper; the published range is 0.05–0.5 SI. The
criterion is reported as it was written, and fails with either range.
