"""Workflow stages, teaching notes and next-step guidance (no Qt needed)."""

import numpy as np
import pytest

from magsurvey.core.operations import REGISTRY, list_operations
from magsurvey.guidance import field_direction, input_notes, stage_states, suggest_next_steps
from magsurvey.io import ImportSpec
from magsurvey.modelling.examples import make_example_project
from magsurvey.project import Project
from magsurvey.workflow import DIALOG_OPERATIONS, KEYWORDS, LEARN, STAGES, search_score, stage_of


def test_every_operation_has_exactly_one_stage_and_teaching_notes():
    placed = [op for s in STAGES for op in s.operations]
    assert len(placed) == len(set(placed)), "an operation appears in two stages"
    for spec in list_operations():
        assert stage_of(spec.name) is not None, spec.name
        if spec.name not in DIALOG_OPERATIONS:
            assert spec.name in placed, spec.name
            learn = LEARN[spec.name]
            assert learn.use_when and learn.watch_out and learn.check, spec.name
    assert set(LEARN) <= set(REGISTRY) and set(KEYWORDS) <= set(REGISTRY)


def test_search_understands_abbreviations():
    def best(q):
        scored = [(search_score(q, s.title, KEYWORDS.get(s.name, "") + " " + s.name), s.name) for s in list_operations()]
        return max(scored)[1]

    assert best("rtp") == "transforms.reduce_to_pole"
    assert best("rte") == "transforms.reduce_to_equator"
    assert best("igrf") in ("corrections.igrf_removal", "corrections.igrf_parameters")
    assert best("euler") == "interpretation.euler"
    assert best("tilt") == "enhancement.tilt_derivative"
    assert search_score("zzzz", "Reduction to the pole") == 0


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    p = make_example_project(tmp_path_factory.mktemp("guide") / "proj")
    ids = {e["name"]: i for i, e in p.dataset_entries().items()}
    return p, ids


def _ops(sug):
    return [s.op for s in sug]


def test_example_project_is_declared_correctly(example):
    p, ids = example
    e = p.dataset_entries()
    assert e[ids["ground raw"]]["field_kind"] == "total_field"
    assert e[ids["base station"]]["field_kind"] == "total_field"
    assert e[ids["airborne lines"]]["field_kind"] == "anomaly"
    assert all(p.verify_raw_files().values())


def test_raw_total_field_survey_suggestions(example):
    p, ids = example
    sug = suggest_next_steps(p, ids["ground raw"])
    ops = _ops(sug)
    assert ops.index("qc.run_checks") < ops.index("gridding.grid")
    diurnal = next(s for s in sug if s.op == "corrections.diurnal")
    assert diurnal.inputs == {"survey": ids["ground raw"], "base": ids["base station"]}
    assert "corrections.igrf_removal" in ops
    grid = next(s for s in sug if s.op == "gridding.grid")
    assert grid.priority == "optional" and "after the corrections" in grid.reason
    base = suggest_next_steps(p, ids["base station"])
    assert base[0].op == "corrections.diurnal" and base[0].inputs == {"base": ids["base station"]}


def test_line_survey_on_a_lattice_is_not_called_a_grid(example):
    """Airborne stations every 20 m on lines 200 m apart lie on a 20 m lattice but
    fill only ~11 % of it: this is line data, to be interpolated."""
    p, ids = example
    ops = _ops(suggest_next_steps(p, ids["airborne lines"]))
    assert "gridding.grid" in ops and "gridding.from_lattice" not in ops
    assert "corrections.tie_line_levelling" in ops


def test_processing_chain_guidance_and_prefilled_field_direction(example):
    p, ids = example
    qc = p.run("qc.run_checks", {"survey": ids["ground raw"]}, {"max_speed": 3.0}).output
    dc = p.run("corrections.diurnal", {"survey": qc.id, "base": ids["base station"]}, {}).output
    an = p.run("corrections.igrf_removal", {"survey": dc.id}, {"height_reference": "mean_sea_level"}).output
    assert "corrections.igrf_removal" not in _ops(suggest_next_steps(p, an.id))
    g = p.run("gridding.grid", {"survey": an.id}, {"cell_size": 2.5, "blank_distance": 15.0}).output
    fd = field_direction(p, g.id)  # mean IGRF from the removal step in the lineage
    assert fd is not None and 60 < fd["inclination"] < 66
    rtp = next(s for s in suggest_next_steps(p, g.id) if s.op == "transforms.reduce_to_pole")
    assert rtp.params["inclination"] == pytest.approx(fd["inclination"], abs=0.01)
    assert "history step" in rtp.note
    r = p.run("transforms.reduce_to_pole", {"grid": g.id}, rtp.params).output
    after = _ops(suggest_next_steps(p, r.id))
    assert "transforms.reduce_to_pole" not in after and "enhancement.tilt_derivative" in after
    states = stage_states(p)
    assert states["qc"].steps_run == 1 and states["correct"].steps_run == 2 and states["enhance"].steps_run == 1
    assert states["interpret"].available and states["interpret"].steps_run == 0


def test_low_latitude_grid_is_steered_to_rte(tmp_path):
    from types import SimpleNamespace

    from magsurvey.guidance import _grid_suggestions

    p = Project.create(tmp_path / "p", "low")
    g = p.run("modelling.synthetic_grid", {}, {"field_inclination": -7.0, "nx": 64, "ny": 64}).output
    # no IGRF result in this grid's lineage: the guidance asks for I and D instead of guessing them
    assert "corrections.igrf_parameters" in _ops(suggest_next_steps(p, g.id))
    # with I = -7° recorded for its lineage, RTP is not proposed; RTE and the analytic signal are
    step = SimpleNamespace(operation="corrections.igrf_parameters", inputs={"survey": g.id}, outputs=[],
                           report={"inclination_deg": -7.0, "declination_deg": -1.3})
    proj = SimpleNamespace(history=[step], lineage=lambda _id: [], dataset_entries=p.dataset_entries)
    sug = _grid_suggestions(proj, g)
    assert _ops(sug)[:2] == ["transforms.reduce_to_equator", "enhancement.analytic_signal"]
    assert "transforms.reduce_to_pole" not in _ops(sug)
    assert sug[0].params == {"inclination": -7.0, "declination": -1.3}


def test_input_notes_are_soft_warnings(example):
    p, ids = example
    anomaly = p.get(ids["airborne lines"])
    assert any("total field" in n for n in input_notes("corrections.igrf_removal", anomaly))
    assert input_notes("gridding.grid", anomaly) == []
    raw = p.get(ids["ground raw"])
    assert any("before gridding" in n for n in input_notes("gridding.grid", raw))


def test_lonlat_survey_is_drawn_in_degrees_and_told_to_project(tmp_path):
    from matplotlib.figure import Figure

    from magsurvey.viz.maps import plot_survey

    lon, lat = np.meshgrid(np.linspace(4, 5, 30), np.linspace(9, 10, 30))
    path = tmp_path / "ll.csv"
    path.write_text("lon,lat,mag\n" + "\n".join(f"{a:.4f},{b:.4f},{np.sin(a) * 50:.3f}"
                                                   for a, b in zip(lon.ravel(), lat.ravel())))
    p = Project.create(tmp_path / "p", "ll")
    ds = p.import_table(ImportSpec(path=str(path), roles={"lon": "lon", "lat": "lat", "field": "mag"},
                                   field_kind="anomaly")).output
    assert suggest_next_steps(p, ds.id)[0].op == "io.project_coordinates"
    ax = Figure().add_subplot(111)
    assert plot_survey(ax, ds) is not None
    assert ax.get_xlabel().startswith("Longitude") and ax.get_aspect() == pytest.approx(1 / np.cos(np.deg2rad(9.5)),
                                                                                       rel=0.02)
