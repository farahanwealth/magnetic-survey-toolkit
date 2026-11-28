"""Headless GUI tests (Qt offscreen platform). They drive the real widgets: open a
project, select datasets, follow a suggestion, run operations in the background
thread pool, use the import dialog's live checklist, the command palette, the
comparison view and both themes. Preferences go to a temporary INI file
(``MAGSURVEY_SETTINGS``, set in conftest.py), never to the user's settings."""

import os
import time

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from magsurvey.io import ImportSpec  # noqa: E402
from magsurvey.project import Project  # noqa: E402

pytestmark = pytest.mark.gui


@pytest.fixture(scope="module")
def app():
    from magsurvey.gui.app import create_app

    return create_app()


def pump(app, seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_idle(app, w, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        pump(app, 0.05)
        if not w._busy:
            return
    raise AssertionError("operation did not finish")


@pytest.fixture
def airborne_project(tmp_path, example_dir):
    p = Project.create(tmp_path / "p", "GUI")
    imp = p.import_table(ImportSpec(path=str(example_dir / "airborne_lines.xyz"),
                                    roles={"x": "X", "y": "Y", "field": "MAG"}, crs="EPSG:32633", field_kind="anomaly"))
    g = p.run("gridding.grid", {"survey": imp.output.id}, {"cell_size": 100.0, "blank_distance": 300.0}).output
    return p, imp.output, g


def test_main_window_runs_operation(app, airborne_project, monkeypatch):
    from PySide6.QtCore import Qt

    import magsurvey.gui.main_window as mw

    shown = []
    monkeypatch.setattr(mw, "show_error", lambda parent, title, message, details="": shown.append((title, message)))
    p, imp, g = airborne_project
    w = mw.MainWindow()
    assert w.stack.currentIndex() == 0  # welcome page until a project is open
    w.set_project(Project.open(p.root))
    w.show()
    pump(app)
    assert w.stack.currentIndex() == 1
    assert w.tree.topLevelItemCount() == 1
    items = w.tree.findItems("*", Qt.MatchWildcard | Qt.MatchRecursive)
    grid_item = next(i for i in items if i.data(0, Qt.UserRole) == g.id)
    w.tree.setCurrentItem(grid_item)
    pump(app, 0.5)
    assert w.map._ds.id == g.id
    assert w.passport.title.text().startswith("grid")
    w.toolbox.select_operation("transforms.upward_continuation")
    w.toolbox.form.set_values({"height": 200})
    assert w.toolbox.run_btn.isEnabled()
    w.toolbox.run_btn.click()
    wait_idle(app, w)
    names = [e["name"] for e in w.project.dataset_entries().values()]
    assert any(n.endswith("UC 200") for n in names)
    assert w.toolbox._last_params["transforms.upward_continuation"]["height"] == 200.0
    assert w.map._ds.name.endswith("UC 200")  # the new result is selected and mapped
    assert w.map.compare_btn.isEnabled()  # ... and can be compared with its input grid
    # A scientifically refused operation (IGRF removal on data declared as an
    # anomaly) must reach the user as an error and register nothing.
    n_before = len(w.project.dataset_entries())
    w.toolbox.select_operation("corrections.igrf_removal")
    w.toolbox._input_combos["survey"].setCurrentIndex(w.toolbox._input_combos["survey"].findData(imp.id))
    w.toolbox.run_btn.click()
    wait_idle(app, w)
    assert len(w.project.dataset_entries()) == n_before
    assert shown and "ABSOLUTE" in shown[-1][1]
    assert "ERROR" in w.log.toPlainText()
    w.close()


def test_operation_form_shows_soft_input_check_and_live_validation(app, airborne_project):
    from magsurvey.gui.widgets.common import Note
    from magsurvey.gui.widgets.operation_panel import OperationPanel

    p, imp, g = airborne_project
    panel = OperationPanel()
    panel.set_project(p)
    panel.set_current_dataset(imp.id)
    panel.select_operation("corrections.igrf_removal")
    notes = [n.text.text() for n in panel.findChildren(Note) if n.isVisibleTo(panel)]
    assert any("Expects total field" in t for t in notes)  # warned before running, not refused
    panel.select_operation("transforms.upward_continuation", inputs={"grid": g.id})
    assert panel.run_btn.isEnabled()
    panel.form.set_values({"height": "-5"})
    assert not panel.run_btn.isEnabled() and "below the minimum" in panel.form_error.text()
    panel.form.reset()
    assert panel.run_btn.isEnabled()


def test_suggestion_opens_operation_with_prefilled_values(app, tmp_path):
    from magsurvey.gui.main_window import MainWindow
    from magsurvey.gui.widgets.operation_panel import Card
    from magsurvey.modelling.examples import make_example_project

    p = make_example_project(tmp_path / "ex")
    ids = {e["name"]: i for i, e in p.dataset_entries().items()}
    w = MainWindow()
    w.set_project(p)
    w.tree.setCurrentItem(w.datasets.items[ids["ground raw"]])
    pump(app, 0.3)
    titles = [s.title for s in w.ops.suggestions]
    assert "Check the data quality" in titles and "Correct for diurnal variation" in titles
    card = next(c for c in w.ops.findChildren(Card) if c.accessibleName() == "Correct for diurnal variation")
    card.clicked.emit()
    assert w.ops.spec.name == "corrections.diurnal"
    assert w.ops._input_combos["survey"].currentData() == ids["ground raw"]
    assert w.ops._input_combos["base"].currentData() == ids["base station"]
    assert w.rail.buttons["correct"].isChecked()  # the rail follows the operation's stage
    w.close()


def test_import_dialog_builds_spec(app, example_dir):
    from magsurvey.gui.dialogs.import_dialog import ImportDialog

    d = ImportDialog(None, str(example_dir / "ground_survey_raw.csv"))
    assert d.role_combos["x"].currentData() == "Easting"
    assert d.role_combos["field"].currentData() == "TMI_nT"
    d.kind.setCurrentIndex(1)
    d.crs.setCurrentText("EPSG:32633")
    d.tz.setCurrentText("Europe/Vienna")
    d.time_kind.setCurrentIndex(d.time_kind.findData("time_of_day"))
    spec = d.spec()
    assert spec.field_kind == "total_field" and spec.date_column == "Date" and spec.header_line == 6
    assert spec.time_kind == "time_of_day" and spec.crs == "EPSG:32633"
    assert d._check()
    assert "Malformed records excluded: 3" in d.report.toPlainText()
    d.close()


def test_import_dialog_live_checklist_and_value_hint(app, example_dir):
    from magsurvey.gui.dialogs.import_dialog import ImportDialog

    d = ImportDialog(None, str(example_dir / "ground_survey_raw.csv"))
    assert d.kind.currentData() is None  # never chosen for the user...
    assert d._check()
    assert d.kind.cards["total_field"].match.isVisibleTo(d)  # ...but the values point to it
    assert "48," in d.kind.hint.text.text() and "Almost there" in d.status_title.text()
    d.kind.setCurrentIndex(d.kind.findData("total_field"))
    # the background check runs by itself after a change
    end = time.time() + 10
    while "Ready to import" not in d.status_title.text() and time.time() < end:
        pump(app, 0.1)
    assert "Ready to import" in d.status_title.text()
    assert d.import_btn.text() == "Import 2,508 records"
    d.close()


def test_cursor_readout_does_not_report_distant_records(app, example_dir):
    from types import SimpleNamespace

    from magsurvey.gui.widgets.map_view import MapView
    from magsurvey.io import read_table

    ds, _ = read_table(ImportSpec(path=str(example_dir / "airborne_lines.xyz"),
                                  roles={"x": "X", "y": "Y", "field": "MAG"}, crs="EPSG:32633", field_kind="anomaly"))
    mv = MapView()
    mv.show_dataset(ds)
    out = []
    mv.cursor_text.connect(out.append)
    ax = mv.fig.axes[0]
    mv._on_move(SimpleNamespace(inaxes=ax, xdata=560000.0, ydata=5180000.0))  # on a station
    mv._on_move(SimpleNamespace(inaxes=ax, xdata=540000.0, ydata=5180000.0))  # 20 km west of the survey
    assert "nT" in out[0] and "no record nearby" in out[1]
    assert mv.graticule.isEnabled()
    assert not mv.compare_btn.isEnabled()  # a survey has no input grid to compare with


def test_compare_view_shows_input_and_result(app, airborne_project):
    from magsurvey.gui.widgets.map_view import MapView

    p, imp, g = airborne_project
    vd = p.run("transforms.vertical_derivative", {"grid": g.id}, {}).output
    mv = MapView()
    mv.show_dataset(vd, None, g)
    assert mv.compare_btn.isEnabled()
    mv.compare_btn.setChecked(True)
    maps = [a for a in mv.fig.axes if a.images]
    assert len(maps) == 2 and maps[0].get_title().startswith("Input") and maps[1].get_title().startswith("Result")
    assert maps[0].get_shared_x_axes().joined(maps[0], maps[1])  # linked zoom


def test_param_form_generated_for_every_operation(app):
    from magsurvey.core.operations import list_operations
    from magsurvey.gui.widgets.param_form import ParamForm

    for spec in list_operations():
        form = ParamForm(spec)
        assert set(form._widgets) == {p.name for p in spec.params}
        defaults_ok = all(p.default is not None or p.allow_none for p in spec.params)
        if defaults_ok:
            assert form.validate() is None, spec.name
            assert form.values() == spec.validate_params(None), spec.name


def test_command_palette_finds_operations_and_actions(app):
    from magsurvey.gui.main_window import MainWindow
    from magsurvey.gui.widgets.palette import ENTRY, CommandPalette

    w = MainWindow()
    pal = CommandPalette(w._palette_entries(), w)
    keys = {e.key for e in pal.entries}
    assert "action:import_table" in keys and "action:report_html" in keys and "tab:0" in keys
    pal._filter("rtp")
    assert pal.list.item(0).data(ENTRY).key == "op:transforms.reduce_to_pole"
    pal._filter("report")
    assert pal.list.item(0).data(ENTRY).key.startswith("action:report")
    chosen = []
    pal.chosen.connect(chosen.append)
    pal._activate(pal.list.item(0))
    assert chosen and chosen[0].startswith("action:report")
    w.close()


def test_results_dialog_headline_numbers(app, tmp_path):
    from magsurvey.core.operations import get_operation
    from magsurvey.gui.dialogs.results import ResultsDialog, Stat
    from magsurvey.modelling.examples import make_example_project

    p = make_example_project(tmp_path / "ex")
    sid = next(i for i, e in p.dataset_entries().items() if e["name"] == "ground raw")
    res = p.run("corrections.igrf_parameters", {"survey": sid}, {})
    dlg = ResultsDialog(get_operation("corrections.igrf_parameters"), res)
    assert len(dlg.findChildren(Stat)) == 3  # I, D, F as large numbers
    dlg.close()


def test_theme_switch_restyles_the_interface(app):
    from magsurvey.gui import theme as th
    from magsurvey.gui.main_window import MainWindow

    w = MainWindow()
    th.manager().set("dark")
    assert th.DARK.accent in app.styleSheet() and th.current().dark
    assert w.theme_actions["dark"].isChecked()
    th.manager().set("light")
    assert th.LIGHT.accent in app.styleSheet() and not th.current().dark
    w.close()


def test_new_project_dialog_validates_name_and_location(app, tmp_path):
    from magsurvey.gui.dialogs.new_project import NewProjectDialog

    d = NewProjectDialog()
    d.location.setText(str(tmp_path))
    d.name.setText("")
    assert not d.create_btn.isEnabled()
    d.name.setText("bad:name")
    assert not d.create_btn.isEnabled()
    d.name.setText("Survey 2026")
    assert d.create_btn.isEnabled() and d.target() == tmp_path / "Survey 2026"
    (tmp_path / "Survey 2026").mkdir()
    (tmp_path / "Survey 2026" / "x.txt").write_text("x")
    d.name.setText("Survey 2026 ")
    assert not d.create_btn.isEnabled()  # existing non-empty folder
    d.close()
