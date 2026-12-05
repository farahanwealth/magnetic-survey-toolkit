# 3. Gridding

Code: `gridding/core.py`.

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
out. It needs the line-type column mapped, and it reports how many records it left
out.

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
| minimum curvature | 1.25 nT |
| cubic | 1.19 nT |
| linear | 1.66 nT |
| idw | 2.12 nT |
| nearest | 3.17 nT |

The residual error is across-line undersampling, which no method can remove.
Tests also cover exact planes, exactness at nodes, blanking, tension behaviour and
coarse-to-fine versus direct agreement.
