"""The modelling operations as the interface runs them: through a project, with their
checks, warnings, outputs, storage, exports, figures and suggestions. The accuracy of the
methods is tested in test_profile_model.py and test_inversion3d.py."""

import json
import warnings

import numpy as np
import pandas as pd
import pytest

from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, GridDataset, SurveyDataset, VolumeDataset
from magsurvey.core.errors import MagSurveyError
from magsurvey.modelling.bodies import InducingField, Magnetization
from magsurvey.modelling.profile_model import SectionBody, SectionModel
from magsurvey.project import Project

FIELD = {"field_intensity": 33000.0, "field_inclination": -12.0, "field_declination": -2.0}
DYKE = SectionBody("dyke", ((900, 60), (1100, 60), (1250, 500), (1050, 500)), Magnetization(0.02), left=800.0, right=1500.0)


def run(p, op, inputs, params=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return p.run(op, inputs, params or {})


def add(p, ds):
    return p.get(p.add_dataset(ds))


def line(azimuth, n=101, line_name="L1", noise=0.0, height=30.0):
    """Readings over DYKE along a line of 2 km in the given direction, with a regional."""
    d = np.linspace(0, 2000, n)
    a = np.deg2rad(azimuth)
    m = SectionModel((DYKE,), InducingField(*FIELD.values()), azimuth, None, (12.0, 0.004))
    f = m.calculate(d, np.full(n, height)) + np.random.default_rng(1).normal(0, noise, n)
    return pd.DataFrame({"line": line_name, "x": 500_000 + d * np.sin(a), "y": 800_000 + d * np.cos(a), "mag": f,
                         "radar": height})


def survey(df, **meta):
    keep = dict(name="survey", field_kind=FieldKind.ANOMALY, field_unit="nT", crs="EPSG:32631", xy_unit="metre",
                quantity="magnetic anomaly", is_synthetic=True) | meta
    return SurveyDataset(df, ColumnRoles(x="x", y="y", field="mag", line="line"), DatasetMeta(**keep))


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    return Project.create(tmp_path_factory.mktemp("model") / "p", "Modelling")


# ================================================================== profile


@pytest.mark.parametrize("azimuth", [70.0, 250.0])
def test_profile_model_finds_the_susceptibility_and_can_be_run_again_from_its_result(project, azimuth):
    s = add(project, survey(line(azimuth, noise=0.5)))
    # the straight profile always runs north to east, so a line flown the other way is mirrored
    flip = azimuth >= 180
    start = DYKE if not flip else SectionBody("dyke", tuple((2000 - d, z) for d, z in DYKE.vertices), Magnetization(0.02),
                                              left=DYKE.right, right=DYKE.left)
    body = {"name": "dyke", "vertices": start.vertices, "susceptibility": 0.001, "left": start.left, "right": start.right}
    r = run(project, "modelling.profile_model", {"survey": s.id},
            {"model": json.dumps({"bodies": [body]}), "height": 30.0, **FIELD})
    out, t = r.output, r.tables["bodies"]
    assert r.report["profile_azimuth_deg"] == pytest.approx(70.0, abs=0.01)
    assert t.susceptibility_SI[0] == pytest.approx(0.02, rel=0.01)
    assert 0.4 < r.report["rms_misfit_nT"] < 0.6
    assert out.roles.field == "observed" and out.meta.field_kind is FieldKind.ANOMALY and out.meta.is_synthetic
    df = out.data
    assert np.allclose(df.calculated, df.regional + df["from dyke"])
    assert np.allclose(df.misfit, df.observed - df.calculated)
    assert any("Infinitely many" in w for w in r.warnings)  # never shown without the caveat
    # the saved dataset holds the whole model: calculating it again changes nothing
    m = out.meta.extra["section_model"]
    drawn = {k: m[k] for k in ("bodies", "regional", "strike") if k in m}
    again = run(project, "modelling.profile_model", {"survey": out.id},
                {"model": json.dumps(drawn), "height": m["height"], **FIELD, "fit": "none"})
    assert np.allclose(again.output.data.calculated, df.calculated, atol=1e-9)
    assert again.report["profile_azimuth_deg"] == r.report["profile_azimuth_deg"]


def test_a_model_that_leaves_the_anomaly_unexplained_says_so(project):
    """Found on a real orebody: a misfit of 22 times the data error passed without a word."""
    s = add(project, survey(line(70.0, noise=0.5)))

    def words(chi, **par):
        body = {"name": "dyke", "vertices": DYKE.vertices, "susceptibility": chi, "left": DYKE.left, "right": DYKE.right}
        model = {"bodies": [body], "regional": [12.0, 0.004]}
        return " ".join(run(project, "modelling.profile_model", {"survey": s.id}, {
            "model": json.dumps(model), "height": 30.0, "fit": "none", **FIELD, **par}).warnings)

    assert "does not explain the readings" in words(0.001, noise=0.5) and "times the data error of 0.5 nT" in words(0.001, noise=0.5)
    assert "% of the anomaly's range" in words(0.001)  # no data error given
    assert "does not explain" not in words(0.02, noise=0.5) + words(0.02)


def test_a_saved_model_survives_closing_the_project(tmp_path):
    p = Project.create(tmp_path / "p", "Saved")
    s = add(p, survey(line(70.0)))
    out = run(p, "modelling.profile_model", {"survey": s.id}, {"height": 30.0, **FIELD, "fit": "position"}).output
    p.save()
    from magsurvey.viz.sections import section_figure, stored_section

    back = Project.open(tmp_path / "p").get(out.id)
    assert back.meta.extra["section_model"] == json.loads(json.dumps(out.meta.extra["section_model"]))
    model, d, obs, up, parts = stored_section(back)
    assert np.allclose(model.calculate(d, up), model.regional_values(d) + sum(parts), atol=1e-9)
    fig = section_figure(back)
    assert len(fig.axes) == 2 and fig.axes[1].yaxis_inverted()
    assert "SYNTHETIC" in " ".join(t.get_text() for t in fig.axes[0].texts).upper()


def test_profile_model_uses_the_height_of_every_reading(project):
    df = line(70.0)
    d = np.linspace(0, 2000, len(df))
    up = 60 + 25 * np.sin(d / 180)  # drape over hills: the height changes the anomaly a lot
    true = SectionModel((DYKE,), InducingField(*FIELD.values()), 70.0)
    df["mag"] = true.calculate(d, up)
    df["radar"] = 200 + up
    s = add(project, survey(df))
    par = {"model": json.dumps({"bodies": [{"name": "dyke", "vertices": DYKE.vertices, "susceptibility": 0.02,
                                           "left": 800.0, "right": 1500.0}]}), "fit": "none", "fit_regional": False, **FIELD}
    with_heights = run(project, "modelling.profile_model", {"survey": s.id},
                       {**par, "height": 1.0, "elevation_column": "radar", "datum_elevation": 200.0})
    assert with_heights.report["rms_misfit_nT"] < 1e-9
    assert run(project, "modelling.profile_model", {"survey": s.id}, {**par, "height": 60.0}).report["rms_misfit_nT"] > 0.5


def test_profile_model_refuses_what_it_cannot_model(project):
    good = line(70.0)
    two = pd.concat([good, line(70.0, line_name="L2").assign(y=lambda d: d.y + 500)], ignore_index=True)
    cases = [
        (survey(good, field_kind=FieldKind.TOTAL_FIELD), {}, "main field"),
        (survey(good, field_unit="nT/m", field_kind=FieldKind.DERIVED), {}, "nT"),
        (survey(good.assign(x=3 + (good.x - 5e5) / 1e5, y=7 + (good.y - 8e5) / 1e5), crs="EPSG:4326", xy_unit="degree"), {},
         "degree"),
        (survey(two), {}, "Choose a line"),
        (survey(two), {"line": "L9"}, "L9"),
        (survey(good), {"model": "{not json"}, "JSON"),
        (survey(good), {"model": '{"bodies": []}'}, "no bodies"),
        (survey(good), {"model": json.dumps({"bodies": [{"name": "a", "vertices": [[0, -50], [100, -50], [100, 90], [0, 90]],
                                                         "susceptibility": 0.01}]})}, "height"),
        (survey(good), {"elevation_column": "nothing"}, "nothing"),
    ]
    for ds, extra, words in cases:
        s = add(project, ds)
        with pytest.raises(MagSurveyError, match=words):
            run(project, "modelling.profile_model", {"survey": s.id}, {"height": 30.0, **FIELD, **extra})
    s = add(project, survey(good))
    for missing in FIELD:  # the main field is never assumed
        par = {k: v for k, v in FIELD.items() if k != missing}
        with pytest.raises(MagSurveyError, match=missing):
            run(project, "modelling.profile_model", {"survey": s.id}, {"height": 30.0, **par})


def test_a_guessed_start_and_a_strong_body_are_pointed_out(project):
    df = line(70.0)
    df["mag"] *= 12
    s = add(project, survey(df))
    r = run(project, "modelling.profile_model", {"survey": s.id}, {"height": 30.0, **FIELD})
    text = " ".join(r.warnings)
    assert "That shape is a guess" in text and "Susceptibility above 0.1" in text


# ================================================================== inversion

INDUCING = {"field_intensity": 50000.0, "field_inclination": 65.0, "field_declination": 5.0}


@pytest.fixture(scope="module")
def inverted(project):
    """A buried block under a 1.5 km square with 2 nT noise and a level of 30 nT. (``offset`` counts to the
    left of the line, so to the north of a line that runs east.)"""
    x0, dx, n = 600_000.0, 50.0, 30
    x, y = np.meshgrid(np.arange(n) * dx, np.arange(n) * dx)
    ind = InducingField(*INDUCING.values())
    v = ((600, 100), (800, 100), (800, 300), (600, 300))
    # block: 200 x 200 x 200 m, centre (700, 800), top at 100 m; as a polygon on a west-east line
    m = SectionModel((SectionBody("b", v, Magnetization(0.05), left=100.0, right=100.0),), ind, 90.0)
    f = np.stack([m.calculate(x[i], np.full(n, 40.0), np.full(n, y[i, 0] - 800.0)) for i in range(n)])
    f += 30 + np.random.default_rng(0).normal(0, 2.0, f.shape)
    g = add(project, GridDataset(f, x0, 700_000.0, dx, dx, DatasetMeta(
        name="block", field_kind=FieldKind.ANOMALY, field_unit="nT", crs="EPSG:32631", xy_unit="metre",
        quantity="magnetic anomaly", is_synthetic=True)))
    r = run(project, "modelling.invert_susceptibility", {"grid": g.id},
            {**INDUCING, "height": 40.0, "noise": 2.0, "depth": 600.0})
    return g, r


def test_the_inversion_puts_a_block_at_its_place_and_explains_the_data(inverted):
    g, r = inverted
    vol, predicted, misfit = r.outputs
    assert isinstance(vol, VolumeDataset) and vol.meta.field_kind is FieldKind.MODEL and vol.meta.field_unit == "SI"
    s = r.report["strongest_cell"]
    assert abs(s["x"] - 600_700) <= 50 and abs(s["y"] - 700_800) <= 50
    assert 100 < s["depth"] < 300
    assert r.report["target_reached"] and 0.9 < r.report["misfit_per_datum"] < 1.1
    assert r.report["zero_level_nT"] == pytest.approx(30, abs=3)
    assert np.allclose(predicted.values + misfit.values, g.values)
    assert (vol.values >= 0).all() and vol.meta.is_synthetic
    text = " ".join(r.warnings)
    assert "blurred" in text and "Infinitely many" in text


def test_the_inversion_refuses_or_warns_about_unsuitable_input(project, inverted):
    g, _ = inverted
    from dataclasses import replace

    def with_meta(values=None, **m):
        return add(project, GridDataset(g.values if values is None else values, g.x0, g.y0, g.dx, g.dy,
                                               replace(g.meta, id=f"m{np.random.default_rng().integers(1 << 40):x}", **m)))

    par = {**INDUCING, "height": 40.0, "noise": 2.0, "depth": 300.0}
    big = add(project, GridDataset(np.tile(g.values, (8, 8)), g.x0, g.y0, g.dx, g.dy, replace(g.meta, id="big")))
    for ds, extra, words in [
        (with_meta(field_kind=FieldKind.TOTAL_FIELD), {}, "main field"),
        (with_meta(field_unit="nT/m"), {}, "nT"),
        (with_meta(crs="EPSG:4326", xy_unit="degree"), {}, "degree"),
        (g, {"height": 0.0}, "above 0"),
        (g, {"magnetization_inclination": 10.0}, "both"),
        (g, {"cell_size": 700.0}, "smaller cells"),
        (g, {"first_layer": 0.001, "depth": 700.0, "padding_cells": 50}, "layers are needed"),
        (big, {"first_layer": 5.0, "depth": 1400.0, "cell_size": 50.0}, "Use a larger cell size"),
    ]:
        with pytest.raises(MagSurveyError, match=words):
            run(project, "modelling.invert_susceptibility", {"grid": ds.id}, {**par, **extra})
    r = run(project, "modelling.invert_susceptibility", {"grid": g.id},
            {**par, "cell_size": 110.0, "background": "none", "noise": None})
    text = " ".join(r.warnings)
    for words in ("whole number of grid cells", "averaged over 2 x 2", "along the grid's edges are about",
                  "2 % of the anomaly's range"):
        assert words in text, words
    assert r.output.dx == 100.0 and r.output.x0 == g.x0 + 25.0  # cell centres between the nodes


def test_depth_slice_is_the_layer_at_that_depth(project, inverted):
    vol = inverted[1].output
    depth = inverted[1].report["strongest_cell"]["depth"]
    r = run(project, "modelling.depth_slice", {"volume": vol.id}, {"depth": depth})
    k = vol.strongest()[0]
    assert np.array_equal(r.output.values, vol.values[k]) and r.report["layer"] == k + 1
    assert (r.output.x0, r.output.dx, r.output.meta.field_kind) == (vol.x0, vol.dx, FieldKind.MODEL)
    with pytest.raises(MagSurveyError, match="outside"):
        run(project, "modelling.depth_slice", {"volume": vol.id}, {"depth": 5000.0})


# ================================================================== volumes: storage, export, figures


def small_volume():
    v = np.arange(2 * 3 * 4, dtype=float).reshape(2, 3, 4) / 1000
    return VolumeDataset(v, 1000.0, 2000.0, 10.0, 20.0, [0.0, 5.0, 12.0],
                         DatasetMeta(name="v", field_kind=FieldKind.MODEL, field_unit="SI", quantity="magnetic susceptibility",
                                     crs="EPSG:32631", xy_unit="metre", is_synthetic=True))


def test_volume_geometry():
    v = small_volume()
    assert v.extent == (995.0, 1035.0, 1990.0, 2050.0)
    assert list(v.layer_depths) == [2.5, 8.5]
    assert [v.layer_at(d) for d in (-1, 0, 4.99, 5, 12, 99)] == [0, 0, 0, 1, 1, 1]
    s = v.section([996, 1014.9, 1034, 1036], [2000, 2021, 2049, 2000])
    assert np.array_equal(s[0, :3], v.values[0, [0, 1, 2], [0, 1, 3]]) and np.isnan(s[:, 3]).all()
    assert v.strongest() == (1, 2, 3)
    for bad in (dict(values=np.zeros((3, 4))), dict(depth_edges=[0, 5]), dict(depth_edges=[0, 5, 5]), dict(dx=0)):
        with pytest.raises(MagSurveyError):
            VolumeDataset(**{**dict(values=v.values, x0=0, y0=0, dx=1, dy=1, depth_edges=[0, 1, 2], meta=v.meta), **bad})


def test_volumes_are_saved_with_the_project(tmp_path):
    p = Project.create(tmp_path / "p", "Vol")
    v = add(p, small_volume())
    p.save()
    back = Project.open(tmp_path / "p").get(v.id)
    assert back.content_hash() == v.content_hash() and back.meta == v.meta
    assert back.kind == "volume" and back.depth_edges[-1] == 12.0


def test_ubc_files_follow_the_published_layout(tmp_path):
    """Mesh: E N Z counts, top SW corner, widths; model: depth fastest, then easting, then northing."""
    from magsurvey.io.volumes import write_volume

    v = small_volume()
    files = write_volume(v, tmp_path / "m.msh")
    assert {f.name for f in files} >= {"m.msh", "m.sus"}
    rows = (tmp_path / "m.msh").read_text().split("\n")
    assert rows[:2] == ["4 3 2", "995 1990 0"]
    assert [rows[2].split(), rows[3].split(), rows[4].split()] == [["10"] * 4, ["20"] * 3, ["5", "7"]]
    m = np.loadtxt(tmp_path / "m.sus")
    assert list(m[:4]) == [v.values[0, 0, 0], v.values[1, 0, 0], v.values[0, 0, 1], v.values[1, 0, 1]]
    assert m[2 * 4] == v.values[0, 1, 0] and m.size == 24


def test_csv_and_vtk_exports_hold_every_cell(tmp_path):
    from magsurvey.io.volumes import write_volume

    v = small_volume()
    write_volume(v, tmp_path / "m.csv")
    t = pd.read_csv(tmp_path / "m.csv")
    assert len(t) == 24 and set(t.columns) == {"x", "y", "depth", "depth_top", "depth_bottom", "value"}
    last = t.iloc[-1]
    assert (last.x, last.y, last.depth_bottom, last.value) == (1030.0, 2040.0, 12.0, 0.023)
    with pytest.raises((MagSurveyError, ValueError)):
        write_volume(v, tmp_path / "m.xyz")
    pv = pytest.importorskip("pyvista")
    write_volume(v, tmp_path / "m.vtr")
    g = pv.read(tmp_path / "m.vtr")
    assert tuple(g.bounds) == (995.0, 1035.0, 1990.0, 2050.0, -12.0, 0.0)
    for k, i, j in ((0, 0, 0), (1, 2, 3), (0, 2, 1)):
        cell = g.find_containing_cell((v.x[j], v.y[i], -v.layer_depths[k]))
        assert g.cell_data["susceptibility"][cell] == v.values[k, i, j]


def test_volume_figure_shows_the_strongest_layer_and_two_sections(inverted):
    from magsurvey.viz.volumes import volume_figure

    vol = inverted[1].output
    fig = volume_figure(vol)
    top, we, sn = fig.axes[:3]
    k, i, j = vol.strongest()
    assert f"{vol.depth_edges[k]:.4g}" in top.get_title()
    assert we.yaxis_inverted() and sn.yaxis_inverted()
    # the west-east section really is the row through the strongest cell
    drawn = we.collections[0].get_array().reshape(vol.nz, -1)
    assert drawn[k].max() == pytest.approx(vol.values[k, i].max())
    assert drawn.max() == pytest.approx(vol.values.max())
    # all three use one colour scale
    assert len({c.get_clim() for c in (top.images[0] if top.images else top.collections[0], we.collections[0],
                                       sn.collections[0])}) == 1


# ================================================================== guidance and report


def test_models_with_negative_values_are_drawn_with_a_neutral_zero():
    from dataclasses import replace

    from magsurvey.viz.volumes import volume_figure

    v = small_volume()
    for vol, cmap, low in ((v, "magrainbow", 0), (replace(v, values=-v.values), "RdBu_r", -1)):
        drawn = [(ax.images or ax.collections)[0] for ax in volume_figure(vol).axes[:3]]
        top = np.nanmax(np.abs(vol.values))
        assert {m.get_cmap().name for m in drawn} == {cmap} and {m.get_clim() for m in drawn} == {(low * top, top)}


def test_a_doubtful_direction_of_magnetisation_leads_to_a_run_that_allows_it(project, inverted):
    from dataclasses import replace

    from magsurvey.core.dataset import new_id
    from magsurvey.guidance import suggest_next_steps

    def offered(vol):
        return [s for s in suggest_next_steps(project, vol.id) if s.title == "Allow reversed magnetisation"]

    def made_with(prov):
        return add(project, replace(vol, meta=replace(vol.meta, id=new_id(), provenance=prov)))

    vol = inverted[1].output
    assert not offered(vol)
    prov = replace(vol.meta.provenance, warnings=("… another direction (remanence) …",))
    (s,) = offered(made_with(prov))
    assert s.params["min_susceptibility"] == -1.0 and s.params["noise"] == 2.0 and s.inputs == {"grid": prov.parents[0]}
    assert not offered(made_with(replace(prov, parameters={**prov.parameters, "min_susceptibility": -1.0})))


def test_suggestions_lead_to_the_models_and_on_from_them(project, inverted):
    from magsurvey.core.operations import get_operation
    from magsurvey.guidance import suggest_next_steps

    g, r = inverted
    for ds in r.outputs:
        for s in suggest_next_steps(project, ds.id):
            if s.op:
                get_operation(s.op)
                assert all(project.get(i) is not None for i in s.inputs.values())
    vol = r.output
    ops = {s.op: s for s in suggest_next_steps(project, vol.id)}
    again = ops["modelling.invert_susceptibility"]
    assert again.inputs == {"grid": g.id} and again.params["height"] == 40.0
    lo, hi = vol.depth_edges[0], vol.depth_edges[-1]
    assert lo < ops["modelling.depth_slice"].params["depth"] < hi


def test_the_igrf_step_gives_the_main_field_for_modelling(tmp_path):
    """After IGRF removal the direction and strength are offered, so that they need not be typed."""
    from magsurvey.guidance import field_direction

    p = Project.create(tmp_path / "p", "IGRF")
    df = line(70.0)
    df["mag"] += 33000
    df["date"] = "2020-03-01"
    df["alt"] = 100.0
    s = add(p, SurveyDataset(df, ColumnRoles(x="x", y="y", field="mag", line="line", elevation="alt"), DatasetMeta(
        name="total", field_kind=FieldKind.TOTAL_FIELD, field_unit="nT", crs="EPSG:32631", xy_unit="metre")))
    r = run(p, "corrections.igrf_removal", {"survey": s.id}, {
        "height_reference": "mean_sea_level", "date_source": "fixed_date", "survey_date": "2020-03-01"})
    fd = field_direction(p, r.output.id)
    lo, hi = r.report["igrf_F_range_nT"]
    assert lo <= fd["intensity"] <= hi and 30000 < fd["intensity"] < 36000


def test_the_report_shows_models_with_their_caveats(project, inverted):
    from magsurvey.reporting import write_html_report

    html = write_html_report(project).read_text(encoding="utf-8")
    assert "susceptibility model" in html and "Infinitely many distributions" in html
    assert html.count("<img") >= 3


def test_a_running_operation_can_be_stopped(inverted):
    """Through the long inversion, the fit, and an operation that only reports its progress."""
    from magsurvey.core.errors import Cancelled
    from magsurvey.core.operations import run_operation

    g, r = inverted
    calls = []

    def after(n):
        calls.clear()
        return lambda: calls.append(1) or len(calls) > n

    par = {**INDUCING, "height": 40.0, "noise": 2.0, "depth": 600.0}
    with pytest.raises(Cancelled):
        run_operation("modelling.invert_susceptibility", {"grid": g}, par, cancel=after(10))
    assert len(calls) == 11  # it ended at once
    with pytest.raises(Cancelled):
        run_operation("modelling.profile_model", {"survey": survey(line(70.0))}, {"height": 30.0, **FIELD, "fit": "shape"},
                      cancel=after(3))
    with pytest.raises(Cancelled):
        run_operation("modelling.depth_slice", {"volume": r.output}, {"depth": 100.0}, cancel=after(0))


# ------------------------------------------------------------------ remanence: the trap of the positive-only model


def magnetised(project, name, magnetization, n=28, dx=25.0):
    """Anomaly of one block (centre 350, 350; 100 x 100 m; 60-160 m deep) with the given magnetisation."""
    from magsurvey.modelling.bodies import Block, total_field

    ind = InducingField(*INDUCING.values())
    x, y = np.meshgrid(np.arange(n) * dx, np.arange(n) * dx)
    b = total_field([Block(east=350.0, north=350.0, length=100.0, width=100.0, depth_top=60.0, depth_bottom=160.0,
                           magnetization=magnetization)], x.ravel(), y.ravel(), np.full(x.size, 20.0), ind)
    d = sum(f * q for f, q in zip(ind.direction, b)).reshape(x.shape)
    d = d + np.random.default_rng(3).normal(0, 0.01 * np.ptp(d), d.shape)
    return add(project, GridDataset(d, 600_000.0, 700_000.0, dx, dx, DatasetMeta(
        name=name, field_kind=FieldKind.ANOMALY, field_unit="nT", crs="EPSG:32631", xy_unit="metre",
        quantity="magnetic anomaly", is_synthetic=True))), 0.01 * np.ptp(d)


def test_reversed_magnetisation_is_pointed_out_and_can_be_modelled(project):
    """Found on the toolkit's own example: limited to positive values, the inversion fitted a reversely magnetised block
    with a wrong, deep model and reported a good misfit."""
    g, noise = magnetised(project, "reversed", Magnetization(0.0, 1.5, -65.0, 185.0))
    par = {**INDUCING, "height": 20.0, "noise": noise, "depth": 400.0}
    r = run(project, "modelling.invert_susceptibility", {"grid": g.id}, par)
    text = " ".join(r.warnings)
    assert "magnetised in another direction" in text and "lowest susceptibility is -1" in text
    r = run(project, "modelling.invert_susceptibility", {"grid": g.id}, {**par, "min_susceptibility": -1.0})
    s = r.report["strongest_cell"]
    assert s["susceptibility"] < 0 and abs(s["x"] - 600_350) <= 25 and abs(s["y"] - 700_350) <= 25
    assert 60 < s["depth"] < 200 and r.report["target_reached"]
    assert "another direction" not in " ".join(r.warnings)
    vol = r.output
    assert vol.peak == -vol.values.min()
    from magsurvey.viz.volumes import volume_limits
    lo, hi = volume_limits(vol)
    assert lo == -hi == -vol.peak  # zero in the middle of the colours


def test_too_large_a_data_error_is_pointed_out_and_halving_it_gives_the_measured_one(project):
    """The way a user without boreholes gets the data error: measured at tie lines that the grid has not seen, or
    by halving the assumed one until the misfit has no pattern. Both must agree within a factor of two."""
    from magsurvey.guidance import suggest_next_steps
    from magsurvey.modelling.bodies import Sphere
    from magsurvey.modelling.synthetic import SurveyLayout, synthetic_survey

    ind = InducingField(*INDUCING.values())
    lay = SurveyLayout(0, 3000, 0, 3000, line_spacing=200, station_spacing=25, line_direction="NS", tie_spacing=1000,
                       height=80)
    s = synthetic_survey([Sphere(east=1500, north=1450, depth=420, radius=120, magnetization=Magnetization(0.3))], lay, ind)
    f = s.column_name("field")
    df = s.data.assign(**{f: s.data[f] + np.random.default_rng(0).normal(0, 1.0, s.n_records)})
    s = add(project, s.derive(data=df, name="lines and ties", provenance=s.meta.provenance))
    g = run(project, "gridding.grid", {"survey": s.id}, {"cell_size": 50.0, "blank_distance": 400.0,
                                                         "exclude_tie_lines": True}).output
    rep = run(project, "analysis.sample_grid", {"survey": s.id, "grid": g.id}).report
    measured = rep["tie_line_difference_rms"]  # grid error and the ties' own 1 nT
    assert rep["tie_line_readings"] > 300 and 0.9 < measured < 2.0 and rep["difference_rms"] < measured
    par = {**INDUCING, "height": 80.0, "cell_size": 100.0}
    r = run(project, "modelling.invert_susceptibility", {"grid": g.id}, par)  # assumes 2 % of the range
    first, seen = r.report["data_error_nT"], []
    for _ in range(6):
        seen.append(r.report["data_error_nT"])
        tip = [t for t in suggest_next_steps(project, r.output.id) if t.title == "Use a smaller data error"]
        assert bool(tip) == any("misfit still has a pattern" in w for w in r.warnings)
        if not tip:
            break
        assert tip[0].params["noise"] == pytest.approx(seen[-1] / 2, rel=0.01)
        r = run(project, tip[0].op, tip[0].inputs, tip[0].params)
    assert len(seen) > 1 and seen[0] == first > 2 * measured
    assert 0.5 * measured < seen[-1] < 2 * measured


def test_induced_magnetisation_raises_no_alarm(project):
    g, noise = magnetised(project, "induced", Magnetization(0.05))
    r = run(project, "modelling.invert_susceptibility", {"grid": g.id},
            {**INDUCING, "height": 20.0, "noise": noise, "depth": 400.0})
    assert "another direction" not in " ".join(r.warnings) and "model's base" not in " ".join(r.warnings)


def test_a_leftover_level_ends_up_at_the_base_and_is_pointed_out(project):
    g, noise = magnetised(project, "shifted", Magnetization(0.02))
    shifted = add(project, GridDataset(g.values + 2.0 * np.ptp(g.values), g.x0, g.y0, g.dx, g.dy, DatasetMeta(
        name="shifted", field_kind=FieldKind.ANOMALY, field_unit="nT", crs="EPSG:32631", xy_unit="metre",
        quantity="magnetic anomaly")))
    r = run(project, "modelling.invert_susceptibility", {"grid": shifted.id},
            {**INDUCING, "height": 20.0, "noise": noise, "depth": 400.0, "background": "none"})
    text = " ".join(r.warnings)
    assert "along the grid's edges are about" in text
    assert "lie at the model's base" in text or "Strong cells lie outside the grid" in text
