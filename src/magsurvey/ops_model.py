"""Operations that model the ground: polygonal bodies under a profile, and the 3-D
susceptibility inversion. Registered together with :mod:`magsurvey.ops`."""

from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd

from magsurvey.core.dataset import (
    ColumnRoles, DatasetMeta, FieldKind, GridDataset, SurveyDataset, VolumeDataset,
)
from magsurvey.core.errors import Cancelled, MetadataError, ParameterError, PreconditionError
from magsurvey.core.operations import InputSlot, OperationOutput, Param, operation

NON_UNIQUE = ("Infinitely many distributions of magnetisation explain the same readings. This model is one that does; "
              "a good fit shows that it is possible, not that it is right. Check it against geology, boreholes or "
              "measured susceptibilities.")

#: The main field has no default here: with the wrong direction the model is wrong, and nothing would show it.
MAIN_FIELD_PARAMS = (
    Param("field_intensity", "float", None, minimum=1000.0, maximum=80000.0, unit="nT",
          help="Strength of the main field at the survey (run 'IGRF field parameters')."),
    Param("field_inclination", "float", None, minimum=-90.0, maximum=90.0, unit="deg",
          help="Inclination of the main field, positive down."),
    Param("field_declination", "float", None, minimum=-180.0, maximum=360.0, unit="deg",
          help="Declination of the main field, degrees east of north."),
)


def _check_anomaly(ds, ctx, what: str) -> None:
    if ds.meta.field_unit != "nT":
        raise PreconditionError(f"{what} needs a total-field anomaly in nT; '{ds.name}' is in "
                                f"'{ds.meta.field_unit or 'no unit'}'.")
    kind = ds.meta.field_kind
    if kind is FieldKind.TOTAL_FIELD:
        raise PreconditionError(f"'{ds.name}' still contains the main field. Remove it first (IGRF removal, or a "
                                "regional trend over a small area): otherwise it would be modelled as rock.")
    if kind is FieldKind.DERIVED:
        ctx.warn(f"'{ds.name}' is a derived quantity. Only anomalies reduced to the pole can be modelled like this, "
                 "with inclination 90° entered as the main field; derivatives and other transforms cannot.")
    elif kind is FieldKind.UNKNOWN:
        ctx.warn("The kind of these values has not been declared; they are taken as a total-field anomaly in nT.")


def _metric(ds, ctx) -> str:
    from magsurvey.ops import _len_unit, _require_cartesian

    _require_cartesian(ds, ctx)
    return _len_unit(ds.meta)


# =========================================================================================
# Profile
# =========================================================================================


def profile_of(survey: SurveyDataset, line: str | None = None):
    """(straight profile, line name) of one line of a survey, or of a survey that is one line."""
    from magsurvey.modelling.profile_model import straight_profile
    from magsurvey.qc.lines import line_groups

    x, y = survey.xy()
    f = survey.field_values()
    # a drawn profile, or a saved model, keeps the direction that its section has
    drawn = bool(survey.meta.provenance
                 and survey.meta.provenance.operation in ("analysis.profile", "modelling.profile_model"))
    if not survey.has("line"):
        return straight_profile(x, y, f, keep_direction=drawn), ""
    groups = {str(k): v for k, v in line_groups(survey.line_ids()).items()}
    if not line:
        if len(groups) != 1:
            names = ", ".join(list(groups)[:12])
            more = ", …" if len(groups) > 12 else ""
            raise ParameterError(f"Choose a line: '{survey.name}' has {len(groups)} ({names}{more}).")
        line = next(iter(groups))
    if str(line) not in groups:
        raise ParameterError(f"'{survey.name}' has no line '{line}'.")
    rows = groups[str(line)]
    return straight_profile(x[rows], y[rows], f[rows], rows=rows, keep_direction=drawn), str(line)


def sensor_heights(survey: SurveyDataset, rows, height: float, column: str | None, datum: float | None):
    """(height above the datum of each reading, elevation of the datum or None)."""
    if not column:
        return np.full(len(rows), float(height)), None
    if column not in survey.data.columns:
        raise ParameterError(f"'{survey.name}' has no column '{column}'.")
    z = pd.to_numeric(survey.data[column], errors="coerce").to_numpy(float)[rows]
    ok = np.isfinite(z)
    if not ok.any():
        raise ParameterError(f"Column '{column}' holds no elevations on this profile.")
    if not ok.all():
        z = np.interp(np.arange(z.size), np.nonzero(ok)[0], z[ok])
    zero = float(np.min(z)) - float(height) if datum is None else float(datum)
    return z - zero, zero


@operation("modelling.profile_model", title="Profile model (2-D and 2¾-D bodies)", category="Modelling",
           inputs=(InputSlot("survey", "survey", "Survey line or extracted profile"),), params=(
    Param("line", "str", "", help="Line to model (empty if the dataset is a single profile)."),
    Param("model", "text", "", help='Bodies as JSON: {"bodies": [{"name": "dyke", "vertices": [[distance, depth], …], '
                                    '"susceptibility": 0.02}]}. Empty = one plain body under the strongest anomaly.'),
) + MAIN_FIELD_PARAMS + (
    Param("height", "float", None, unit="m", help="Height of the sensor above depth zero. With an elevation column: "
                                                  "of its lowest reading, unless the datum is given."),
    Param("elevation_column", "column", None, allow_none=True, help="Column with the sensor's elevation, if it varies."),
    Param("datum_elevation", "float", None, allow_none=True, unit="m", advanced=True,
          help="Elevation of depth zero (empty = 'height' below the lowest reading)."),
    Param("fit", "choice", "susceptibility", choices=("none", "susceptibility", "position", "shape"),
          help="none: calculate only. susceptibility: shapes held. position: bodies may also move. shape: every "
               "vertex may move, held near the start."),
    Param("fit_regional", "bool", True, help="Fit a constant and a slope together with the bodies."),
    Param("noise", "float", None, allow_none=True, minimum=0.0, unit="nT",
          help="Standard deviation of the readings (empty = 2 % of the anomaly's range). Used by the shape fit."),
    Param("max_susceptibility", "float", 1.0, minimum=1e-6, maximum=20.0, unit="SI", advanced=True),
    Param("min_depth", "float", 0.0, advanced=True, unit="m", help="No body may rise above this depth."),
    Param("damping", "float", 1.0, minimum=0.0, maximum=1000.0, advanced=True,
          help="Shape fit: how strongly the vertices are held near the start."),
), references=("TalwaniHeirtzler1964", "Blakely1995"),
    description="""
Calculates the anomaly of polygonal bodies drawn in a vertical section, compares it with
the readings of one line, and can fit the bodies' susceptibility, position or shape.
Bodies may have a limited length along strike (2¾-D), an oblique strike and remanent
magnetisation. The output holds the readings with the calculated anomaly, the regional,
the misfit and each body's part; the model is stored with it.
""")
def _profile_model(*, ctx, survey, line, model, field_intensity, field_inclination, field_declination, height,
                   elevation_column, datum_elevation, fit, fit_regional, noise, max_susceptibility, min_depth, damping):
    from magsurvey.modelling.bodies import InducingField
    from magsurvey.modelling.profile_model import SectionModel, fit_model, rms, starting_body

    _check_anomaly(survey, ctx, "Profile modelling")
    if not (survey.has("x") and survey.has("y")):
        raise MetadataError("Profile modelling needs projected positions (x and y).")
    unit = _metric(survey, ctx)
    p, line_name = profile_of(survey, line)
    off = float(np.abs(p.offset).max())
    if off > 0.1 * p.length:
        ctx.warn(f"The line is not straight: readings lie up to {off:.4g} {unit} from the best straight line "
                 f"({p.length:.4g} {unit} long). The section shows the straight line.")
    up, zero = sensor_heights(survey, p.rows, height, elevation_column, datum_elevation)
    inducing = InducingField(field_intensity, field_inclination, field_declination)
    if model.strip():
        try:
            data = json.loads(model)
        except json.JSONDecodeError as exc:
            raise ParameterError(f"The model is not valid JSON: {exc}") from exc
        sec = SectionModel.from_dict(data, inducing, p.azimuth)
    else:
        sec = SectionModel((starting_body(p.distance, p.observed, up),), inducing, p.azimuth)
        ctx.warn("No model was given: the calculation started from one plain body under the strongest anomaly. "
                 "That shape is a guess, not a result.")
    if not sec.bodies:
        raise ParameterError("The model has no bodies.")
    result = None
    try:
        if fit != "none":
            s = slice(None, None, max(1, p.distance.size // 2000))
            result = fit_model(sec, p.distance[s], p.observed[s], up[s], offset=p.offset[s], mode=fit, noise=noise,
                               fit_regional=fit_regional, susceptibility_range=(0.0, max_susceptibility),
                               min_depth=min_depth, damping=damping, callback=lambda _m: ctx.cancelled())
            sec = result.model
            if not result.converged:
                ctx.warn("The fit stopped before it settled; run it again from the result, or simplify the model.")
        parts = sec.contributions(p.distance, up, p.offset)
    except ValueError as exc:
        raise ParameterError(f"{exc} Lower the body or check the sensor height.") from exc
    regional = sec.regional_values(p.distance)
    calc = regional + sum(parts)
    misfit = p.observed - calc
    df = pd.DataFrame({"x": p.x, "y": p.y, "distance": p.distance, "sensor_height": up, "observed": p.observed,
                       "calculated": calc, "regional": regional, "misfit": misfit})
    if line_name:
        df.insert(0, "line", line_name)
    for b, c in zip(sec.bodies, parts):
        df[f"from {b.name}"] = c
    strong = [b.name for b in sec.bodies if b.magnetization.susceptibility > 0.1]
    if strong:
        ctx.warn(f"Susceptibility above 0.1 SI ({', '.join(strong)}): the bodies' own field weakens their magnetisation, "
                 "which this calculation neglects. The true susceptibility is higher.")
    if result is not None and result.at_limit:
        ctx.warn(f"Susceptibility ended on its limit for {', '.join(result.at_limit)}: the shape, position or "
                 "magnetisation direction of that body does not suit the readings.")
    if result is not None and result.trade_offs:
        ctx.warn("These were fitted but can hardly be told apart by the readings: " + "; ".join(result.trade_offs) + ".")
    amplitude, left = float(np.ptp(p.observed)), rms(misfit)
    if left > (2.0 * noise if noise else 0.1 * amplitude):
        size = f"{left / noise:.3g} times the data error of {noise:g} nT" if noise else f"{100 * left / amplitude:.0f} % of " \
                                                                                        "the anomaly's range"
        ctx.warn(f"The model does not explain the readings: the misfit is {left:.3g} nT, {size}. See where it is left on "
                 "the section before you use this model's depth or susceptibility.")
    ctx.warn(NON_UNIQUE)
    report = {"line": line_name, "readings": int(p.distance.size), "profile_length": p.length,
              "profile_azimuth_deg": round(p.azimuth, 2), "fit": fit, "rms_misfit_nT": left,
              "rms_misfit_percent_of_range": 100 * left / amplitude if amplitude else math.nan,
              "regional_nT": sec.regional[0], "regional_slope_nT_per_km": 1000 * sec.regional[1]}
    if result is not None:
        report.update(rms_before_fit_nT=result.rms_before, iterations=result.iterations,
                      standard_deviations=result.uncertainty)
    rows = [{"body": b.name, "susceptibility_SI": b.magnetization.susceptibility,
             "Koenigsberger_ratio": b.magnetization.koenigsberger(inducing) if b.magnetization.remanent_intensity else 0.0,
             "top_depth": b.top_depth, "bottom_depth": b.bottom_depth, "centre_distance": b.centroid[0],
             "centre_depth": b.centroid[1], "area": b.area} for b in sec.bodies]
    stored = {**sec.to_dict(), "azimuth": p.azimuth, "field": [field_intensity, field_inclination, field_declination],
              "height": height, "elevation_column": elevation_column, "datum_elevation": zero, "line": line_name}
    out = SurveyDataset(df, ColumnRoles(x="x", y="y", field="observed", line="line" if line_name else None), DatasetMeta(
        name=f"{survey.name} | model" + (f" {line_name}" if line_name else ""), field_kind=survey.meta.field_kind,
        field_unit="nT", quantity=f"{survey.meta.quantity or 'anomaly'}, with a profile model", crs=survey.meta.crs,
        xy_unit=survey.meta.xy_unit, is_synthetic=survey.meta.is_synthetic, corrections=survey.meta.corrections,
        provenance=ctx.provenance, description="Readings of one line with the anomaly calculated from bodies in a section.",
        extra={"section_model": stored}))
    return OperationOutput([out], report=report, tables={"bodies": pd.DataFrame(rows)})


# =========================================================================================
# 3-D inversion
# =========================================================================================

#: With no cell size given, the grid is averaged to at most this many cells along its longer side.
AUTO_CELLS = 80
BACKGROUNDS = ("edge_level", "none", "fit_constant", "fit_plane")


def block_average(grid: GridDataset, n: int) -> tuple[np.ndarray, float, float, float, float]:
    """Means of n x n nodes (at least half of them valid): (values, x0, y0, dx, dy)."""
    if n == 1:
        return np.array(grid.values), grid.x0, grid.y0, grid.dx, grid.dy
    ny, nx = grid.ny // n, grid.nx // n
    v = grid.values[:ny * n, :nx * n].reshape(ny, n, nx, n)
    ok = np.isfinite(v)
    count = ok.sum((1, 3))
    out = np.full((ny, nx), np.nan)
    good = count >= n * n / 2
    out[good] = np.where(ok, v, 0.0).sum((1, 3))[good] / count[good]
    shift = (n - 1) / 2
    return out, grid.x0 + shift * grid.dx, grid.y0 + shift * grid.dy, n * grid.dx, n * grid.dy


def _depth_of_lows(d: np.ndarray, op, noise: float) -> tuple[float, float]:
    """How deep the anomaly's lows are compared with its highs: in the data, and for one
    cell in the middle of the model magnetised along the main field.

    Limited to 0.15–3, because the shape of the body matters more than its magnetisation
    beyond that. For spheres, plates and dykes of several strikes at inclinations from 90° to
    -60°, the two numbers then differ by less than a factor of 3 if the magnetisation is
    induced, and by more in most cases if it is reversed. At about 30° the two cannot be told
    apart: an induced and a reversed anomaly have the same proportions there."""
    def ratio(v, err):
        tiny = 1e-3 * float(np.nanmax(np.abs(v)))
        return min(max(float(max(-np.nanmin(v) - 3 * err, tiny) / max(np.nanmax(v) - 3 * err, tiny)), 0.15), 3.0)

    nz, ny, nx = op.model_shape
    one = np.zeros(op.model_shape)
    one[nz // 2, ny // 2, nx // 2] = 1.0
    return ratio(d, noise), ratio(op.forward(one), 0.0)


@operation("modelling.invert_susceptibility", title="3-D susceptibility inversion", category="Modelling",
           inputs=(InputSlot("grid", "grid", "Total-field anomaly grid"),), params=MAIN_FIELD_PARAMS + (
    Param("height", "float", None, unit="m", minimum=0.0, help="Height of the sensor above the ground."),
    Param("noise", "float", None, allow_none=True, minimum=0.0, unit="nT",
          help="Error of the grid values (standard deviation), e.g. 1 nT for a careful ground survey. It decides how much "
               "detail the model gets and how deep it lies. Empty = 2 % of the anomaly's range."),
    Param("depth", "float", None, allow_none=True, minimum=0.0, unit="m",
          help="Depth of the model's base (empty = half of the grid's shorter side)."),
    Param("cell_size", "float", None, allow_none=True, minimum=0.0, unit="m",
          help=f"Horizontal cell size: a multiple of the grid's cell (empty = the grid's own cell, or larger so that "
               f"the longer side has at most {AUTO_CELLS} cells)."),
    Param("background", "choice", "edge_level", choices=BACKGROUNDS, label="Zero level",
          help="What to take as 'no source'. edge level: the median value along the grid's edges. none: the values "
               "as they are. Fitted with the model: puts too much magnetisation too deep."),
    Param("max_susceptibility", "float", 1.0, minimum=1e-6, maximum=20.0, unit="SI", help="Upper limit."),
    Param("min_susceptibility", "float", 0.0, minimum=-20.0, maximum=0.0, unit="SI",
          help="Lower limit. 0: rock magnetised along the main field only. Below 0 (e.g. -1): rock magnetised against "
               "the field (reversed remanence) is possible too and shows as negative."),
    Param("first_layer", "float", None, allow_none=True, minimum=0.0, unit="m", advanced=True,
          help="Thickness of the top layer (empty = half a cell). Layers grow by 10 % downwards."),
    Param("smoothness", "float", 2.0, minimum=0.0, maximum=50.0, advanced=True,
          help="Length over which neighbouring cells are kept alike, in cells."),
    Param("depth_weighting", "float", 3.0, minimum=0.0, maximum=4.0, advanced=True,
          help="Exponent of the depth weighting (3 for magnetic data). 0 puts everything at the surface."),
    Param("target_misfit", "float", 1.0, minimum=0.05, maximum=20.0, advanced=True,
          help="Wanted misfit: the mean of (misfit / noise)². 1 fits the data as well as their errors allow."),
    Param("padding_cells", "int", 3, minimum=0, maximum=50, advanced=True,
          help="Cells added around the grid for sources just outside it."),
    Param("magnetization_inclination", "float", None, allow_none=True, minimum=-90.0, maximum=90.0, unit="deg", advanced=True,
          help="Direction of the magnetisation if it is not the main field's (strong remanence). Give both angles."),
    Param("magnetization_declination", "float", None, allow_none=True, minimum=-180.0, maximum=360.0, unit="deg",
          advanced=True),
), references=("LiOldenburg1996", "MoreToraldo1991", "Bhattacharyya1964"),
    description="""
Finds the susceptibility of rectangular cells under the grid that explains the anomaly
within its error and is otherwise as smooth and simple as possible (Li & Oldenburg, 1996:
depth weighting, smoothness, limits). Gives the 3-D model, the anomaly it predicts and
the misfit. Assumes flat ground, one sensor height and induced magnetisation.
""")
def _invert(*, ctx, grid, field_intensity, field_inclination, field_declination, height, noise, depth, cell_size,
            background, max_susceptibility, min_susceptibility, first_layer, smoothness, depth_weighting, target_misfit, padding_cells,
            magnetization_inclination, magnetization_declination):
    from magsurvey.modelling.bodies import InducingField
    from magsurvey.modelling.inversion3d import (
        MAX_CELLS, MISFIT_PATTERN, ForwardOperator, edge_level, invert, layer_edges, neighbour_correlation,
    )

    _check_anomaly(grid, ctx, "The inversion")
    unit = _metric(grid, ctx)
    if (magnetization_inclination is None) != (magnetization_declination is None):
        raise ParameterError("Give both the inclination and the declination of the magnetisation, or neither.")
    if height <= 0:
        raise ParameterError("The sensor height must be above 0.")
    cell = max(grid.dx, grid.dy)
    longest = max(grid.nx * grid.dx, grid.ny * grid.dy)
    n = max(1, math.ceil(longest / cell / AUTO_CELLS - 1e-9)) if not cell_size else max(1, round(cell_size / cell))
    d, x0, y0, dx, dy = block_average(grid, n)
    if min(d.shape) < 4:
        raise ParameterError(f"Only {d.shape[1]} x {d.shape[0]} cells of {dx:g} {unit} fit the grid; use smaller cells.")
    if cell_size and abs(n * cell - cell_size) > 1e-6 * cell:
        ctx.warn(f"Cells must be a whole number of grid cells: {n * cell:g} {unit} was used instead of {cell_size:g} {unit}.")
    if n > 1:
        ctx.warn(f"The grid was averaged over {n} x {n} nodes to cells of {dx:g} x {dy:g} {unit}. Anomalies narrower "
                 "than about two such cells are not modelled.")
    if height < 0.25 * max(dx, dy):
        ctx.warn(f"The cells ({max(dx, dy):g} {unit}) are much larger than the sensor height ({height:g} {unit}): sources "
                 "near the surface cannot be modelled properly. Continue the grid upward by about one cell first and add "
                 "that to the height, or use smaller cells.")
    shorter = min(d.shape[1] * dx, d.shape[0] * dy)
    depth = depth or 0.5 * shorter
    if depth > shorter:
        ctx.warn(f"The model reaches {depth:g} {unit}, deeper than the grid is wide ({shorter:g} {unit}): the data say "
                 "little about its lower part.")
    edges = layer_edges(0.0, first_layer or min(0.5 * max(dx, dy), 0.2 * depth), depth)
    pad = int(padding_cells)
    cells = (edges.size - 1) * (d.shape[0] + 2 * pad) * (d.shape[1] + 2 * pad)
    if cells > MAX_CELLS:
        raise ParameterError(f"The model would have {cells:,} cells (limit {MAX_CELLS:,}). Use a larger cell size.")
    level = edge_level(d) if background == "edge_level" else 0.0
    amplitude = float(np.nanmax(d) - np.nanmin(d))
    if not noise:
        noise = 0.02 * amplitude
        ctx.warn(f"No data error was given: {noise:.3g} nT (2 % of the anomaly's range) was assumed. Give the "
                 "real error if you know it: with too large a value the model gets blurred and too deep, with too small a "
                 "one noise becomes structure.")
    if background == "none" and abs(edge_level(d)) > max(3 * noise, 0.05 * amplitude):
        ctx.warn(f"The values along the grid's edges are about {edge_level(d):.4g} nT, not zero. A leftover level or "
                 "regional field is turned into susceptibility: remove it first or use the edge level.")
    if background.startswith("fit"):
        ctx.warn("Fitting the zero level together with the model puts too much magnetisation too deep (a wide flat "
                 "layer looks like a constant). Use it to see how much the model depends on the level, not as a result.")
    inducing = InducingField(field_intensity, field_inclination, field_declination)
    ctx.progress(0.02, "field of one cell in every layer")
    op = ForwardOperator(d.shape, dx, dy, edges, height, inducing, pad=(pad, pad), magnetization=(
        None if magnetization_inclination is None else (magnetization_inclination, magnetization_declination)))

    if min_susceptibility == 0 and magnetization_inclination is None:
        low, usual = _depth_of_lows(d - level, op, noise)
        if abs(math.log(low / usual)) > math.log(3.0):
            ctx.warn(f"The anomaly's lows are {100 * low:.0f} % of its highs; one body magnetised along the main field gives "
                     f"about {100 * usual:.0f} % here. Either some rock is magnetised in another direction (remanence), or a "
                     "regional field or a wrong zero level remains. With susceptibility above 0 only, such an anomaly "
                     "can be fitted by a wrong model. Compare with a run whose lowest susceptibility is -1.")

    def stop():
        if ctx.cancelled():
            raise Cancelled

    res = invert(d - level, op, noise=noise, upper=max_susceptibility, lower=min_susceptibility, depth_exponent=depth_weighting,
                 trend={"fit_constant": "constant", "fit_plane": "plane"}.get(background, "none"), target=target_misfit,
                 smoothness=(smoothness * dx, smoothness * dy, smoothness * float(np.diff(edges).mean())), cancel=stop,
                 progress=lambda i, c: ctx.progress(min(0.05 + 0.11 * i, 0.97), f"round {i}, misfit {c:.2f}"))
    if not res.reached_target:
        ctx.warn(f"The wanted misfit was not reached ({res.chi2 / res.n_data:.2f} instead of {target_misfit:g}). Part of "
                 "the anomaly cannot come from induced magnetisation under this grid: look at the misfit map. Usual "
                 "reasons: a wrong zero level, remanent magnetisation, sources outside the grid, or too small a data error.")
    top = float(np.abs(res.model).max())
    if res.model.max() >= 0.999 * max_susceptibility or 0 > 0.999 * min_susceptibility >= res.model.min():
        ctx.warn(f"Cells reach a limit of the susceptibility ({min_susceptibility:g} to {max_susceptibility:g} SI).")
    sizes = np.abs(res.model).max((1, 2))
    if top > 0 and sizes[-2:].max() > 0.9 * top:
        ctx.warn("The strongest cells lie at the model's base: the data ask for something deep. Either a body goes on below "
                 "it (try a larger depth), or a regional field, a wrong zero level or remanent magnetisation was left in. "
                 "Settle that before you interpret the model.")
    if res.padding_max > 0.5 * top > 0:
        ctx.warn("Strong cells lie outside the grid, in the padding: anomalies are cut off at the edge. Invert a larger "
                 "area, or do not interpret the model near the edges.")
    pred = np.where(np.isfinite(d), res.predicted + level, np.nan)
    pattern = neighbour_correlation(d - pred)
    if res.reached_target and top > 0 and pattern > MISFIT_PATTERN:
        ctx.warn(f"The misfit still has a pattern: neighbouring cells agree (correlation {pattern:.2f}; with the right "
                 f"data error it is below about {MISFIT_PATTERN:g}). Part of the anomaly was left in the misfit, so a data "
                 f"error of {noise:.3g} nT is probably too large and the model too blurred and too deep. Try half of it. "
                 "If the survey has tie lines, measure the error: grid without them, then use 'Sample grid at survey "
                 "points'.")
    if top > 0.1:
        ctx.warn("Susceptibility above 0.1 SI: self-demagnetisation is neglected, so the true value is higher.")
    ctx.warn("The model is blurred: its edges are smoother than in the ground. Positions on the map are its most "
             "reliable part and depths are approximate. Neither the amount of magnetisation nor the susceptibility of a "
             "body is determined: deep bodies come out much too weak. " + NON_UNIQUE)
    common = dict(crs=grid.meta.crs, xy_unit=grid.meta.xy_unit, is_synthetic=grid.meta.is_synthetic,
                  corrections=grid.meta.corrections, provenance=ctx.provenance)
    vol = VolumeDataset(res.model, x0, y0, dx, dy, edges, DatasetMeta(
        name=f"{grid.name} | susceptibility model", field_kind=FieldKind.MODEL, field_unit="SI",
        quantity="magnetic susceptibility", extra={"sensor_height": height, "data_error_nT": float(noise)}, **common))
    predicted = GridDataset(pred, x0, y0, dx, dy, DatasetMeta(
        name=f"{grid.name} | predicted by the model", field_kind=grid.meta.field_kind, field_unit="nT",
        quantity="anomaly predicted by the susceptibility model", **common))
    misfit = GridDataset(d - pred, x0, y0, dx, dy, DatasetMeta(
        name=f"{grid.name} | model misfit", field_kind=FieldKind.DERIVED, field_unit="nT",
        quantity="misfit: observed minus predicted", **common))
    k, i, j = vol.strongest()
    report = {"cells": int(res.model.size), "layers": int(edges.size - 1), "cell_size": [dx, dy],
              "model_depth": float(edges[-1]), "data_error_nT": float(noise), "zero_level_nT": level,
              "rms_misfit_nT": float(np.sqrt(np.nanmean(misfit.values**2))), "misfit_per_datum": res.chi2 / res.n_data,
              "misfit_neighbour_correlation": pattern,
              "target_reached": res.reached_target, "trade_off_beta": res.beta if math.isfinite(res.beta) else None,
              "rounds": len(res.history), "iterations": int(sum(h["iterations"] for h in res.history)),
              "depth_weighting_z0": res.z0, "max_susceptibility_SI": float(res.model.max()),
              "min_susceptibility_SI": float(res.model.min())}
    if top > 0:
        report["strongest_cell"] = {"x": float(vol.x[j]), "y": float(vol.y[i]), "depth": float(vol.layer_depths[k]),
                                    "susceptibility": float(vol.values[k, i, j])}
    else:
        ctx.warn("The anomaly does not exceed the data error: no susceptibility is needed to explain it.")
    return OperationOutput([vol, predicted, misfit], report=report, tables={"rounds": pd.DataFrame(list(res.history))})


@operation("modelling.depth_slice", title="Depth slice of a 3-D model", category="Modelling",
           inputs=(InputSlot("volume", "volume", "3-D model"),), params=(
    Param("depth", "float", None, unit="m", help="Depth below the ground; the layer holding it is taken."),),
    description="One layer of a 3-D model as a grid, to map, contour, compare or export it.")
def _depth_slice(*, ctx, volume, depth):
    lo, hi = float(volume.depth_edges[0]), float(volume.depth_edges[-1])
    if not lo <= depth <= hi:
        raise ParameterError(f"The model reaches from {lo:g} to {hi:g}; {depth:g} is outside it.")
    k = volume.layer_at(depth)
    g = volume.layer(k, provenance=ctx.provenance)
    return OperationOutput([g], report={"layer": k + 1, "depth_top": float(volume.depth_edges[k]),
                                        "depth_bottom": float(volume.depth_edges[k + 1]), **g.stats()})
