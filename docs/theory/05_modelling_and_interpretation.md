# 5. Forward modelling and interpretation aids

Code: `modelling/dipole.py`, `prism.py`, `bodies.py`, `synthetic.py`;
`interpretation/euler.py`, `edges.py`.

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
