# 5. Forward modelling and interpretation aids

Code: `modelling/dipole.py`, `prism.py`, `bodies.py`, `synthetic.py`;
`modelling/polygon.py`, `profile_model.py`, `inversion3d.py`;
`interpretation/euler.py`, `edges.py`.

Sections 5.7 and 5.8 go the other way round: from the anomaly to a model of the
ground, by drawing bodies under a profile or by inverting a grid.

## 5.1 Forward models (the test oracle)

**Dipole.** **B** = (μ₀/4π)·[3(**m**·r̂)r̂ − **m**]/r³. Outside a uniformly magnetised
sphere this is *exact*, with **m** = **M**·(4/3)πR³.

**Prism.** **B** = (μ₀/4π)·**T M**, where T_ij = ∂ᵢ∂ⱼ∫dV/r. These second derivatives
have closed forms evaluated at the 8 corners (arctan and log terms; Nagy et al., 2000;
Bhattacharyya, 1964). Care is needed with singular corner terms; the code documents
how each is handled. Observation points must lie above every body.

**Magnetisation.** Induced: **M** = χ·**F**/μ₀ (weak-field; self-demagnetisation
neglected, accurate to about χ/3, i.e. 3 % for χ = 0.1 SI). Remanent: an independent
vector. The Koenigsberger ratio Q = M_r/M_i is available.

**Geological bodies:**

- sphere;
- block (rotatable);
- dipping dyke (a stair-step of prisms; converges as `n_steps` grows; tested);
- sill;
- fault step (a layer offset across a vertical fault).

**Validation:**

- far-field prism = dipole (5.6e-7 relative);
- Laplace (trace-free tensor);
- the null external field of a laterally infinite slab;
- rotation symmetry;
- agreement with Harmonica to 1e-14 (prisms) and 1e-10 (dipoles).

### Total-field anomaly

A magnetometer measures |**F** + Δ**B**| − |**F**|; models usually report f̂·Δ**B**.
The difference is ≤ |Δ**B**|²/(2|**F**|), for example 10 nT for a 1000 nT anomaly in a
50 000 nT field. Both are available (`exact_tmi`).

## 5.2 The three levels — always keep them apart

1. **Mathematical processing**: derivatives, filters, RTP. These are deterministic
   and reproducible.
2. **Geophysical interpretation aids**: edges, Euler depths, spectral depths. These
   are estimates under stated assumptions.
3. **Geological hypotheses**: "this is a dolerite dyke", "this is a fault". These are
   the interpreter's responsibility and are recorded only in the project's
   interpretation notes, labelled as such in reports.

**Non-uniqueness.** By Gauss's theorem, infinitely many source distributions
produce identical external fields. For example, a uniformly magnetised sphere is
indistinguishable from a point dipole. Magnetic data constrain *magnetisation
contrasts*, not rock types.

## 5.3 Euler deconvolution (Reid et al., 1990)

For a field homogeneous of degree −N (z down):

$$(x-x_0)T_x+(y-y_0)T_y+(z-z_0)T_z = N(B-T)$$

This is solved by least squares in moving windows for (x₀, y₀, z₀, B). Structural
index N for total-field data:

| N | Source |
|---|---|
| 3 | sphere/dipole |
| 2 | pipe/cylinder |
| 1 | thin dyke or sill edge |
| 0 | contact |

Solutions are accepted if the depth is positive, the relative depth error is
≤ `max_depth_error`, and the position is near the window.

**Cautions.**

- Depth scales with the assumed N; a test shows a smaller N gives shallower depths.
- Solutions cluster along real sources; scattered solutions are noise or interference.

**Validation.** A sphere at 250 m depth (SI 3) gives a median depth of 251.6 m from 13
accepted solutions near the source. The test tolerance is 10 %.

## 5.4 Edge detection (Blakely & Simpson, 1986)

The THD of RTP data peaks over steep contacts. Each node is compared with its
neighbours in 4 directions, and a parabola gives the sub-cell position and
amplitude. Requiring ≥ 2 directions suppresses noise.

**Validation.** For a deep vertical-sided block under a vertical field, the median
distance of maxima from the true edges is 0.12 m (192 maxima, 20 m cells).

**Caution.** Maxima shift when data are not RTP, when contacts dip, or when sources
are close together. A maximum is a mathematical feature, not a fault.

## 5.5 Using synthetic models to learn

Try these with `modelling.synthetic_grid`:

1. A dyke at I = 60°, then at I = 10°. See how the anomaly shape changes and why
   RTP becomes unstable.
2. Add remanence opposite to the field, then compare RTP with the analytic signal.
3. Grid a synthetic line survey with each method and use `analysis.grid_difference`
   against the directly computed grid.
4. Continue a model grid down past the source top, and watch it fail.
5. Grid a draped synthetic survey (readings at different heights) with minimum
   curvature and with equivalent sources, and compare both with the model's field
   computed at one height.

## 5.6 3D views

Code: `viz/vtk3d.py` (GPU view) and `viz/scene3d.py` (simple view); in the
program, the **3D** tab (Ctrl+6).

**Two engines, the same views.** Where the graphics driver offers OpenGL 3.2 or
later (almost every computer made in the last ten years), the 3D tab is drawn on
the graphics card with PyVista and VTK (Sullivan & Kaszynski, 2019):

- surfaces are lit and shaded, and hidden parts are really hidden;
- rotation, zoom and pan are smooth (drag, scroll wheel, middle button);
- the value under the mouse is shown in the status bar: the grid value, the depth
  of an Euler solution, or the reading of a survey line;
- grids are drawn at up to 800 nodes a side;
- **View** turns the camera to oblique, from above (map view), from the south
  or from the west; *Contours* draws contour lines on the relief.

Where it does not, for example on a remote desktop without OpenGL, the tab uses a
simpler matplotlib view and says why. `MAGSURVEY_3D=simple` forces the simple
view. Whether OpenGL works is checked in a separate process, because some
drivers abort the program that tries instead of reporting an error.

**Why look in 3D.** A map shows the field in colour. Two other questions are
easier to answer in 3D:

- **How is the field shaped?** In the **relief** view the height of the surface is
  the field value, coloured as on the map. Peaks, troughs, the steepness of flanks
  and the asymmetry of anomalies stand out.
- **Where are the sources?** In the **depth** view the grid is a coloured plane at
  its observation height, and the Euler depth estimates made from it hang below at
  their depths. Clusters show where several windows agree; scattered points are
  usually noise.

A survey's readings can also be shown at their elevations. That checks a drape
flight or a ground survey over topography: where were the readings actually taken?

**The two vertical axes are never mixed.** In the relief view the vertical axis is
in nT. Its scale is arbitrary, and *Vertical × 1* makes the field's range 35 % of
the larger side. In the depth view everything is in metres, and × 1 is true scale.
A depth estimate and a field value cannot share an axis, so the program does not
draw them together.

At true scale, depths of tens of metres under a survey hundreds of metres wide
look flat. The depth and elevation views therefore open with an exaggeration that
makes the depths about 30 % (elevations about 15 %) of the larger side, rounded to
a simple value. The value in use is shown in the box and in the line below the
figure; set it to 1 to see true scale.

**What to keep in mind.**

- **Exaggeration changes the impression, not the data.** A gentle anomaly looks
  dramatic at × 5. State the exaggeration when you show a 3D figure.
- **Each Euler depth assumes its structural index.** The same anomaly gives
  shallower depths with a smaller index. The legend names the index of each set.
- **Grids are thinned for drawing.** Larger grids are averaged in blocks, to 800
  nodes a side in the GPU view and 160 in the simple view, so very short
  wavelengths may not show in 3D; the map is not affected.
- **The vertical exaggeration scales the drawing, not the labels.** The axes are
  labelled with true values (nT, or metres), at round numbers.
- **The simple view draws hidden parts approximately.** matplotlib draws each
  object as a whole, back to front, not point by point; the grid plane is
  therefore drawn semi-transparent above the depth estimates. The GPU view hides
  them properly.

**Common mistakes.**

- Reading the relief view as topography. It shows the field, not the ground.
- Comparing two relief figures drawn with different exaggerations or colour
  stretches.
- Taking every Euler point as a source. Look for clusters, and compare indices.

## 5.7 Modelling a profile with bodies in a section

Code: `modelling/polygon.py` (the field of a body), `modelling/profile_model.py` (the
model and the fit), `ops_model.py` (the operation *Profile model*); in the program, the
**Section** tab (Ctrl+7).

### The problem

You have an anomaly along a line and an idea of the geology: a dyke, a sill, a contact.
Could it cause this anomaly, and how deep, how thick and how magnetic would it have to
be? Draw the body in a vertical section, calculate its anomaly, and compare.

### The principle

Each body is a polygon in the section with one magnetisation (Talwani & Heirtzler, 1964).
How far it goes on **along strike**, at right angles to the section, matters:

| Name | Along strike | Use it for |
|---|---|---|
| 2-D | without end, both ways | structures much longer than deep (rule of thumb: more than about 10 times their depth) |
| 2½-D | the same limited length on both sides | short dykes, crossed in the middle |
| 2¾-D | a different length on each side | a line that crosses near a body's end |

The field of a uniformly magnetised body is **B** = (μ₀/4π)·**T M**, where T is the
tensor of second derivatives of ∫dV/r. The integral along strike is done first; the
divergence theorem then turns the area of the polygon into a sum over its sides, each of
which has a closed formula. There is no approximation: for a rectangle the result equals
the prism formula to the last digits.

The section may cross the strike at an oblique angle; the body is then turned
accordingly. The **induced** magnetisation is χ**F**/μ₀ as in 5.1, and a **remanent** one
can be added.

### The fit

Three fits, each with more freedom than the one before:

1. **Susceptibility.** With fixed shapes the anomaly is a straight-line (linear) function
   of the susceptibilities and of the regional (a constant and a slope). Least squares
   gives the one best answer.
2. **Position and susceptibility.** Every body may also move sideways and in depth.
3. **Shape and susceptibility.** Every corner may move, but is held near your drawing
   (damping), because the data cannot determine all corners.

For 1 and 2 the program states standard deviations, taken from the scatter of the
readings. They are true **only if the shapes are right**: they say how well the data fix
the depth of *this* body, not whether it is the right kind of body. For 3 it states none,
since the damping, not the data, decides a part of the answer.

It also names what the data can hardly tell apart ("depth and susceptibility of the
block, correlation +0.95"): a deeper, stronger body looks almost like a shallower, weaker
one.

### How to work

1. Choose a line that crosses the structure at right angles, away from other anomalies.
2. Check **main field** and **sensor height** in the panel. They are taken from an IGRF
   step if there is one.
3. Start with one body and fit in steps: susceptibility, then position, then shape.
4. Change the dip by hand and fit again. If both dips fit equally well, the data do not
   say which is right, and neither should you.
5. Compare the susceptibility with values measured on the rock you have in mind
   (Telford et al., 1990, give tables).

### What the results mean

On the example survey's dyke (top at 10 m, 5 m thick, dip 75°, 0.03 SI; profile taken from
the gridded survey, with all its noise and processing):

| Model | Misfit (RMS) | Top | Susceptibility |
|---|---|---|---|
| the program's own plain starting body, position fitted | 1.33 nT | 13.4 m | 0.017 SI |
| the same, then shape fitted (data error 1 nT) | 0.68 nT | 12.0 m | 0.019 SI, 9–15 m thick |
| a 5 m dyke drawn with the right dip, position fitted | 0.77 nT | 12.4 m | 0.035 SI |
| the same dyke dipping the other way | 2.82 nT | 12.3 m | 0.034 SI |

Three lessons:

- The **depth of the top** is found to 2–3.5 m in every row, always too deep.
- The **dip direction** is decided by the data here: the wrong one fits visibly worse.
- **Thickness and susceptibility are not determined separately.** 5 m of 0.035 SI and
  9–15 m of 0.019 SI fit equally well. Only their product is roughly known, as theory says for a
  body thinner than its depth.

### Common mistakes

- **Taking a good fit as proof.** See 5.2: infinitely many bodies fit.
- **Modelling a short anomaly as 2-D.** The body comes out too shallow and too weak. Give
  it ends (*Left, right end*).
- **A forgotten regional.** A slope in the readings becomes a deep body. Let the fit find
  the regional, and look at whether it is reasonable.
- **A profile that ends on the flank of an anomaly.** The fit then invents the missing half.
- **Ignoring remanence.** If no susceptibility above zero fits, or it ends on its limit, the
  magnetisation may point another way. Enter a remanent part, best from measured samples.
- **χ above 0.1 SI.** Self-demagnetisation is neglected; the true value is higher.

## 5.8 3-D inversion for susceptibility

Code: `modelling/inversion3d.py`; the operation *3-D susceptibility inversion*.

### The problem

Instead of drawing bodies, let the computer find a distribution of susceptibility under a
whole grid. The ground is cut into thousands of cells, far more than there are data, so
the data alone can never decide. The inversion chooses the **simplest** model that
explains the data within their error (Li & Oldenburg, 1996).

### The principle

Minimise *misfit* + β × *complexity*, with limits on the susceptibility:

- **Misfit**: the mean of ((observed − predicted)/data error)².
- **Complexity**: the size of the model and its differences between neighbouring cells. It
  makes the model smooth.
- **Depth weighting.** A cell's anomaly weakens with about the cube of its distance.
  Without a correction every source ends up in the top layer. The weight
  (z + z₀)^(−3/2) compensates the decay, so that cells at all depths have an equal chance.
- **β** is found by trial: the largest one (the simplest model) whose misfit equals what the
  stated data error predicts. Fitting better would turn noise into geology.

The cells lie exactly below the grid nodes, at one height, so one layer's anomaly is a
convolution: it is calculated with the Fast Fourier Transform without approximation. The
minimum is found with conjugate gradients that respect the limits (Moré & Toraldo, 1991).

### What the parameters do

| Parameter | Effect |
|---|---|
| Data error | Too large: blurred and too deep. Too small: noise becomes structure. On the example, 5.3, 1.5 and 0.6 nT put the sphere (centre at 18 m) at 38, 28 and 23 m |
| Zero level | What counts as "no source". A leftover level becomes a deep slab. *Edge level* takes the median along the grid's edges |
| Lowest susceptibility | 0 means: magnetised along today's field only. −1 allows reversely magnetised rock, shown as negative |
| Depth of the model | Deep enough to hold the bodies; half the grid's shorter side by default |
| Cell size | Cells much larger than the sensor height cannot represent shallow sources |

### What can be trusted

Measured with one block (120 × 120 × 100 m, 0.05 SI) at three depths and three
inclinations, with 1 % noise and the default settings:

| | Result |
|---|---|
| Position on the map | on the right cell in all 9 cases |
| Depth of the strongest cell | 9 to 36 m below the block's centre (centres at 80, 130, 200 m) |
| Susceptibility of the strongest cell | 0.060–0.065 SI at 80 m, 0.020–0.022 at 130 m, 0.007 at 200 m. **True: 0.05 in all** |
| Susceptibility × volume | 1.4 to 2.7 times the truth |

So: read **where** the magnetic rock is and its rough depth. Do not read a rock's
susceptibility, its volume or tonnage, or the faint deep parts.

### Measure the data error

The data error decides how much detail the model gets and how deep it lies. Guessing it is the most
common way to get a wrong depth. Two ways to find it, neither of which needs geology:

1. **Use the tie lines.** Grid the traverse lines only. Then run *Sample grid at survey points*: it
   reports how far that grid is from the tie lines it has not seen. Cut the grid to the area you will
   invert first, so that only its errors count.
2. **Look at the misfit.** Random errors have no pattern. If neighbouring cells of the misfit agree,
   part of the anomaly was left in it, and the data error is too large. The program measures this,
   warns, and offers to repeat the inversion with half the error.

In three synthetic surveys the correlation between neighbouring cells was 0.59–0.66 with the right
error, 0.77–0.87 with twice and 0.86–0.95 with four times the right error. It is not 0, because
between the lines a grid is interpolated and its errors are alike there.

### A real orebody: Pea Ridge

The Pea Ridge mine (Missouri) has a magnetite body 980 m long and about 100 m wide, from 400–500 m to
below 975 m. A 2014 helicopter survey crosses it. The success criteria were written down first
([scripts and tables](../../examples/usgs_pea_ridge/README.md)).

![The anomaly, a layer of the model and two sections, with the mapped ore](../images/pea_ridge_inversion.png)

- **Place and strike were right** in every run: the strongest cell 155 m from the centre of the mapped
  ore, the strike 64–66° (mapped: 60–70°).
- **The depth was wrong with the default data error** (87 nT): the strongest cell at 1 684 m. The
  program warned about the misfit. Halving the error as advised ended at 21.8 nT, and the tie lines
  measured 21.3 nT. The strongest cell then lay at 1 442 m: better, and still in the lower part.
- **The size was wrong in every run.** At the ore's depth the model is 0.5–1.2 km wide, and it
  reaches 3 km. Smoothness does that.
- **The ore as mapped does not explain the anomaly.** With the 0.5 SI published for its samples it gives a tenth of
  the observed field. A body of the mapped width needs 5–13 SI; a wider one fits with less. Width ×
  susceptibility is what the data fix, not each of them.

The last point is the lesson for modelling: without a measured susceptibility or a drillhole, the
width of a body is a guess.

### The trap of reversed magnetisation

The example survey contains a block magnetised *against* the field. With susceptibility
limited to positive values the inversion reached the wanted misfit with a model that was
**wrong**: the strongest body, 0.14 SI at 75 m depth, lay at the survey's southern edge, where
there is nothing, and the sphere came out at 44 m instead of 18 m. A good misfit did not
protect from that.

The program therefore compares the depth of the anomaly's lows with what one body gives at
this inclination, and warns if they differ by more than a factor of 3. With the lowest
susceptibility at −1 the three bodies appear: the sphere within 2 m on the map and 5 m too
deep, the dyke along its strike, the block as *negative* susceptibility, 22 m from its
centre and about 20 m too deep.

The check has limits. Over six shapes and eight inclinations it raised no false alarm, and
found 38 of 42 reversed cases away from 30° inclination. At about 30° it found none: an
induced and a reversed anomaly look alike there.

### How to check a result

1. **Look at the misfit grid.** It must look like noise. A leftover anomaly is something the
   model cannot explain.
2. **Measure the data error** (see above), then repeat the inversion with half and twice that error,
   another depth, and a lowest susceptibility of −1. Trust only what stays.
3. **Test it on a known case**: make a synthetic grid with a body like the one you found
   (*Synthetic grid*), add noise, and invert that with the same settings.
4. Compare with Euler depths and with a profile model across the same body.

### Common mistakes

- Inverting a grid that still holds a regional field, or anomalies cut off at its edge.
- Inverting derivatives, the analytic signal or the tilt angle. Only the total-field anomaly
  works (or RTP data, with inclination 90° entered as the main field).
- Forgetting the sensor height: an error there goes straight into the depth.
- Assumptions that may not hold: flat ground, one sensor height, no self-demagnetisation.
