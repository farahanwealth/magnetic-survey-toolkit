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


def test_zooming_keeps_the_map_in_place_and_updates_its_scale_bar(app, airborne_project):
    """The scale bar kept the length of the whole map. Zoomed in, it reached out of the view, and the layout made
    the map smaller at every redraw to make room for it."""
    from magsurvey.gui.widgets.map_view import MapView

    _, _, g = airborne_project
    v = MapView()
    v.resize(900, 700)
    v.graticule.setChecked(True)
    v.show_dataset(g)
    ax = v._axes_main
    bars = [t for t in ax.texts if t.get_text().endswith((" m", " km"))] + \
           [a for a in ax.get_children() if hasattr(a, "get_text") and a.get_text().endswith((" m", " km"))]
    v.canvas.draw()
    before = bars[0].get_text()
    ax.set_xlim(g.x[10], g.x[16])
    ax.set_ylim(g.y[5], g.y[11])
    seen = []
    for _ in range(5):
        v.canvas.draw()
        seen.append(ax.get_position().width)
    assert max(seen[1:]) - min(seen[1:]) < 1e-3 and seen[-1] > 0.5
    (x, y), (x0, x1), (y0, y1) = bars[0].get_position(), ax.get_xlim(), ax.get_ylim()
    assert bars[0].get_text() != before and x0 < x < x1 and y0 < y < y1


def test_cutting_out_the_area_on_the_map(app, airborne_project):
    import numpy as np
    from PySide6.QtCore import Qt

    import magsurvey.gui.main_window as mw

    p, _, g = airborne_project
    w = mw.MainWindow()
    w.set_project(Project.open(p.root))
    w.show()
    items = w.tree.findItems("*", Qt.MatchWildcard | Qt.MatchRecursive)
    w.tree.setCurrentItem(next(i for i in items if i.data(0, Qt.UserRole) == g.id))
    pump(app, 0.5)
    w.map.window_btn.click()  # the whole grid is on show: there is nothing to cut, so nothing opens
    assert w.toolbox.spec is None
    w.map._axes_main.set_xlim(g.x[4] - 0.3 * g.dx, g.x[24] + 0.3 * g.dx)
    w.map._axes_main.set_ylim(g.y[2] - 0.3 * g.dy, g.y[12] + 0.3 * g.dy)
    w.map.window_btn.click()
    assert w.toolbox.spec.name == "gridding.window"
    before = set(w.project.dataset_entries())
    w.toolbox.run_btn.click()
    wait_idle(app, w)
    new, = set(w.project.dataset_entries()) - before
    np.testing.assert_array_equal(w.project.get(new).values, g.values[2:13, 4:25])
    w.close()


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


def test_grid_import_dialog_declares_the_values_and_imports(app, airborne_project, tmp_path, monkeypatch):
    pytest.importorskip("rasterio")
    import numpy as np
    from PySide6.QtWidgets import QDialog

    import magsurvey.gui.main_window as mw
    from magsurvey.gui.dialogs.grid_import import GridImportDialog
    from magsurvey.io.grids import write_raster

    p, _, g = airborne_project
    asc = tmp_path / "published.asc"
    write_raster(g, asc)
    d = GridImportDialog(None, "")
    assert not d.ok.isEnabled()  # no file yet
    d.path.setText(str(asc))
    assert not d.ok.isEnabled()  # the values are not declared yet
    d.kind.setCurrentIndex(d.kind.findData("anomaly"))
    assert d.ok.isEnabled() and d.values() == (str(asc), "anomaly", "nT")
    d.close()

    def accept(dlg):
        dlg.kind.setCurrentIndex(dlg.kind.findData("anomaly"))
        return QDialog.Accepted

    monkeypatch.setattr(GridImportDialog, "exec", accept)
    w = mw.MainWindow()
    w.set_project(Project.open(p.root))
    w.show()
    w.import_grid(str(asc))
    wait_idle(app, w)
    new = [e for e in w.project.dataset_entries().values() if "published" in e["name"]]
    assert len(new) == 1
    back = w.project.get(next(i for i, e in w.project.dataset_entries().items() if e is new[0]))
    assert back.meta.field_kind.value == "anomaly" and back.values.shape == g.values.shape
    assert np.allclose(back.values, g.values, equal_nan=True, atol=1e-3)
    assert any(f.endswith("published.asc") for f in w.project.verify_raw_files())  # the original is kept, hashed
    w.close()


def test_survey_details_form(app):
    from magsurvey.gui.dialogs.survey_details import SurveyDetailsDialog

    d = SurveyDetailsDialog(None, {"client": "Geology dept.", "line_spacing_m": 100.0, "from_old_version": 1})
    assert d.fields["client"].text() == "Geology dept." and d.fields["line_spacing_m"].text() == "100"
    d.fields["sensor_height_m"].setText("3,5")  # a decimal comma is accepted
    d.fields["survey_type"].setCurrentText("drone (UAV)")
    assert d.ok.isEnabled()
    d.fields["line_direction_deg"].setText("north")
    assert not d.ok.isEnabled() and "Line direction" in d.note.text.text()
    d.fields["line_direction_deg"].setText("")
    assert d.values() == {"from_old_version": 1, "survey_type": "drone (UAV)", "client": "Geology dept.",
                          "sensor_height_m": 3.5, "line_spacing_m": 100.0}
    d.close()


def test_maps_open_in_the_standard_colours_and_keep_the_users_choice(app):
    import numpy as np

    from magsurvey.core.dataset import DatasetMeta, FieldKind, GridDataset
    from magsurvey.gui import theme as th
    from magsurvey.gui.widgets.map_view import CMAP_KEY, SIGNED_CMAP_KEY, MapView

    def grid(kind, quantity=""):
        v = np.random.default_rng(0).normal(size=(20, 30))
        meta = DatasetMeta(name=kind.value, field_kind=kind, quantity=quantity, xy_unit="metre")
        return GridDataset(v, 0.0, 0.0, 10.0, 10.0, meta)

    anomaly, derivative = grid(FieldKind.ANOMALY), grid(FieldKind.DERIVED, "first vertical derivative")
    m = MapView()
    try:
        m.show_dataset(anomaly)
        assert m.cmap.currentData() == "magrainbow" and m.cmap.currentIndex() == 0
        m.show_dataset(derivative)
        assert m.cmap.currentData() == "RdBu_r"
        m.show_dataset(grid(FieldKind.DERIVED, "tilt angle"))  # an angle, not centred on zero
        assert m.cmap.currentData() == "magrainbow"
        # the user picks viridis for an anomaly: kept for the next anomaly grid, not for derivatives
        m.show_dataset(anomaly)
        m.cmap.setCurrentIndex(m.cmap.findData("viridis"))
        m.cmap.activated.emit(m.cmap.currentIndex())
        m.show_dataset(derivative)
        assert m.cmap.currentData() == "RdBu_r"
        m.show_dataset(grid(FieldKind.ANOMALY))
        assert m.cmap.currentData() == "viridis"
    finally:
        th.settings().remove(CMAP_KEY)
        th.settings().remove(SIGNED_CMAP_KEY)
        m.close()


def test_app_starts_where_matplotlib_sees_no_display(app, monkeypatch):
    """On a Linux server matplotlib reports 'headless'. The interface must still
    start after another library (PyVista) has imported pyplot."""
    import matplotlib.cbook as cbook
    import matplotlib.pyplot as plt

    from magsurvey.gui.app import create_app

    plt.switch_backend("agg")
    monkeypatch.setattr(cbook, "_get_running_interactive_framework", lambda: "headless")
    assert create_app() is app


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


def test_import_dialog_reads_an_aseg_gdf2_file_set(app, tmp_path):
    from test_aseg_gdf import STANDARD_DFN, standard_dat, write_set

    from magsurvey.gui.dialogs.import_dialog import GDF_DELIM, ImportDialog

    dat = write_set(tmp_path, "survey", STANDARD_DFN, standard_dat())
    d = ImportDialog(None, str(dat))
    assert d.sniff.format == "aseg_gdf2"
    # the layout comes from the .dfn: delimiter and header row are shown but cannot be changed
    assert d.delim.currentData() == GDF_DELIM and not d.delim.isEnabled() and not d.header.isEnabled()
    assert d.role_combos["x"].currentData() == "EASTING" and d.role_combos["field"].currentData() == "MAG"
    assert d.crs.currentText() == ""
    d.kind.setCurrentIndex(d.kind.findData("total_field"))
    assert d._check()
    # the PROJ record's CRS is entered visibly (and explained), never applied behind the user's back
    assert d.crs.currentText() == "EPSG:28355"
    assert "from the file's PROJ record" in d.report.toPlainText()
    spec = d.spec()
    assert spec.format == "aseg_gdf2" and spec.delimiter == "auto" and spec.crs == "EPSG:28355"
    assert d.import_btn.text() == "Import 5 records"
    d.close()


def test_import_dialog_flags_a_crs_contradicted_by_the_files_own_lonlat(app, tmp_path):
    import numpy as np
    import pandas as pd
    from pyproj import Transformer

    from magsurvey.gui.dialogs.import_dialog import ImportDialog

    rng = np.random.default_rng(0)
    lon, lat = 153.0 + rng.uniform(-0.05, 0.05, 120), -29.43 + rng.uniform(-0.05, 0.05, 120)
    east, north = Transformer.from_crs("EPSG:4283", "EPSG:28356", always_xy=True).transform(lon, lat)
    path = tmp_path / "mga56.csv"
    pd.DataFrame({"easting": east, "northing": north, "longitude": lon, "latitude": lat,
                  "tmi": rng.normal(0, 20, 120)}).to_csv(path, index=False)

    def checklist(d):
        items = (d.checklist.itemAt(i).widget() for i in range(d.checklist.count()))
        return [w.text() for w in items if w is not None and hasattr(w, "text") and w.text()]

    d = ImportDialog(None, str(path))
    assert d.role_combos["x"].currentData() == "easting" and d.role_combos["lon"].currentData() == "longitude"
    d.kind.setCurrentIndex(d.kind.findData("anomaly"))
    d.crs.setCurrentText("EPSG:28355")  # the wrong zone, as in two of the ASEG's example file sets
    assert d._check()
    report = d.report.toPlainText()
    assert "CHECK YOUR DECLARATION" in report and "EPSG:28356" in report
    assert "check the declaration" in d.status_title.text()
    items = checklist(d)
    assert any("do not match" in t for t in items)
    assert "Coordinates easting / northing in EPSG:28355" in items
    assert not any(t.startswith("No coordinate columns") for t in items)
    d.crs.setCurrentText("EPSG:28356")
    assert d._check()
    items = checklist(d)
    assert "x/y agree with the longitude/latitude columns in EPSG:28356" in items
    assert not any(t.startswith("No coordinate columns") for t in items)
    assert "CHECK YOUR DECLARATION" not in d.report.toPlainText()
    d.close()


def test_iaga_import_dialog_summarises_before_importing(app, tmp_path):
    import numpy as np
    from test_iaga2002 import iaga_text, xyz

    from magsurvey.gui.dialogs.iaga_import import IagaImportDialog

    x, y, z = xyz(20)
    good = tmp_path / "tst.min"
    good.write_text(iaga_text({"X": x, "Y": y, "Z": z, "F": np.full(20, 50000.0)}))
    d = IagaImportDialog(None, [str(good)])
    text = d.summary.toPlainText()
    assert d.ok.isEnabled() and text.startswith("✓ Test Station (TST)")
    assert "20 records, 2024-03-01 00:00 to 2024-03-01 00:19 UTC" in text and "scalar F" in text
    assert d.values() == {"paths": [str(good)], "time_zone": "UTC", "f_source": "auto", "name": ""}
    nof = tmp_path / "nof.min"
    nof.write_text(iaga_text({"X": x, "Y": y, "Z": z, "F": np.full(20, 99999.0)}))
    d.files.setText(str(nof))  # variation data without scalar F: refused in 'auto'
    assert not d.ok.isEnabled() and d.summary.toPlainText().startswith("✗")
    d.f_source.setCurrentIndex(d.f_source.findData("vector"))  # allowed when chosen, with a warning
    assert d.ok.isEnabled() and "⚠" in d.summary.toPlainText()
    d.files.setText(str(tmp_path / "missing.min"))
    assert not d.ok.isEnabled()
    d.close()


def test_a_large_file_is_checked_on_its_head_and_imported_in_the_background(app, tmp_path, monkeypatch):
    """The dialog checks only the head of a large file and says so; copying the raw file and the
    import itself run in background threads; the import reads every record."""
    from PySide6.QtWidgets import QDialog
    from test_aseg_gdf import write_set

    from magsurvey.gui import main_window as mw
    from magsurvey.gui.dialogs import import_dialog as idlg

    attrs = "IntrepidDatumString=GDA2020, IntrepidProjectionString=SUTM55, IntrepidCoordinateTypeString=EN"
    dfn = (f"DEFN 1 ST=RECD,RT=; line: I8: NULL=-999999, NAME=line_number\n"
           f"DEFN 2 ST=RECD,RT=; EASTING: E18.10: NULL=-9.9999999999e+32, NAME=EASTING, {attrs}\n"
           f"DEFN 3 ST=RECD,RT=; NORTHING: E18.10: NULL=-9.9999999999e+32, NAME=NORTHING, {attrs}\n"
           "DEFN 4 ST=RECD,RT=; mag: E18.10: NULL=-9.9999999999e+32, NAME=mag\nDEFN 5 ST=RECD,RT=; END DEFN\n")
    recs = [f"{1000 + k // 50:8d}{355950.0 + 10 * (k % 50):18.10E}{6480000.0 + 200 * (k // 50):18.10E}"
            f"{-40.0 + k % 7:18.10E}" for k in range(3000)]
    dat = write_set(tmp_path / "src", "ga", dfn, "\n".join(recs) + "\n")
    monkeypatch.setattr(idlg, "CHECK_BYTES", 20_000)
    d = idlg.ImportDialog(None, str(dat))
    d.kind.setCurrentIndex(d.kind.findData("anomaly"))
    assert d._check()
    text = d.report.toPlainText()
    assert "Only the first" in text and "the import reads and checks all of it" in text
    assert d.crs.currentText() == "EPSG:7855" and "from the file's field attributes" in text
    spec = d.spec()
    d.close()

    class Filled:  # the dialog, as the user left it
        def __init__(self, *args):
            pass

        def exec(self):
            return QDialog.Accepted

        def spec(self):
            return spec

    monkeypatch.setattr(mw, "ImportDialog", Filled)
    p = Project.create(tmp_path / "p", "large")
    w = mw.MainWindow()
    w.set_project(p)
    w.import_table(str(dat))
    assert w._busy and "Copy the raw file" in w.busy_label.text()  # the window is not blocked meanwhile
    end = time.time() + 30
    while time.time() < end and not (p._data["datasets"] and not w._busy):
        pump(app, 0.05)
    (did,) = list(p._data["datasets"])
    assert p.get(did).n_records == 3000  # every record, not the checked head
    assert all(p.verify_raw_files().values())
    w.close()


def test_import_dialog_chooses_the_columns_to_import(app, tmp_path):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QListWidget
    from test_aseg_gdf import STANDARD_DFN, standard_dat, write_set

    from magsurvey.gui.dialogs.import_dialog import ImportDialog
    from magsurvey.io.tabular import read_table

    dat = write_set(tmp_path, "survey", STANDARD_DFN, standard_dat())
    d = ImportDialog(None, str(dat))
    assert d.cols_btn.text() == "Columns to import: all 10" and d.spec().columns is None
    roles = {cb.currentData() for cb in d.role_combos.values() if cb.currentData()}
    assert {"EASTING", "NORTHING", "MAG"} <= roles

    def keep_tag_only():
        dlg = d._columns_dialog
        lst = dlg.findChild(QListWidget)
        for i in range(lst.count()):
            it = lst.item(i)
            col = it.data(Qt.UserRole)
            if col in roles:  # columns with a role cannot be unticked
                assert it.checkState() == Qt.Checked and not it.flags() & Qt.ItemIsEnabled
            else:
                it.setCheckState(Qt.Checked if col == "TAG" else Qt.Unchecked)
        dlg.accept()

    QTimer.singleShot(0, keep_tag_only)
    d._choose_columns()
    spec = d.spec()
    assert set(spec.columns) == roles | {"TAG"}
    assert d.cols_btn.text() == f"Columns to import: {len(roles) + 1} of 10"
    d.kind.setCurrentIndex(d.kind.findData("total_field"))
    assert d._check()
    ds, _ = read_table(d.spec())
    assert set(ds.data.columns) - {"_source_line"} == roles | {"TAG"}
    d.close()


def test_3d_view_draws_relief_euler_depths_and_survey_heights(app, airborne_project, tmp_path):
    """The 3D tab draws a grid as relief; with Euler results made from the grid it
    also offers the depth view, and an Euler dataset opens straight in it. A grid
    without Euler results offers the relief only, a survey its readings, and a
    dataset without positions a message (it must never break the selection)."""
    from PySide6.QtCore import Qt

    import magsurvey.gui.main_window as mw
    from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, SurveyDataset
    import pandas as pd

    from magsurvey.gui.widgets.view3d import READINGS, RELIEF, SCENE

    p, imp, g = airborne_project
    eu = p.run("interpretation.euler", {"grid": g.id}, {"structural_index": 3.0, "window": 10,
                                                        "observation_height": 80.0}).output
    plain = p.run("transforms.upward_continuation", {"grid": g.id}, {"height": 100.0}).output
    base = SurveyDataset(data=pd.DataFrame({"t": pd.date_range("2024-01-01", periods=5, freq="min"),
                                            "F": [48000.0, 48001.0, 48002.0, 48001.0, 48000.0]}),
                         roles=ColumnRoles(time="t", field="F"),
                         meta=DatasetMeta(name="base", field_kind=FieldKind.TOTAL_FIELD))
    w = mw.MainWindow()
    w.set_project(Project.open(p.root))
    w.show()
    pump(app)

    def select(did):
        items = w.tree.findItems("*", Qt.MatchWildcard | Qt.MatchRecursive)
        w.tree.setCurrentItem(next(i for i in items if i.data(0, Qt.UserRole) == did))
        pump(app, 0.4)

    select(g.id)
    w.show_tab(5)
    pump(app, 0.5)
    v = w.view3d
    modes = [v.mode.itemText(i) for i in range(v.mode.count())]
    assert modes == [RELIEF, SCENE] and v.mode.isEnabled() and v.mode.currentText() == RELIEF
    ax = v.fig.axes[0]
    assert ax.name == "3d" and ax.collections  # the surface
    assert v.exag.value() == 1.0 and "of the larger side" in v.hint.text()
    # a rotated view keeps its angle when the colour map changes; the reset button restores the default
    v.fig.axes[0].view_init(50, 10)
    v.cmap.setCurrentText("cividis")
    pump(app, 0.5)
    ax3 = next(a for a in v.fig.axes if a.name == "3d")
    assert (round(ax3.elev), round(ax3.azim)) == (50, 10)
    v._reset_view()
    ax3 = next(a for a in v.fig.axes if a.name == "3d")
    assert (round(ax3.elev), round(ax3.azim)) == (35, -60)
    v.mode.setCurrentText(SCENE)
    pump(app, 0.6)
    assert "Euler depth estimate" in v.hint.text() and "observation height (80" in v.hint.text()
    assert v.exag.value() >= 1.0  # chosen so that the depths are readable, and stated in the hint
    assert f"× {v.exag.value():g}" in v.hint.text()
    out = tmp_path / "view.png"
    v.export(str(out), dpi=60)  # print style, whatever the theme
    assert out.stat().st_size > 5_000
    select(eu.id)
    assert v.mode.currentText() == SCENE and not v.mode.isEnabled()
    select(plain.id)  # no Euler results: the relief only
    assert [v.mode.itemText(i) for i in range(v.mode.count())] == [RELIEF] and not v.mode.isEnabled()
    select(imp.id)  # a survey: its readings at their elevations (none mapped here: height 0, said so)
    assert v.mode.currentText() == READINGS
    assert v.fig.axes[0].name == "3d" and "No elevation column" in v.hint.text()
    assert v.cmap.currentText() == mw.MapView.default_cmap(imp)
    # a narrow window: the toolbar wraps instead of cutting the view's name
    w.resize(1000, 700)
    pump(app, 0.4)
    assert v._two_rows  # (widths depend on the fonts installed; checked on screenshots)
    # a dataset without positions: a message, no exception
    v.show_dataset(base, None)
    pump(app, 0.3)
    assert not any(getattr(a, "name", "") == "3d" for a in v.fig.axes)
    w.close()


def test_results_dialog_shows_the_variogram_of_a_kriging(app, airborne_project):
    from PySide6.QtWidgets import QTabWidget

    from magsurvey.core.operations import get_operation
    from magsurvey.gui.dialogs.results import ResultsDialog, Stat

    p, imp, g = airborne_project
    res = p.run("gridding.kriging", {"survey": imp.id}, {"cell_size": 100.0, "blank_distance": 300.0})
    assert len(res.outputs) == 2
    dlg = ResultsDialog(get_operation("gridding.kriging"), res)
    assert len(dlg.findChildren(Stat)) == 4  # range, nugget, cross-validation error and calibration
    tabs = dlg.findChild(QTabWidget)
    assert "Variogram" in [tabs.tabText(i) for i in range(tabs.count())]
    dlg.close()
