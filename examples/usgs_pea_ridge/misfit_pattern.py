"""How a misfit map shows that the data error was set too large (synthetic, no download needed).

Usage:  python misfit_pattern.py        # about 1 minute

Three line surveys over two buried spheres are computed, given noise, and gridded. The
grid's true error is known here. Each grid is inverted with 0.5, 1, 2, 4 and 8 times that
error, and the correlation between neighbouring cells of the misfit is printed. The limit
in the program (MISFIT_PATTERN) was chosen from this table.
"""

import warnings

import numpy as np
from scipy.interpolate import griddata

from magsurvey.core.operations import run_operation
from magsurvey.modelling.bodies import InducingField, Magnetization, Sphere
from magsurvey.modelling.inversion3d import MISFIT_PATTERN, neighbour_correlation
from magsurvey.modelling.synthetic import SurveyLayout, synthetic_survey

warnings.simplefilter("ignore")
CASES = [  # inclination, declination, depth of the top, susceptibility, noise of the readings (nT)
    (66.0, 0.0, 300.0, 0.3, 2.0), (55.0, 5.0, 200.0, 0.1, 1.0), (-30.0, 10.0, 350.0, 0.6, 5.0)]
HEIGHT = 80.0

for case, (inc, dec, top, chi, noise) in enumerate(CASES):
    main = InducingField(50000.0, inc, dec)
    bodies = [Sphere(east=2000, north=2000, depth=top + 120, radius=120, magnetization=Magnetization(chi)),
              Sphere(east=2800, north=1300, depth=top + 200, radius=100, magnetization=Magnetization(0.1))]
    lines = SurveyLayout(0, 4000, 0, 4000, line_spacing=200, station_spacing=20, line_direction="NS", height=HEIGHT)
    clean = synthetic_survey(bodies, lines, main)
    col = clean.column_name("field")
    noisy = clean.data[col] + np.random.default_rng(case).normal(0, noise, clean.n_records)
    survey = clean.derive(data=clean.data.assign(**{col: noisy}), name="survey", provenance=clean.meta.provenance)
    grid = run_operation("gridding.grid", {"survey": survey}, {"cell_size": 50.0, "blank_distance": 400.0}).output

    nodes = SurveyLayout(0, 4000, 0, 4000, line_spacing=50, station_spacing=50, line_direction="NS", height=HEIGHT)
    truth = synthetic_survey(bodies, nodes, main)
    exact = griddata(truth.xy(), truth.field_values(), grid.mesh(), method="nearest")
    error = float(np.sqrt(np.nanmean((grid.values - exact) ** 2)))
    print(f"\nInclination {inc:g}, sphere's top at {top:g} m and centre at {top + 120:g} m; true error of the grid {error:.2f} nT")
    print(f"{'data error':>12s} {'correlation':>12s} {'':10s} {'strongest cell':>15s} {'half-maximum from':>18s}")
    for factor in (0.5, 1, 2, 4, 8):
        r = run_operation("modelling.invert_susceptibility", {"grid": grid}, {
            "field_intensity": 50000.0, "field_inclination": inc, "field_declination": dec, "height": HEIGHT,
            "noise": factor * error})
        v = r.output
        c = neighbour_correlation(r.outputs[2].values)
        first = np.nonzero((v.values >= 0.5 * v.values.max()).any((1, 2)))[0][0]
        print(f"{factor:>8g} x   {c:12.2f} {'warned' if c > MISFIT_PATTERN else '':10s} {v.layer_depths[v.strongest()[0]]:13.0f} m "
              f"{v.depth_edges[first]:16.0f} m", flush=True)
