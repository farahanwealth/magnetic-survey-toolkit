# 3. Gridding

Code: `gridding/core.py`, `gridding/kriging.py`, `gridding/eqsources.py`.

## The problem

Filters, derivatives and RTP need values on a regular grid. Survey data are
irregular and very anisotropic: dense along lines (metres) but sparse across them
(tens to hundreds of metres). **Every grid is an interpretation of the data
between lines.**

## Methods

| Method | Idea | Strength | Weakness |
|---|---|---|---|
| nearest | value of the closest reading | honest, fast | blocky |
| linear | Delaunay triangles, planar facets | exact at data, no overshoot | facets, "triangles" across lines |
| cubic | Clough–Tocher C¹ triangles | smooth | can overshoot near steep gradients |
| idw | Σwᵢdᵢ/Σwᵢ, wᵢ = rᵢ⁻ᵖ | simple | "bull's-eyes", flat spots at data |
| **minimum curvature** | smoothest surface honouring the data | industry standard for potential fields | slower, may need tension |
| kriging | weights that minimise the error for a fitted variogram | gives a standard-deviation grid; good for irregular data | the uncertainty is only as good as the model |
| equivalent sources | a layer of sources below the data, fitted, then evaluated | uses the heights; the grid is a possible field | needs an anomaly; dense solver limits the size |

Kriging and equivalent sources are separate operations (*Grid by kriging*, *Grid by
equivalent sources*) because each needs settings and produces results that the
other methods do not. Both use the same cell size, blanking and tie-line options as
*Grid survey data*, and blank exactly the same nodes.

### Minimum curvature in this toolkit

The grid u minimises

$$J(u)=\sum_i(\mathcal{B}u-d_i)^2+\lambda\Big[(1-T)\iint(u_{xx}^2+2u_{xy}^2+u_{yy}^2)+T\iint|\nabla u|^2\Big]$$

- 𝓑 bilinearly interpolates the grid to each reading, so many readings per cell
  are averaged in the least-squares sense.
- The bending term is the thin-plate energy. Its Euler–Lagrange equation in the
  interior is ∇⁴u = 0, the equation solved by Briggs (1974).
- The **tension** T (Smith & Wessel, 1990) penalises slope. Away from data the
  surface relaxes towards flat instead of extrapolating trends, and overshoots
  between lines are suppressed.
- With T = 0, planes are reproduced exactly (they are in the null space). This is
  verified by a test.
- λ (`smoothing`) trades fit against smoothness. The data-misfit RMS is reported.

The sparse system is solved directly (SuperLU) up to 300 000 nodes; above that, a
coarse-to-fine conjugate-gradient scheme is used and its residual is reported.
Measured: 160 000 nodes take about 8 s on a laptop.

## Kriging

**The problem.** Every method guesses the field between readings. Kriging also
says how good the guess is likely to be at each node, from a statistical model of
how values vary with distance. That is useful for irregular data such as ground
stations and compilations, and wherever the reader needs to know which parts of a
grid to trust.

**The variogram.** The semivariogram measures how different two values tend to be
as a function of their distance h:

$$\gamma(h)=\tfrac12\,\mathrm{E}\big[(z(\mathbf x+\mathbf h)-z(\mathbf x))^2\big]$$

The toolkit estimates it from the data with Matheron's (1963) estimator: half the
mean squared difference of all pairs in each distance bin, from at most 3 000
randomly chosen readings. It then fits one of three models by weighted least
squares, giving more weight to bins with many pairs and to short distances
(Cressie, 1985). Each model has three parameters:

- **nugget** c₀: the jump at h → 0, from noise and variation shorter than the
  sampling;
- **sill**: the level the curve reaches, i.e. the variance of values far apart;
- **range** a: the distance at which it gets there (about 95 % of the sill).

| Model | γ(h) | Shape near 0 | Suits |
|---|---|---|---|
| spherical | c₀ + c(1.5h/a − 0.5h³/a³), constant beyond a | straight | rough fields |
| exponential | c₀ + c(1 − e^(−3h/a)) | straight | rough fields |
| gaussian | c₀ + c(1 − e^(−(h/(4a/7))²)) | flat (parabolic) | very smooth fields, such as potential fields far above their sources |

The parameters follow PyKrige's conventions, so results can be compared with it
directly. The **auto** setting fits all three and keeps the one that predicts best
in cross-validation (below). On random fields built with an exponential variogram
it chose the exponential model every time. The gaussian model keeps a nugget of at
least 0.01 % of the largest semivariance: with none, its equations become nearly
singular for close readings (on a smooth test field, standardised errors of about
5 000 instead of about 1).

**The kriging equations.** The estimate at a node is a weighted sum of nearby
readings, ẑ₀ = Σλᵢzᵢ. *Ordinary* kriging assumes an unknown mean that is constant
within the neighbourhood, and chooses the weights that make the estimate unbiased
(Σλᵢ = 1) and its error variance smallest:

$$\sum_j\lambda_j\,\gamma(\mathbf x_i-\mathbf x_j)+\mu=\gamma(\mathbf x_i-\mathbf x_0),\qquad \sum_j\lambda_j=1$$

$$\sigma^2_{OK}=\sum_i\lambda_i\,\gamma(\mathbf x_i-\mathbf x_0)+\mu$$

μ is a Lagrange multiplier (Isaaks & Srivastava, 1989, ch. 12). The square root
σ is the **kriging standard deviation**, saved as a second grid.

**What the code does.**

1. Reduce the data to one value per cell (block mean). Near-duplicate readings make
   the equations unstable and add nothing.
2. Fit the variogram, or use the nugget, sill and range you give.
3. For each node that will not be blanked, take up to 32 nearby readings, at most 8
   from each quadrant around the node. With line data the nearest readings all lie
   on one line; the **quadrant search** brings in the next line too. In a test with
   a field equal to y and lines 100 m apart, plain nearest-neighbour kriging at 40 m
   from a line returned that line's value; with quadrants it interpolated between
   the lines.
4. Solve the (k + 1) × (k + 1) system of every node in batches of 4 000 nodes.

**Cross-validation.** Each of up to 1 000 readings is left out in turn and
predicted from the others. The report gives the RMS error and the **standardised
errors** (error ÷ kriging standard deviation). If the model's uncertainty is
realistic, their standard deviation is about 1 and about 5 % of them exceed 2. The
operation warns when it is outside 0.7–1.4: the standard-deviation grid should
then be read as relative (where is the grid better or worse?), not as nT.

**What the outputs mean.**

- The kriging grid: the estimate. Between lines it is about as accurate as minimum
  curvature (see Validation).
- The standard-deviation grid: low on and near the readings, rising between lines
  and into gaps. It depends on the data geometry and the variogram, **not** on the
  values themselves. It does not know where the field is steep: in the validation
  below, the largest errors sit over the anomalies, which the standard deviation
  does not single out.
- The variogram plot in the results window: the experimental points (larger = more
  pairs) and the fitted curve. A curve that keeps rising and never levels off means
  a trend at the scale of the survey. The operation warns, and removing the
  regional field first gives a cleaner variogram.

**Common mistakes.**

- Trusting the standard-deviation grid without looking at the cross-validation.
- Kriging dense line data with all neighbours from one line (quadrant search off).
- Using the gaussian model without a nugget (the toolkit prevents it).
- Expecting kriging to beat minimum curvature on line data. It mainly adds the
  uncertainty grid; the information between lines is the same.

## Equivalent sources

**The problem.** The other methods treat the readings as values on a flat map.
When readings were taken at different heights (drape flying over hills, a ground
survey over topography, two surveys flown at different heights), they mix
different levels of the field. A reading 40 m above a source and one 120 m above
it are not comparable.

**The principle.** Above its sources a potential field is harmonic, so it can be
reproduced by fictitious sources below the readings (Dampney, 1969). Here they are
point sources, each contributing cⱼ/r:

$$T(\mathbf p)\approx\sum_{j=1}^{m}\frac{c_j}{\lvert\mathbf p-\mathbf q_j\rvert}$$

The coefficients cⱼ are fitted to the readings, using each reading's real
position, height included. The fitted sources then give the field anywhere above
them: on a regular grid **at one height** (Cordell, 1992). The grid is a field that
could physically exist, not just a smooth surface through the points. A grid
height above the readings is upward continuation; one below them is downward
continuation, which amplifies noise (the operation warns).

**What the code does** (the model of Harmonica's `EquivalentSources`):

1. Reduce the data to one value per cell, with the mean height.
2. Place one source per block of `source_spacing` (default: the cell size), below
   the block's median position, at a `depth` of 4.5 times the mean distance between
   neighbouring sources (Harmonica's default). Deeper sources give a smoother field;
   shallower ones follow short wavelengths and noise.
3. Fit by damped least squares. The Jacobian columns are scaled to unit variance,
   so the damping α is dimensionless:

   $$(\tilde A^{\mathsf T}\tilde A+\alpha I)\,\tilde c=\tilde A^{\mathsf T}d$$

4. Choose α by **spatial-block cross-validation** unless you give it: blocks of
   twice the source spacing are left out in turn and predicted from the rest, so
   the test includes the gaps between lines. The values tried are 10⁻⁴ … 10.
5. Compute the field of the sources at the grid nodes that are not blanked.

The normal matrix is dense (m × m), so at most 4 000 sources are used. For larger
surveys the source spacing is increased, and the operation says so: wavelengths
shorter than about twice the spacing are then smoothed. Gradient-boosted
equivalent sources (Soler & Uieda, 2021) remove this limit; they are on the
roadmap.

**What the outputs mean.** One grid, at the stated height, named with it. The
report gives the number of sources, their depth, the damping and how it was
chosen, and the misfit at the readings. With the damping from cross-validation, the
misfit came out at about the noise level in the tests: the fit follows the signal
and leaves the noise.

**Common mistakes.**

- Using the absolute total field. Its main-field part comes from the core and
  cannot be represented by sources just below the survey; the operation refuses it.
- Elevations in a different vertical reference or unit from the coordinates.
- A grid height below the readings "for more detail": that is downward
  continuation.
- Forgetting to map the elevation column. The method then treats all readings as
  level and loses its main advantage (the operation warns).

## Honesty: blanking

After any method, nodes farther than `blank_distance` from the nearest reading
become no-data. The default is 2 × the median nearest-neighbour distance, or 2 cells.
For line data, set it to about one line spacing. The blanked fraction is reported;
in the GUI the gaps are visibly white.

## Tie lines: grid them or leave them out?

Tie lines exist to level the traverse lines. After levelling, each crossover still
has a small misfit. A tie runs across every line, so in the grid its misfits line
up along the tie. Where the tie has a level error of its own that levelling did not
remove, they show as a streak.

The option **Grid traverse lines only** (`exclude_tie_lines`) leaves the tie records
out, and it reports how many. It reads the line-type column. A file without that
column needs the line names: the lines that run across the others are then taken as
ties, and a warning names them so that you can check them on the map.

Real data. The USGS grid of the Santa Fe East survey (Bankey et al., 2006) was made
without the ties: its microlevelled channel has no values on the tie records. The
toolkit's final grid (levelled, gridded at 50 m, microlevelled) was compared with it
at 165 763 common nodes:

| Gridded records | Points | Grid's data misfit (RMS) | Std of the difference of the final grids |
|---|---|---|---|
| traverse lines and ties | 459 526 | 1.11 nT | 4.13 nT, with a streak along tie 2712 |
| traverse lines only | 408 627 | 0.27 nT | 3.29 nT, no streak |

The difference figure is in [`docs/VALIDATION.md`](../VALIDATION.md).

## Cell size

Rule of thumb: **¼ to ⅕ of the line spacing** (e.g. Reeves, 2005).
`suggest_cell_size` uses ¼ of the estimated line spacing, or the median station
spacing for non-line data, and states which rule it used.

## Cutting out a window

**Cut out part of a grid** (`gridding.window`) keeps the nodes inside a rectangle and
copies their values without interpolating. Use it before a 3-D inversion of one
target in a large survey: the inversion then spends its cells on the ground you are
asking about.

- Make the window several times wider than the depth you expect. The field should
  return to its background level inside it, on every side.
- Apply reduction to the pole, derivatives and continuation **before** cutting. They
  are least reliable near an edge, and a cut makes new edges.
- A cut does not remove the regional field. Inside a small window it looks like a
  constant or a slope, and the inversion has to be told to allow for it (see
  [3-D inversion](05_modelling_and_interpretation.md)).

## Common mistakes

- Gridding longitude/latitude with a metre cell size. The software refuses; project first.
- A tiny cell size "for more detail" gives no information across lines and slows everything.
- Leaving extrapolated edges and holes in place, then running FFT filters: the
  artefacts become "anomalies".
- Using cubic or IDW without looking for overshoots and bull's-eyes.

## Validation (measured)

A synthetic survey (100 m lines, 10 m stations, sensor 30 m above a sphere and a
dipping dyke; true-field std 10.9 nT) was gridded at 25 m and compared with the
exact field. RMS errors:

| Method | RMS error |
|---|---|
| equivalent sources | 1.13 nT |
| cubic | 1.19 nT |
| kriging (auto: gaussian variogram) | 1.22 nT |
| minimum curvature | 1.25 nT |
| linear | 1.66 nT |
| idw | 2.12 nT |
| nearest | 3.17 nT |

The residual error is across-line undersampling, which no method can remove.
Tests also cover exact planes, exactness at nodes, blanking, tension behaviour and
coarse-to-fine versus direct agreement.

On this survey the kriging standard deviation has a median of 0.16 nT, but its
correlation with the actual error is only 0.21: the large errors are over the
anomalies, between lines. Cross-validation reported standardised errors with a
standard deviation of 1.51, and the operation warned that the uncertainty is not
calibrated.

**Kriging** is checked against PyKrige, used as an independent reference:

- **Agreement:** the same variogram and neighbourhood give the same estimates to
  within 10⁻⁵ of the data range, and the same variances to within 10⁻⁶ of the sill.
  This holds for all three models, with all readings and with the 20 nearest.
- **Exactness:** kriging reproduces the readings and a constant field exactly.
- **Calibration:** three Gaussian random fields were built with an exponential
  variogram and noise. 500 held-out points were predicted from 1 100. The
  standardised errors had standard deviations of 0.97–1.01 with the true variogram
  and 0.96–1.01 with the fitted one, and 3.4–4.6 % of them exceeded 2 (4.6 %
  expected).

**Equivalent sources** are checked against Harmonica:

- **Agreement:** with the same sources and damping, the same field to within
  2 × 10⁻¹⁰ nT.
- **Readings at different heights:** 1 500 readings draped between 40 and 120 m,
  with 0.3 nT of noise, were compared with the true field on a grid at 100 m.
  Equivalent sources were off by 0.14 nT RMS (largest error 2.8 % of the peak).
  Minimum curvature, which cannot use the heights, was off by 1.14 nT RMS and up to
  11.7 nT.
- **Upward continuation:** flat readings at 50 m predicted the field at 300 m to
  within 0.054 nT (0.32 % of its 17.2 nT peak).
- **Damping:** the damping chosen by cross-validation left a misfit of 0.28 nT for
  0.3 nT of added noise.
