"""The processing workflow as the user interface presents it.

Operations are registered by category (``ops.py``). Students, however, think in
terms of the *processing chain*: import → quality control → corrections →
gridding → enhancement → interpretation. This module defines that chain
(:data:`STAGES`), places every registered operation in exactly one stage, and
holds short teaching notes for each operation (:data:`LEARN`): when to use it,
what commonly goes wrong, and how to check the result.

Nothing here runs or changes data; it is guidance only. It has no Qt dependency
so it can be tested and reused (e.g. by documentation generators).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Stage:
    key: str
    number: int
    title: str
    #: Short label for the workflow rail.
    short: str
    #: One line explaining the purpose of the stage.
    purpose: str
    #: (group title, operation names) in the order they are usually used.
    groups: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: Interface actions that are not registry operations (dialogs), e.g. "import_table".
    actions: tuple[str, ...] = ()
    #: Dataset kind most operations of the stage need ("survey", "grid" or "" for none).
    needs: str = ""

    @property
    def operations(self) -> tuple[str, ...]:
        return tuple(op for _, ops in self.groups for op in ops)


STAGES: tuple[Stage, ...] = (
    Stage("import", 1, "Import & declare", "Import",
          "Bring data in and declare what it is: coordinates, units and field kind.",
          (("Declare and convert", ("io.declare_metadata", "io.project_coordinates")),),
          actions=("import_table", "import_grid", "import_iaga2002")),
    Stage("qc", 2, "Quality control", "QC",
          "Flag spikes, gaps, duplicates and bad positions. Flags never delete data.",
          (("Check", ("qc.run_checks", "qc.identify_lines")), ("Edit (explicit)", ("qc.apply_flags",))),
          needs="survey"),
    Stage("correct", 3, "Corrections", "Correct",
          "Remove time variations and the main field, then level the lines.",
          (("Positions", ("corrections.lag",)),
           ("Time variation", ("corrections.diurnal", "corrections.diurnal_column", "corrections.loop_drift")),
           ("Main field", ("corrections.igrf_parameters", "corrections.igrf_removal")),
           ("Levelling", ("corrections.tie_line_levelling",))),
          needs="survey"),
    Stage("grid", 4, "Gridding", "Grid",
          "Interpolate the readings onto a regular grid, then clean line-parallel noise.",
          (("Make a grid", ("gridding.grid", "gridding.from_lattice")),
           ("Advanced interpolation", ("gridding.kriging", "gridding.equivalent_sources")),
           ("Clean the grid", ("corrections.microlevelling",)),
           ("Cut out an area", ("gridding.window",))),
          needs="survey"),
    Stage("enhance", 5, "Enhance", "Enhance",
          "Transforms and filters that make sources easier to see.",
          (("Reduce to pole / equator", ("transforms.reduce_to_pole", "transforms.reduce_to_equator")),
           ("Derivatives", ("transforms.vertical_derivative", "transforms.total_horizontal_derivative",
                            "transforms.derivative_x", "transforms.derivative_y")),
           ("Continuation", ("transforms.upward_continuation", "transforms.downward_continuation")),
           ("Edge enhancement", ("enhancement.analytic_signal", "enhancement.tilt_derivative",
                                 "enhancement.tilt_thd", "enhancement.theta_map")),
           ("Filters", ("filters.lowpass", "filters.highpass", "filters.bandpass", "filters.directional")),
           ("Regional–residual", ("separation.polynomial", "separation.upward_continuation",
                                  "separation.wavelength"))),
          needs="grid"),
    Stage("interpret", 6, "Interpret", "Interpret",
          "Depth estimates, edges, spectra and profiles: aids to interpretation, not answers.",
          (("Sources and depths", ("interpretation.euler", "interpretation.edges", "analysis.power_spectrum")),
           ("Compare and sample", ("analysis.profile", "analysis.sample_grid", "analysis.grid_difference"))),
          needs="grid"),
    Stage("model", 7, "Model", "Model",
          "Draw bodies under a profile, invert a grid for susceptibility, or make synthetic data with a known answer.",
          (("Under a profile", ("modelling.profile_model",)),
           ("Under a grid", ("modelling.invert_susceptibility", "modelling.depth_slice")),
           ("Synthetic data", ("modelling.synthetic_survey", "modelling.synthetic_grid")))),
    Stage("report", 8, "Report & export", "Report",
          "Export datasets and figures, write the processing report, save a replayable recipe.",
          actions=("export_dataset", "report_html", "report_pdf", "export_recipe")),
)

STAGE_BY_KEY = {s.key: s for s in STAGES}

#: Operations that are reached through dialogs rather than the operation panel.
DIALOG_OPERATIONS = {"io.import_table": "import_table", "io.import_grid": "import_grid",
                     "io.import_iaga2002": "import_iaga2002"}

#: Operations that are done by drawing in a view of their own rather than by filling in a form.
EDITOR_OPERATIONS = {"modelling.profile_model": "section_editor"}

#: Titles and one-line descriptions of interface actions (dialogs).
ACTIONS: dict[str, tuple[str, str]] = {
    "import_table": ("Import survey table…", "CSV, TXT, XYZ, ASEG-GDF2 (.dat + .dfn) or Geosoft database (.gdb): column roles "
                                             "are suggested for you."),
    "import_iaga2002": ("Import observatory data (IAGA-2002)…", "A geomagnetic observatory as the base station "
                                                                "(INTERMAGNET, USGS, BGS): UTC times and total field."),
    "import_grid": ("Import grid…", "GeoTIFF, ESRI ASCII, Surfer or Geosoft grid."),
    "export_dataset": ("Export selected dataset…", "CSV, XYZ, GeoPackage, GeoTIFF/ASC/GRD or a figure."),
    "report_html": ("Processing report (HTML)…", "Every step, parameter and warning, with maps."),
    "report_pdf": ("Processing report (PDF)…", "The same report as a PDF."),
    "export_recipe": ("Export processing recipe…", "A replayable JSON record of the processing chain."),
}


def stage_of(operation: str) -> Stage | None:
    """The stage an operation belongs to (import operations belong to 'import')."""
    if operation in DIALOG_OPERATIONS:
        return STAGE_BY_KEY["import"]
    for s in STAGES:
        if operation in s.operations:
            return s
    return None


@dataclass(frozen=True)
class Learn:
    """Short teaching notes shown with each operation."""

    use_when: tuple[str, ...] = ()
    watch_out: tuple[str, ...] = ()
    check: tuple[str, ...] = ()
    #: Field kinds the main input is expected to have (a soft check shown before running).
    expects: tuple[str, ...] = ()
    #: Theory note in docs/theory/.
    theory: str = ""


_ANOM = ("anomaly", "residual", "regional")
_T1 = "01_import_and_qc.md"
_T2 = "02_corrections.md"
_T3 = "03_gridding.md"
_T4 = "04_transforms.md"
_T5 = "05_modelling_and_interpretation.md"

LEARN: dict[str, Learn] = {
    "io.declare_metadata": Learn(
        ("The field kind was declared wrongly at import (e.g. the values are already an anomaly).",
         "The coordinate reference system was not declared, or was wrong."),
        ("Only the declaration changes; no number changes. A wrong CRS moves the data on the Earth, which "
         "also changes the IGRF values computed for it.",),
        ("The passport above the map shows the new field kind and CRS; lon/lat grid lines fall where expected.",),
        theory=_T1),
    "io.project_coordinates": Learn(
        ("Positions are longitude/latitude (degrees): project them to metres before gridding, derivatives or "
         "filters, which need distances in metres.",
         "Several surveys must share one projected CRS."),
        ("'auto_utm' uses the UTM zone of the data centre. Surveys far wider than a zone (6°) are distorted "
         "towards their edges.",),
        ("New x_proj / y_proj columns in metres; the scale bar appears on the map.",),
        theory=_T1),
    "qc.run_checks": Learn(
        ("Always, on the raw survey, before any correction.",),
        ("Flags are suggestions. Where stations are sparse, a sharp real anomaly can look like a spike.",
         "Set the maximum speed for your platform (about 3 m/s walking, about 90 m/s for an aircraft)."),
        ("Inspect flagged records on the Profile tab before editing anything.",
         "Compare the fourth-difference noise estimate per line with your instrument's specification."),
        theory=_T1),
    "qc.identify_lines": Learn(
        ("Track data without line numbers (continuous GPS logging).",),
        ("Heuristic: turns, gaps and short segments can split or merge lines.",),
        ("Step through the lines on the Profile tab; compare the number of lines with the survey plan.",),
        theory=_T1),
    "qc.apply_flags": Learn(
        ("After reviewing the flags, to remove readings you judge to be errors.",),
        ("Edit only flags you have inspected. 'remove_rows' drops records from the new dataset (the parent keeps "
         "them); interpolating across long gaps invents data.",),
        ("Profile tab: compare the edited column with the original field column.",),
        theory=_T1),
    "corrections.diurnal": Learn(
        ("Total-field readings with a base-station magnetometer recording during the survey.",),
        ("Both clocks must refer to the same time (declare the time zones at import): a one-hour error ruins the "
         "correction.",
         "The farther the base is from the survey, the less alike the time variations; near the equatorial "
         "electrojet and in auroral zones they can differ even nearby. For an observatory base the distance is "
         "reported."),
        ("Slow drifts along and between lines should disappear; repeated readings should agree better.",),
        expects=("total_field",), theory=_T2),
    "corrections.diurnal_column": Learn(
        ("The base-station reading is already merged into the survey file, one value per record (columns such as "
         "'bmagf', 'BASEMAG' or 'DIURNAL' in contractor files).",),
        ("Read the file's documentation: some files hold the base READING, others the CORRECTION already "
         "computed; only a reading belongs here.",
         "The merge was done by whoever made the file: you cannot check its time matching here."),
        ("Compare with a corrected channel in the same file, if there is one: the differences should be a constant "
         "(the datum).",),
        expects=("total_field",), theory=_T2),
    "corrections.loop_drift": Learn(
        ("Ground surveys that returned to a base station every so often instead of running a recording base.",),
        ("Only the change BETWEEN visits is known; it is assumed linear. Long loops miss faster variations.",
         "Readings before the first or after the last base visit cannot be corrected.",
         "Mark every base reading with the same identifier in one column (e.g. station = BASE)."),
        ("The loops table: rates of a few nT per hour are usual on quiet days; a loop much larger than the others "
         "deserves a look at the field notes.",
         "Repeated readings at ordinary stations should agree better after correction."),
        expects=("total_field",), theory=_T2),
    "corrections.lag": Learn(
        ("Before gridding moving-platform data (airborne, vehicle, walking magnetometer with GPS), when the "
         "processing delay or the antenna-to-sensor offset is known.",),
        ("A wrong sign doubles the error instead of removing it: a positive lag moves readings back along the line.",
         "Lag in seconds needs reliable times; in metres it needs projected coordinates.",
         "The first readings of each line lose their position (they are flagged, not deleted)."),
        ("Lines flown in opposite directions: the herringbone (zig-zag) pattern over straight contacts should "
         "disappear.",),
        theory=_T2),
    "io.import_iaga2002": Learn(
        ("You have no base station of your own, or want an independent check on it, and an observatory is "
         "reasonably near the survey.",),
        ("Times are read as UTC (the INTERMAGNET convention); the survey times must also be in UTC or a declared "
         "zone.",
         "Variation data have no baselines: fine for the scalar F, not for F computed from X, Y, Z.",
         "The farther the observatory, the less its variation resembles the variation over the survey."),
        ("The time span must cover the whole survey, with no gaps.",
         "Plot the observatory F: a storm (hundreds of nT) makes diurnal correction unreliable everywhere."),
        theory=_T1),
    "corrections.igrf_parameters": Learn(
        ("Before reduction to the pole or equator: it gives the main-field inclination I and declination D.",),
        ("I and D change with time (secular variation): use the survey date, not today's.",),
        ("Check one point against an online IGRF calculator (NOAA or BGS).",),
        theory=_T2),
    "corrections.igrf_removal": Learn(
        ("Absolute total-field readings (about 22 000–67 000 nT) that must become a total-field anomaly.",),
        ("Refused for data that are already anomalies, e.g. NGSA 'residual magnetic intensity'.",
         "Heights matter: the main field changes by roughly 3F/R, i.e. 10–30 nT per km of height."),
        ("The anomaly should vary by tens to hundreds of nT, not thousands. A remaining regional slope suggests "
         "wrong dates or positions.",),
        expects=("total_field",), theory=_T2),
    "corrections.tie_line_levelling": Learn(
        ("Line surveys flown or walked with tie lines crossing the traverse lines.",),
        ("Needs line numbers and tie lines (a line-type column, or tie lines identified by direction).",
         "The default, network_robust, corrects errors on the ties too. Hold the ties fixed only if they are "
         "known to be right: otherwise every error on a tie goes into the lines that cross it.",
         "It removes level differences only; the absolute level cannot be recovered."),
        ("The RMS crossover misfit should drop strongly; look for outliers in the per-line corrections.",),
        theory=_T2),
    "gridding.grid": Learn(
        ("Line or scattered readings that must become a regular grid for maps and transforms.",),
        ("Cell size: about 1/4–1/5 of the line spacing. Smaller cells add no information across the lines.",
         "Correct the readings (diurnal, IGRF, levelling) before gridding, not after."),
        ("Show the data points on the map and look for bull's-eyes or stripes between lines.",),
        theory=_T3),
    "gridding.from_lattice": Learn(
        ("Gridded products delivered as X, Y, Z points (e.g. NGSA sheets, EMAG2 extracts).",),
        ("Refused if the points are not on a regular lattice. A lattice in degrees gives a grid in degrees, and "
         "transforms need metres: project the points and use 'Grid survey data' instead.",),
        ("Every node equals an input value; there is no smoothing.",),
        theory=_T3),
    "gridding.window": Learn(
        ("Invert, filter or map one target of a large survey. A 3-D inversion of a whole survey is slow and spends "
         "its cells on ground you are not asking about.",),
        ("Leave a margin: the window should be several times wider than the depth you expect, and should show the "
         "field returning to its background level on all sides.",
         "Reduce to the pole, take derivatives and continue upward before cutting: these transforms are least "
         "reliable near an edge, and cutting makes new edges.",
         "The regional field inside a small window is close to a plane. It is still there: cutting does not remove it."),
        ("Nothing is interpolated: each node has the same value as in the full grid.",),
        theory=_T3),
    "gridding.kriging": Learn(
        ("Irregularly spaced readings (ground stations, compilations), or when you need to know how well each "
         "part of the grid is constrained: it also produces a standard-deviation grid.",),
        ("The standard deviation comes from the fitted variogram, not from the values: it is only as good as "
         "the model. Check the cross-validation: standardised errors should have a standard deviation near 1.",
         "A variogram that keeps rising (no sill) means a regional trend; consider removing it first.",
         "For dense line data, minimum curvature is the usual choice and much faster."),
        ("Open the standard-deviation grid: it should be low on the lines and rise between them and in gaps. "
         "Compare the grid with one made by minimum curvature (Analysis → Difference of two grids).",),
        expects=_ANOM + ("total_field",), theory=_T3),
    "gridding.equivalent_sources": Learn(
        ("Readings taken at different heights (drape flying, ground surveys over topography), or a grid wanted "
         "at a chosen height: the sources put every reading on one level.",),
        ("Needs a total-field anomaly (main field removed) and the elevation column, in the same vertical "
         "reference and unit as the coordinates.",
         "A grid height below the lowest reading is downward continuation and amplifies noise.",
         "Large surveys use a coarser source spacing, which smooths the shortest wavelengths."),
        ("The misfit at the observations should be about the noise level. Compare with a minimum-curvature grid "
         "of the same data: differences show where the heights mattered.",),
        expects=_ANOM, theory=_T3),
    "corrections.microlevelling": Learn(
        ("Gridded line data that still show stripes parallel to the lines after tie-line levelling.",),
        ("It cannot tell level errors from real geology elongated along the lines.",
         "Give the true line direction and spacing."),
        ("Inspect the removed-noise grid: it should show line-parallel stripes only, no geological shapes.",),
        theory=_T2),
    "transforms.reduce_to_pole": Learn(
        ("Mid and high magnetic latitudes (|I| above about 15–20°): anomalies move over their sources and become "
         "symmetric.",),
        ("Unstable at low latitude (|I| below about 15°): use reduction to the equator or the analytic signal.",
         "Assumes induced magnetisation unless you give a remanent direction."),
        ("Compact bodies become single, centred highs. Strong stripes along the declination mean instability.",),
        expects=_ANOM, theory=_T4),
    "transforms.reduce_to_equator": Learn(
        ("Low magnetic latitudes (|I| below about 15°), such as most of Nigeria.",),
        ("At the equator, induced anomalies of compact bodies are lows flanked by weaker highs: a low is not "
         "'non-magnetic'.",
         "Bodies striking along the magnetic meridian give weak anomalies at low latitude, and RTE cannot "
         "restore them."),
        ("Compare with the analytic signal, which does not depend on the magnetisation direction.",),
        expects=_ANOM, theory=_T4),
    "transforms.vertical_derivative": Learn(
        ("Sharpen anomalies and separate neighbouring sources; the first vertical derivative is a standard map.",),
        ("Amplifies noise and gridding stripes (operator |k|ⁿ); upward-continue or low-pass noisy grids first. "
         "The second derivative is much noisier.",),
        ("Features should sharpen, not turn into noise patterns: compare with the input.",),
        theory=_T4),
    "transforms.total_horizontal_derivative": Learn(
        ("Map source edges: maxima lie over steep contacts on RTP data.",),
        ("On data that are not reduced to the pole the maxima shift off the edges.",),
        ("Ridges should follow the steepest gradients of the input map.",),
        theory=_T4),
    "transforms.derivative_x": Learn(
        ("Emphasise features striking north–south; a building block of THD and tilt.",),
        ("Directional: features striking east–west are suppressed.",),
        ("Compare with the north derivative.",),
        theory=_T4),
    "transforms.derivative_y": Learn(
        ("Emphasise features striking east–west; a building block of THD and tilt.",),
        ("Directional: features striking north–south are suppressed.",),
        ("Compare with the east derivative.",),
        theory=_T4),
    "transforms.upward_continuation": Learn(
        ("Suppress shallow sources and noise; compare surveys flown at different heights.",),
        ("Stable but smoothing; continuing far upward leaves only deep and regional sources. Height is in grid "
         "units (normally metres).",),
        ("Amplitudes decrease and anomalies broaden; nothing should become sharper.",),
        theory=_T4),
    "transforms.downward_continuation": Learn(
        ("Sharpen anomalies by moving the observation surface closer to the sources, with care.",),
        ("Ill-posed: noise grows as exp(2π·depth/λ). Never continue below the shallowest sources; the "
         "low-pass cut-off controls stability.",),
        ("Ringing or checkerboard patterns mean too much depth or too short a cut-off: check the reported maximum "
         "gain.",),
        theory=_T4),
    "enhancement.analytic_signal": Learn(
        ("Locate sources whatever the magnetisation direction: useful at low latitudes and with remanence.",),
        ("Amplitude falls quickly with depth, so deep sources look weak. Built from derivatives, so noise "
         "is amplified.",),
        ("At mid-latitudes the maxima should agree with the THD maxima of the RTP grid.",),
        theory=_T4),
    "enhancement.tilt_derivative": Learn(
        ("Balance strong and weak anomalies; on RTP or RTE data the zero contour approximates vertical "
         "contacts.",),
        ("Amplifies noise in quiet areas: upward-continue by about one line spacing first.",),
        ("Values are angles between −90° and +90°.",),
        theory=_T4),
    "enhancement.tilt_thd": Learn(
        ("Edge detection that does not depend on anomaly amplitude.",),
        ("Very sensitive to noise (a derivative of a ratio of derivatives).",),
        ("Compare the maxima with those of the THD.",),
        theory=_T4),
    "enhancement.theta_map": Learn(
        ("Edge detection normalised by the analytic signal (values 0–1).",),
        ("Noisy where the analytic signal is small.",),
        ("Maxima should line up with the THD maxima.",),
        theory=_T4),
    "filters.lowpass": Learn(
        ("Remove short-wavelength noise and very shallow sources.",),
        ("The cut-off is a wavelength in grid units: choose it from the power spectrum. High Butterworth orders "
         "ring next to sharp features.",),
        ("The difference input − output (Interpret ▸ Difference of two grids) should look like noise, not "
         "geology.",),
        theory=_T4),
    "filters.highpass": Learn(
        ("Remove a regional trend to emphasise local anomalies.",),
        ("Long-wavelength geology is removed too, and the output has a mean near zero.",),
        ("The removed part should be smooth.",),
        theory=_T4),
    "filters.bandpass": Learn(
        ("Isolate anomalies in a wavelength band (roughly, a depth range).",),
        ("Wavelength is not depth: a band contains contributions from sources at many depths.",),
        ("Check the band edges against the power spectrum.",),
        theory=_T4),
    "filters.directional": Learn(
        ("Remove line-parallel striping or features with a known strike.",),
        ("Real geology with the same strike is removed as well.",),
        ("Map the difference input − output: only the unwanted direction should appear.",),
        theory=_T4),
    "separation.polynomial": Learn(
        ("Remove a smooth regional trend, e.g. a remaining main-field gradient over a small area.",),
        ("The degree is subjective; high degrees absorb real anomalies.",),
        ("The regional should be smooth, with no local anomalies in it.",),
        theory=_T4),
    "separation.upward_continuation": Learn(
        ("A physically based regional: the field of deeper sources.",),
        ("The continuation height decides what counts as 'regional'.",),
        ("Local anomalies should be in the residual; the regional should be smooth.",),
        theory=_T4),
    "separation.wavelength": Learn(
        ("Split regional and residual at a wavelength chosen from a break in the power spectrum.",),
        ("Spectra of shallow and deep sources overlap, so no cut-off separates them perfectly.",),
        ("Regional + residual must equal the input.",),
        theory=_T4),
    "interpretation.euler": Learn(
        ("Estimate source positions and depths for an assumed source geometry (structural index).",),
        ("Depth scales with the structural index: 0 contact, 1 dyke or sill edge, 2 pipe, 3 sphere. A wrong "
         "index gives a wrong depth.",
         "Give the observation height so that depths are measured below ground."),
        ("Clustered solutions are meaningful; scattered ones are usually noise. Compare two structural indices.",),
        expects=_ANOM, theory=_T5),
    "interpretation.edges": Learn(
        ("Pick lineaments as maxima of the total horizontal derivative.",),
        ("These are mathematical features; calling them faults or contacts is a geological interpretation.",),
        ("Overlay them on the RTP (or RTE) and tilt maps.",),
        theory=_T5),
    "analysis.power_spectrum": Learn(
        ("Choose filter cut-offs; estimate ensemble source depths (Spector and Grant).",),
        ("A depth from a slope is an average over many sources, and the grid must be several times wider than "
         "the depth.",),
        ("Look for straight segments of ln P against k; the R² of the fit is reported.",),
        theory=_T5),
    "analysis.profile": Learn(
        ("Save values along a line A–B as a dataset, for modelling or figures.",),
        ("Values are bilinearly interpolated between nodes; nothing is extrapolated.",),
        ("Compare with a profile drawn on the map (Map ▸ Profile).",),
        theory=_T5),
    "analysis.sample_grid": Learn(
        ("Compare gridded and observed values at the survey points.",
         "Measure a grid's real error: grid the traverse lines only, then sample that grid at the tie lines it has "
         "not seen. Use the result as the data error of a 3-D inversion."),
        ("Points outside the grid or in blanked areas get no value.",),
        ("The difference between the sampled and observed values shows the gridding error.",),
        theory=_T3),
    "analysis.grid_difference": Learn(
        ("Compare two processing choices (A − B), e.g. two gridding methods, or a filter's input and output.",),
        ("Both grids must have the same geometry.",),
        ("The difference should contain only what you expected the processing to change.",),
        theory=_T5),
    "modelling.profile_model": Learn(
        ("Test a geological idea: would this dyke, sill or contact cause the anomaly on this line?",
         "Estimate the depth, dip and susceptibility of one body after RTP, edges and depth estimates have shown where it is.",
         "Use lines that cross the structure at right angles, over anomalies that are long along strike."),
        ("A good fit does not prove a model: different shapes give the same anomaly. Susceptibility trades off against "
         "width, and depth against size.",
         "The main field's direction and the sensor height must be right, or the bodies come out wrong.",
         "Fit in steps: susceptibility, then position, then shape. A shape fit from a poor start gives a poor model.",
         "A short anomaly modelled as an endless (2-D) body comes out too shallow and too weak: give it ends."),
        ("The misfit should look like noise, without a pattern that follows the anomaly.",
         "Change the dip or depth by hand and fit again: what still fits shows how little the data say about it.",
         "Compare the susceptibility with measured values for the rock you have in mind."),
        expects=("anomaly", "residual"), theory=_T5),
    "modelling.invert_susceptibility": Learn(
        ("See where magnetic rock could lie under a grid, without choosing bodies beforehand.",
         "Find targets: position on the map, rough depth and outline of the strong parts."),
        ("The result is blurred: sharp contacts become smooth, and the peak lies deeper than the body's middle.",
         "The zero level matters most. A leftover regional becomes a deep slab: separate the regional first.",
         "Rock magnetised against the field (reversed remanence) cannot be modelled with susceptibility above 0: the "
         "result then fits well and is wrong. Run it again with a lowest susceptibility of -1 and compare.",
         "Give the real data error: the assumed 2 % of the range is often too much and makes the model too deep. "
         "With tie lines you can measure it: grid without them, then sample the grid at the survey points.",
         "Do not compute tonnages from it, or read a rock's susceptibility: deep bodies come out wide and weak."),
        ("Look at the misfit map: it should be noise. Leftover anomalies mean that the model cannot explain them.",
         "Repeat with twice and half the data error, and another depth: trust only what stays.",
         "Try the same settings on a synthetic grid with a body like the one you found."),
        expects=("anomaly", "residual"), theory=_T5),
    "modelling.depth_slice": Learn(
        ("Map or export one layer of a 3-D model, or compare it with a derivative or an edge map.",),
        ("Values at neighbouring depths are tied together by the smoothness: a slice is not independent evidence.",),
        ("Compare slices above and below: a real body changes gradually.",),
        theory=_T5),
    "modelling.synthetic_survey": Learn(
        ("Test a processing chain on data whose answer you know.",),
        ("The output is labelled SYNTHETIC. Never present it as observed data.",),
        ("Process it as you would real data, then compare with the model.",),
        theory=_T5),
    "modelling.synthetic_grid": Learn(
        ("Study how a transform behaves on known sources, without gridding error.",),
        ("The output is labelled SYNTHETIC.",),
        ("Compare the transform's output with what theory predicts for the model.",),
        theory=_T5),
}

#: Extra words that find an operation in the command palette (abbreviations students use).
KEYWORDS: dict[str, str] = {
    "modelling.profile_model": "section 2d 2.5d 2.75d forward modelling dyke dike body polygon talwani gm-sys fit inversion profile",
    "modelling.invert_susceptibility": "3d inversion voxel mag3d ubc susceptibility model li oldenburg",
    "modelling.depth_slice": "layer slice voxel level plan",
    "transforms.reduce_to_pole": "rtp pole reduction",
    "transforms.reduce_to_equator": "rte equator reduction low latitude",
    "transforms.vertical_derivative": "vd 1vd 2vd fvd dz vertical gradient",
    "transforms.total_horizontal_derivative": "thd hgm horizontal gradient magnitude",
    "transforms.derivative_x": "dx east derivative",
    "transforms.derivative_y": "dy north derivative",
    "transforms.upward_continuation": "uc upward continue",
    "transforms.downward_continuation": "dc downward continue",
    "enhancement.analytic_signal": "as asa analytic signal amplitude",
    "enhancement.tilt_derivative": "tdr tilt angle",
    "enhancement.tilt_thd": "tdr_thdr tilt horizontal derivative",
    "enhancement.theta_map": "theta cos",
    "corrections.igrf_removal": "igrf main field core field anomaly",
    "corrections.igrf_parameters": "igrf inclination declination intensity i d f",
    "corrections.diurnal": "diurnal base station time variation drift observatory",
    "corrections.diurnal_column": "diurnal base station column merged bmag basemag",
    "corrections.loop_drift": "loop drift base reoccupation repeat ground survey",
    "corrections.lag": "lag parallax herringbone fiducial offset position",
    "io.import_iaga2002": "iaga observatory intermagnet base station import",
    "corrections.tie_line_levelling": "tie line levelling leveling crossover misfit",
    "corrections.microlevelling": "micro levelling leveling decorrugation stripes",
    "interpretation.euler": "euler deconvolution depth structural index si",
    "interpretation.edges": "edges lineaments blakely simpson maxima contacts",
    "analysis.power_spectrum": "spectrum raps fft depth spector grant",
    "gridding.grid": "grid gridding interpolate minimum curvature",
    "gridding.from_lattice": "lattice xyz exact grid points",
    "gridding.window": "window crop clip cut out subset part area rectangle extract grid",
    "gridding.kriging": "kriging variogram geostatistics uncertainty standard deviation grid",
    "gridding.equivalent_sources": "equivalent sources heights drape upward continuation harmonic grid",
    "qc.run_checks": "qc spikes noise gaps quality",
    "qc.apply_flags": "edit flags remove spikes",
    "io.declare_metadata": "declare crs field kind metadata",
    "io.project_coordinates": "project utm reproject coordinates",
    "filters.lowpass": "low pass smooth",
    "filters.highpass": "high pass",
    "filters.bandpass": "band pass",
    "filters.directional": "directional cosine strike destripe",
    "separation.polynomial": "regional residual trend polynomial",
    "separation.upward_continuation": "regional residual upward",
    "separation.wavelength": "regional residual wavelength",
}


@dataclass
class PaletteEntry:
    """One searchable item of the command palette."""

    key: str  # "op:<name>" or "action:<name>"
    title: str
    subtitle: str
    words: str = ""
    #: Short label shown on the right (e.g. the stage).
    tag: str = ""
    score: float = field(default=0.0, compare=False)


def search_score(query: str, title: str, words: str = "") -> float:
    """Simple ranked matching: title prefix > word prefix > substring > all-terms match.

    Returns 0 when the item does not match. Deterministic and fast enough for a few
    hundred entries on every key press.
    """
    q = query.strip().lower()
    if not q:
        return 1.0
    t = title.lower()
    hay = f"{t} {words.lower()}"
    if t.startswith(q):
        return 100.0 - len(t) / 100
    tokens = hay.replace("(", " ").replace(")", " ").replace("/", " ").replace("–", " ").split()
    if any(tok.startswith(q) for tok in tokens):
        return 80.0 - len(t) / 100
    if q in hay:
        return 60.0 - len(t) / 100
    terms = q.split()
    if len(terms) > 1 and all(any(tok.startswith(term) for tok in tokens) for term in terms):
        return 40.0 - len(t) / 100
    return 0.0
