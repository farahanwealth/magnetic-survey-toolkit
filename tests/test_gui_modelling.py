"""Headless GUI tests of the modelling views and the Geosoft import. Mouse actions go through
the canvas's own events, at the pixels where the corners are drawn."""

import json
import os
import time

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from geosoft_files import write_gdb  # noqa: E402
from matplotlib.backend_bases import KeyEvent, MouseEvent  # noqa: E402

from magsurvey.core.dataset import (  # noqa: E402
    ColumnRoles, DatasetMeta, FieldKind, GridDataset, SurveyDataset, VolumeDataset,
)
from magsurvey.modelling.bodies import InducingField, Magnetization  # noqa: E402
from magsurvey.modelling.profile_model import SectionBody, SectionModel  # noqa: E402
from magsurvey.project import Project  # noqa: E402

pytestmark = pytest.mark.gui

FIELD = (45000.0, 55.0, 4.0)
BLOCK = SectionBody("block", ((900, 100), (1100, 100), (1100, 400), (900, 400)), Magnetization(0.03))


@pytest.fixture(scope="module")
def app():
    from magsurvey.gui.app import create_app

    return create_app()


def pump(app, seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def wait(app, done, timeout=30.0):
    end = time.time() + timeout
    while not done():
        assert time.time() < end, "it did not finish"
        pump(app, 0.05)


def readings(line="L10", y0=0.0):
    d = np.linspace(0, 2000, 81)
    f = SectionModel((BLOCK,), InducingField(*FIELD), 90.0, None, (5.0, 0.002)).calculate(d, np.full(81, 50.0))
    return pd.DataFrame({"line": line, "x": 500_000 + d, "y": 5_000_000 + y0, "mag": f})


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    import magsurvey.gui.main_window as mw

    errors = []
    monkeypatch.setattr(mw, "show_error", lambda parent, title, message, details="": errors.append((title, message, details)))
    p = Project.create(tmp_path / "p", "Model")
    meta = dict(field_kind=FieldKind.ANOMALY, field_unit="nT", crs="EPSG:32633", xy_unit="metre", quantity="magnetic anomaly")
    sid = p.add_dataset(SurveyDataset(pd.concat([readings(), readings("L20", 500)], ignore_index=True),
                                      ColumnRoles(x="x", y="y", field="mag", line="line"), DatasetMeta(name="lines", **meta)))
    g = np.tile(readings().mag.to_numpy()[::2], (21, 1))
    gid = p.add_dataset(GridDataset(g, 500_000, 5_000_000, 50, 50, DatasetMeta(name="grid", **meta)))
    v = np.zeros((4, 21, 41))
    v[2, 8:12, 18:23] = 0.02
    vid = p.add_dataset(VolumeDataset(v, 500_000, 5_000_000, 50, 50, [0, 50, 120, 220, 400], DatasetMeta(
        name="cells", **{**meta, "field_kind": FieldKind.MODEL, "field_unit": "SI", "quantity": "magnetic susceptibility"})))
    p.save()
    w = mw.MainWindow()
    w.resize(1400, 900)
    w.show()
    w.set_project(p)
    pump(app)
    yield w, p, sid, gid, vid, errors
    w.close()
    pump(app, 0.05)


def open_editor(app, w, sid):
    w.refresh(select=sid)
    w.do_action("section_editor")
    pump(app, 0.3)
    v = w.section
    for edit, val in zip((v.inten, v.inc, v.dec, v.height), (*FIELD, 50.0)):
        edit.setText(f"{val:g}")
        edit._done()  # what leaving the field does
    pump(app, 0.1)
    return v


def mouse(v, name, x, z, button=1, dbl=False):
    v.canvas.draw()
    px, py = v.ax_sec.transData.transform((x, z))
    v.canvas.callbacks.process(name, MouseEvent(name, v.canvas, px, py, button=button, dblclick=dbl))


def drag(v, a, b):
    mouse(v, "button_press_event", *a)
    mouse(v, "motion_notify_event", (a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    mouse(v, "motion_notify_event", *b)
    mouse(v, "button_release_event", *b)


def test_section_editor_drag_undo_fit_save_and_reopen(app, window):
    w, p, sid, _, _, errors = window
    v = open_editor(app, w, sid)
    assert [v.line.itemText(i) for i in range(v.line.count())] == ["L10", "L20"]
    first, steps = v.model, len(v._undo)
    x, z = first.bodies[0].vertices[2]
    drag(v, (x, z), (x + 150, z + 80))
    assert v.model.bodies[0].vertices[2] == pytest.approx((x + 150, z + 80), abs=5)
    assert v.model.bodies[0].vertices[:2] == first.bodies[0].vertices[:2]
    assert v.corners.item(2, 0).text() == f"{v.model.bodies[0].vertices[2][0]:.1f}"
    v.undo()  # one drag is one step
    assert v.model == first and len(v._undo) == steps
    v.redo()
    assert v.model != first
    v.undo()
    # moving the whole body by its inside
    c = first.bodies[0].centroid
    drag(v, c, (c[0] + 100, c[1] + 40))
    assert v.model.bodies[0].centroid == pytest.approx((c[0] + 100, c[1] + 40), abs=5)
    # exact numbers in the table, then a fit of the susceptibility only
    v._set_body(vertices=BLOCK.vertices)
    v.corners.item(0, 1).setText("110")
    assert v.model.bodies[0].vertices[0] == (900, 110)
    v.undo()
    v.fit()
    assert v._busy and not v.save_btn.isEnabled()
    wait(app, lambda: not v._busy)
    assert v.model.bodies[0].magnetization.susceptibility == pytest.approx(0.03, rel=1e-3)
    assert v.misfit.text().startswith("Misfit (RMS): ") and "Misfit" in v.report.text()
    # save through the project, then reopen the saved model
    before = len(p.dataset_entries())
    v.save()
    wait(app, lambda: not w._busy)
    assert not errors and len(p.dataset_entries()) == before + 1
    saved = p.get(w.current_id)
    assert saved.meta.provenance.operation == "modelling.profile_model"
    assert saved.data.misfit.abs().max() < 1e-2
    pump(app, 0.3)
    assert w.section._ds.id == saved.id and w.section.model.bodies == v.model.bodies
    assert w.section.calculated() == pytest.approx(saved.data.calculated.to_numpy(), abs=1e-9)
    assert w.section.inten.value() == FIELD[0]


def test_section_editor_corners_drawing_and_mistakes(app, window):
    w, _, sid, _, _, _ = window
    v = open_editor(app, w, sid)
    said = []
    v.message.connect(lambda t, level: said.append(t))
    n = len(v.model.bodies[0].vertices)
    (x0, z0), (x1, z1) = v.model.bodies[0].vertices[:2]
    mid = ((x0 + x1) / 2, (z0 + z1) / 2)
    mouse(v, "button_press_event", *mid, dbl=True)
    assert len(v.model.bodies[0].vertices) == n + 1
    mouse(v, "button_press_event", *mid, button=3)
    assert len(v.model.bodies[0].vertices) == n
    v.start_drawing()
    pts = [(300, 100), (600, 100), (450, 300)]
    for q in pts:
        mouse(v, "button_press_event", *q)
    v.canvas.callbacks.process("key_press_event", KeyEvent("key_press_event", v.canvas, "enter"))
    assert len(v.model.bodies) == 2 and np.allclose(v.model.bodies[1].vertices, pts, atol=5)
    # a crossed outline is refused and the last good shape stays
    good = v.model
    a, b = v.model.bodies[1].vertices[0], v.model.bodies[1].vertices[1]
    v.add_shape("block")
    square = v.model
    q = v.model.bodies[2].vertices
    drag(v, q[0], ((q[1][0] + q[2][0]) / 2 + 80, (q[1][1] + q[2][1]) / 2))
    from magsurvey.modelling.polygon import is_simple_polygon
    assert is_simple_polygon(v.model.bodies[2].xz)
    assert v.model.bodies[:2] == square.bodies[:2] == good.bodies and a != b
    # text that is no number, a name used twice
    v.chi.setText("abc")
    v.chi._done()
    assert v.chi.text() == f"{v.model.bodies[2].magnetization.susceptibility:.6g}"
    v.name.setText(v.model.bodies[0].name)
    v._rename()
    assert any("name of its own" in t for t in said)
    v.delete_body()
    v.duplicate()
    assert len(v.model.bodies) == 3 and len({b.name for b in v.model.bodies}) == 3
    # choosing another line starts afresh there
    v.line.setCurrentIndex(1)
    assert len(v.model.bodies) == 1 and not v.undo_btn.isEnabled()


def test_section_tab_says_why_data_cannot_be_modelled(app, window):
    w, p, sid, gid, _, _ = window
    from dataclasses import replace

    ds = p.get(sid)
    v = w.section
    for meta, words in ((dict(field_kind=FieldKind.TOTAL_FIELD), "main field"), (dict(field_unit="nT/m"), "nT/m"),
                        (dict(xy_unit="degree"), "degrees")):
        v.show_dataset(SurveyDataset(ds.data, ds.roles, replace(ds.meta, **meta)), p)
        assert v.model is None and words in v._text and not v.save_btn.isEnabled()
    v.show_dataset(p.get(gid), p)
    assert "Draw a profile" in v._text


def test_a_profile_drawn_on_a_grid_can_be_modelled(app, window):
    w, p, _, gid, _, errors = window
    w.refresh(select=gid)
    pump(app)
    w.map.profile_drawn.emit(500_100.0, 5_000_500.0, 501_900.0, 5_000_500.0)
    pump(app)
    assert w.profile.model_btn.isVisible()
    w.profile.model_btn.click()
    wait(app, lambda: not w._busy)
    pump(app, 0.4)
    assert not errors
    assert w.section.isVisible() and w.section.model is not None
    assert p.get(w.current_id).meta.provenance.operation == "analysis.profile"
    assert w.section.profile.length == pytest.approx(1800)
    assert w.section.profile.azimuth == pytest.approx(90)


def test_volume_views_follow_the_depth_slider(app, window, tmp_path, monkeypatch):
    w, p, _, _, vid, errors = window
    w.refresh(select=vid)
    w.show_tab(0)
    pump(app, 0.4)
    m = w.map
    assert m.depth_bar.isVisible() and m.depth.value() == 2  # opens on the strongest layer
    assert "120" in m.depth_label.text() and "220" in m.depth_label.text()
    m.depth.setValue(0)
    pump(app, 0.3)
    assert "layer 1 of 4" in m.depth_label.text()
    w.map.profile_drawn.emit(500_000.0, 5_000_450.0, 502_000.0, 5_000_450.0)  # a section along the drawn line
    pump(app, 0.3)
    assert w.profile.isVisible() and len(w.profile.fig.axes) >= 1 and not w.profile.model_btn.isVisible()
    w.refresh(select=vid)
    for i in range(7):
        w.show_tab(i)
        pump(app, 0.2)
    from PySide6.QtWidgets import QFileDialog

    for ext in (".msh", ".csv", ".png"):
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, e=ext, **k: (str(tmp_path / f"out{e}"), ""))
        w.export_dataset()
        assert (tmp_path / f"out{ext}").stat().st_size > 100, ext
    assert (tmp_path / "out.sus").exists() and not errors
    w.refresh(select=p.dataset_entries() and next(iter(p.dataset_entries())))
    pump(app)
    w.show_tab(0)
    assert not m.depth_bar.isVisible()


def test_a_running_operation_is_stopped_by_the_button(app, window):
    w, p, _, gid, _, errors = window
    n = len(p.dataset_entries())
    w.run_operation("modelling.invert_susceptibility", {"grid": gid}, {
        "field_intensity": 45000.0, "field_inclination": 55.0, "field_declination": 4.0, "height": 50.0, "noise": 0.01,
        "depth": 900.0, "first_layer": 5.0, "padding_cells": 15, "target_misfit": 0.05})
    assert w.stop_btn.isVisible()
    pump(app, 0.3)
    w.stop_btn.click()
    assert "stopping" in w.busy_label.text()
    wait(app, lambda: not w._busy, 20)
    assert not errors and len(p.dataset_entries()) == n and not w.stop_btn.isVisible()


def test_the_modelling_operations_open_where_they_are_done(app, window):
    w, _, sid, gid, _, _ = window
    w.refresh(select=sid)
    pump(app)
    w.ops.select_operation("modelling.profile_model")  # drawn in the Section tab, not typed into a form
    pump(app)
    assert w.section.isVisible()
    w.refresh(select=gid)
    w.ops.select_operation("modelling.invert_susceptibility")
    assert w.ops.spec.name == "modelling.invert_susceptibility"


def test_import_dialog_reads_a_geosoft_database(app, tmp_path):
    from magsurvey.gui.dialogs.import_dialog import ImportDialog

    a, b = readings("10"), readings("20", 500)
    f = tmp_path / "survey.gdb"
    write_gdb(f, [("X", "f8", 1, 0), ("Y", "f8", 1, 0), ("MAG", "f8", 1, 0)],
              [(f"L{k}", "line", 1, {"X": t.x, "Y": t.y, "MAG": t.mag}) for k, t in ((10, a), (20, b))], mode="speed",
              crs=("X", "Y", "WGS 84 / UTM zone 33N", "WGS 84"))
    d = ImportDialog(None, str(f))
    assert [d.role_combos[r].currentData() for r in ("x", "y", "field")] == ["X", "Y", "MAG"]
    assert d.role_combos["line"].currentData()
    d.kind.setCurrentIndex(d.kind.findData("anomaly"))
    assert d._check()
    assert d.crs.currentText() == "EPSG:32633" and "from the file" in d.report.toPlainText()
    spec = d.spec()
    d.close()
    p = Project.create(tmp_path / "p", "GDB")
    out = p.import_table(spec).output
    assert out.n_records == 162 and np.allclose(out.field_values(), np.r_[a.mag, b.mag])
    assert len(set(out.line_ids())) == 2
    assert json.dumps(out.meta.to_dict())  # can be stored
