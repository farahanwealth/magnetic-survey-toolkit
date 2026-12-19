"""Section editor: model a profile with bodies drawn in a vertical section.

Above, the readings with the calculated anomaly; below, the section with the bodies. A
body's corners are dragged with the mouse and the anomaly follows at once. The bodies'
susceptibility, position or shape can be fitted to the readings. The calculation is that of
:mod:`magsurvey.modelling.profile_model`; *Save* runs the operation
``modelling.profile_model`` with the model as drawn, so that the result is stored in the
project with its history, like every other step.
"""

from __future__ import annotations

import json
from dataclasses import replace

import matplotlib
import numpy as np
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLineEdit,
    QListWidget, QMenu, QScrollArea, QSizePolicy, QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from magsurvey.core.dataset import FieldKind, SurveyDataset
from magsurvey.core.errors import MagSurveyError, ParameterError
from magsurvey.gui import theme as th
from magsurvey.gui.widgets.common import button, label, refresh_icons, section, tool
from magsurvey.gui.workers import Worker
from magsurvey.modelling.bodies import InducingField, Magnetization
from magsurvey.modelling.profile_model import SectionBody, SectionModel, fit_model, rms, starting_body
from magsurvey.viz.sections import SectionLook, default_depth, draw_section

FITS = (("susceptibility", "Susceptibility"), ("position", "Position and susceptibility"), ("shape", "Shape and susceptibility"))
HINT = ("Drag a corner to change a body, or its inside to move it. Double-click an edge to add a corner; right-click a "
        "corner to remove it.")


class NumberEdit(QLineEdit):
    """A number field: emits ``changed(value)`` when a valid new value is entered; None if left empty."""

    changed = Signal(object)

    def __init__(self, tip: str = "", empty: str | None = None, lo: float = -np.inf, hi: float = np.inf):
        super().__init__()
        self._lo, self._hi, self._empty = lo, hi, empty
        self._value: float | None = None
        if empty is not None:
            self.setPlaceholderText(empty)
        self.setToolTip(tip)
        self.setMinimumWidth(44)
        self.editingFinished.connect(self._done)

    def value(self) -> float | None:
        return self._value

    def set_value(self, v: float | None) -> None:
        self._value = None if v is None else float(v)
        self.setText("" if v is None else f"{v:.6g}")
        self.setStyleSheet("")

    def _done(self) -> None:
        t = self.text().strip().replace(",", ".")
        try:
            v = None if t == "" and self._empty is not None else float(t)
            ok = v is None or self._lo <= v <= self._hi
        except ValueError:
            ok, v = False, None
        if not ok:
            self.set_value(self._value)  # back to the last valid value
            return
        if v != self._value and not (v is not None and self._value is not None and t == f"{self._value:.6g}"):
            self._value = v
            self.changed.emit(v)


class SectionView(QWidget):
    #: (dataset id, parameters of modelling.profile_model)
    save_requested = Signal(str, dict)
    message = Signal(str, str)  # text, level

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fig = Figure(figsize=(8, 6), constrained_layout=True)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setFocusPolicy(Qt.ClickFocus)
        self.nav = NavigationToolbar2QT(self.canvas, self)
        self.nav.hide()
        self.pool = QThreadPool.globalInstance()
        self._workers: set = set()
        self._ds: SurveyDataset | None = None
        self._project = None
        self._pending = False  # a dataset chosen while the tab is hidden: loaded when it is shown
        self.profile = None
        self.up: np.ndarray | None = None
        self.model: SectionModel | None = None
        self.selected = 0
        self._undo: list[SectionModel] = []
        self._redo: list[SectionModel] = []
        self._drag = None  # (what, body index, vertex index, start point, body at the start)
        self._drawing: list[tuple[float, float]] | None = None
        self._limits = None
        self._busy = False
        self._filling = False
        self._text = ""
        self._cache: dict = {}
        self._build_bar()
        self._build_panel()
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.canvas, 1)
        self.hint = label(HINT, "faint", wrap=True)
        ll.addWidget(self.hint)
        self.split = QSplitter()
        self.split.addWidget(left)
        self.split.addWidget(self.panel)
        self.split.setStretchFactor(0, 1)
        self.split.setCollapsible(0, False)
        self.split.setSizes([720, 280])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(self.bar)
        lay.addWidget(self.split, 1)
        self.canvas.mpl_connect("button_press_event", self._press)
        self.canvas.mpl_connect("motion_notify_event", self._move)
        self.canvas.mpl_connect("button_release_event", self._release)
        self.canvas.mpl_connect("key_press_event", self._key)
        th.manager().changed.connect(lambda _t: (refresh_icons(self.bar), self.redraw()))
        self.show_nothing()

    # ============================================================== building
    def _build_bar(self) -> None:
        self.line = QComboBox()
        self.line.setMinimumContentsLength(6)
        self.line.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.line.setToolTip("The survey line to model")
        self.line.currentIndexChanged.connect(self._line_chosen)
        self.line_label = label("Line", "muted")
        self.add_btn = QToolButton()
        self.add_btn.setText("Add body")
        self.add_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.add_btn.setToolTip("Put a new body in the section")
        self.add_btn.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(self.add_btn)
        for text, slot in (("Block", lambda: self.add_shape("block")), ("Dipping dyke", lambda: self.add_shape("dyke")),
                           ("Flat sheet (sill)", lambda: self.add_shape("sill")),
                           ("Draw corner by corner…", self.start_drawing)):
            m.addAction(text).triggered.connect(lambda _=False, s=slot: s())
        self.add_btn.setMenu(m)
        self.copy_btn = tool("layers", "Duplicate the selected body")
        self.copy_btn.clicked.connect(self.duplicate)
        self.delete_btn = tool("trash", "Remove the selected body")
        self.delete_btn.clicked.connect(self.delete_body)
        self.undo_btn = tool("back", "Undo the last change")
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn = tool("chevron-right", "Redo")
        self.redo_btn.clicked.connect(self.redo)
        self.fit_what = QComboBox()
        for key, text in FITS:
            self.fit_what.addItem(text, key)
        self.fit_what.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fit_what.setMinimumContentsLength(10)
        self.fit_what.setToolTip("What the fit may change. Susceptibility alone has one best answer; the shape has "
                                 "many, and the one nearest to your drawing is chosen.")
        self.fit_btn = button("Fit", "primary")
        self.fit_btn.setToolTip("Change the model so that the calculated anomaly follows the readings")
        self.fit_btn.clicked.connect(self.fit)
        self.zoom_btn = tool("zoom", "Zoom to a rectangle", checkable=True)
        self.zoom_btn.clicked.connect(self._zoom)
        home = tool("home", "Show the whole section")
        home.clicked.connect(self.reset_view)
        self.figure_btn = tool("save", "Save the figure")
        self.figure_btn.clicked.connect(self._save_figure)
        self.save_btn = button("Save model", icon="check")
        self.save_btn.setToolTip("Store this model in the project, with the calculated anomaly and the misfit")
        self.save_btn.clicked.connect(self.save)
        self.bar = QWidget()
        h = QHBoxLayout(self.bar)
        h.setContentsMargins(8, 6, 8, 2)
        h.setSpacing(5)
        for w in (self.line_label, self.line, self.add_btn, self.copy_btn, self.delete_btn, self.undo_btn, self.redo_btn):
            h.addWidget(w)
        h.addStretch(1)
        for w in (home, self.zoom_btn, self.figure_btn, self.save_btn):
            h.addWidget(w)

    def _build_panel(self) -> None:
        self.panel = QScrollArea()
        self.panel.setWidgetResizable(True)
        self.panel.setFrameShape(QFrame.NoFrame)
        self.panel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.panel.setMinimumWidth(260)
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 6, 10, 10)
        v.setSpacing(6)
        self.misfit = label("", "cardtitle", wrap=True)
        v.addWidget(self.misfit)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.fit_what, 1)
        row.addWidget(self.fit_btn)
        v.addLayout(row)

        v.addWidget(section("Bodies"))
        self.bodies = QListWidget()
        self.bodies.setSelectionMode(QAbstractItemView.SingleSelection)
        self.bodies.setFixedHeight(84)
        self.bodies.currentRowChanged.connect(self._select)
        v.addWidget(self.bodies)
        self.name = QLineEdit()
        self.name.editingFinished.connect(self._rename)
        self.chi = NumberEdit("Magnetic susceptibility (SI)", lo=-1.0, hi=50.0)
        self.left = NumberEdit("How far the body goes on to the left of the profile, along strike. Empty = without end.",
                               "no end")
        self.right = NumberEdit("How far the body goes on to the right of the profile, along strike. Empty = without end.",
                                "no end")
        self.rem = NumberEdit("Remanent magnetisation (A/m); 0 = induced only", lo=0.0)
        self.rem_inc = NumberEdit("Inclination of the remanent magnetisation (degrees, positive down)", lo=-90, hi=90)
        self.rem_dec = NumberEdit("Declination of the remanent magnetisation (degrees east of north)", lo=-180, hi=360)
        self.fixed = QCheckBox("Hold fixed in a fit")
        for w, f in ((self.chi, lambda x: self._set_mag(susceptibility=x)), (self.rem, lambda x: self._set_mag(remanent_intensity=x)),
                     (self.rem_inc, lambda x: self._set_mag(remanent_inclination=x)),
                     (self.rem_dec, lambda x: self._set_mag(remanent_declination=x)),
                     (self.left, lambda x: self._set_body(left=x)), (self.right, lambda x: self._set_body(right=x))):
            w.changed.connect(f)
        self.fixed.toggled.connect(lambda on: self._set_body(fixed=on))
        g = QGridLayout()
        g.setHorizontalSpacing(6)
        g.setVerticalSpacing(5)
        for r, (text, ws) in enumerate((("Name", (self.name,)), ("Susceptibility", (self.chi,)),
                                        ("Left, right end", (self.left, self.right)), ("Remanence [A/m]", (self.rem,)),
                                        ("its incl., decl.", (self.rem_inc, self.rem_dec)))):
            g.addWidget(label(text, "muted"), r, 0)
            if len(ws) == 1:
                g.addWidget(ws[0], r, 1, 1, 2)
            else:
                g.addWidget(ws[0], r, 1)
                g.addWidget(ws[1], r, 2)
        v.addLayout(g)
        v.addWidget(self.fixed)
        self.corners = QTableWidget(0, 2)
        self.corners.setHorizontalHeaderLabels(["Distance", "Depth"])
        self.corners.horizontalHeader().setStretchLastSection(True)
        self.corners.verticalHeader().setDefaultSectionSize(22)
        self.corners.setMinimumHeight(120)
        self.corners.setToolTip("The corners of the selected body; type a number to place one exactly")
        self.corners.itemChanged.connect(self._corner_typed)
        v.addWidget(self.corners)

        v.addWidget(section("Survey"))
        self.height = NumberEdit("Height of the sensor above depth zero", lo=0.0)
        self.elev = QComboBox()
        self.elev.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.elev.setMinimumContentsLength(8)
        self.elev.setToolTip("Use this if the sensor's elevation varies along the line (airborne, or rough ground)")
        self.inten = NumberEdit("Strength of the main field (nT)", lo=1000, hi=80000)
        self.inc = NumberEdit("Inclination of the main field (degrees, positive down)", lo=-90, hi=90)
        self.dec = NumberEdit("Declination of the main field (degrees east of north)", lo=-180, hi=360)
        self.strike = NumberEdit("Strike of the bodies, degrees from north. Empty = at right angles to the profile.",
                                 "at right angles", lo=-360, hi=360)
        for w in (self.height, self.inten, self.inc, self.dec, self.strike):
            w.changed.connect(self._survey_changed)
        self.elev.activated.connect(self._survey_changed)
        f = QFormLayout()
        f.setVerticalSpacing(5)
        for text, w in (("Main field [nT]", self.inten), ("Inclination [°]", self.inc), ("Declination [°]", self.dec),
                        ("Sensor height", self.height), ("Elevation column", self.elev), ("Strike [°]", self.strike)):
            f.addRow(label(text, "muted"), w)
        v.addLayout(f)
        self.field_note = label("", "faint", wrap=True)
        v.addWidget(self.field_note)

        v.addWidget(section("Regional"))
        self.reg0 = NumberEdit("Constant (nT)")
        self.reg1 = NumberEdit("Slope (nT per 1000 length units)")
        self.reg0.changed.connect(lambda x: self._set_regional(0, x))
        self.reg1.changed.connect(lambda x: self._set_regional(1, x / 1000))
        self.fit_reg = QCheckBox("Fit it with the bodies")
        self.fit_reg.setChecked(True)
        r = QHBoxLayout()
        r.addWidget(self.reg0)
        r.addWidget(self.reg1)
        v.addWidget(label("Constant [nT], slope [nT per km]", "muted", wrap=True))
        v.addLayout(r)
        v.addWidget(self.fit_reg)
        self.report = label("", "muted", wrap=True, selectable=True)
        v.addWidget(self.report)
        v.addStretch(1)
        self.panel.setWidget(body)

    # ============================================================== data
    def show_nothing(self, text: str = "") -> None:
        self._ds = self.profile = self.model = None
        self._pending = False
        self._text = text or ("Select a survey line dataset to model it: draw bodies in a section and compare their "
                              "anomaly with the readings. For a grid, first draw a profile on the Map tab.")
        self._sync()
        self.redraw()

    def show_dataset(self, ds, project=None) -> None:
        self._project = project
        if not isinstance(ds, SurveyDataset):
            self.show_nothing("Draw a profile across this grid on the Map tab, then choose 'Model this profile' there."
                              if getattr(ds, "kind", "") == "grid" else "")
            return
        why = ""
        if not (ds.has("x") and ds.has("y") and ds.has("field")):
            why = "Modelling needs projected positions (x and y) and a field column."
        elif ds.meta.xy_unit == "degree":
            why = "This dataset is in degrees. Run 'Project coordinates' first: the section needs lengths."
        elif ds.meta.field_unit != "nT":
            why = f"Modelling needs a total-field anomaly in nT; these values are in '{ds.meta.field_unit or 'no unit'}'."
        elif ds.meta.field_kind is FieldKind.TOTAL_FIELD:
            why = ("These readings still contain the main field. Remove it first (Correct ▸ IGRF removal): otherwise it "
                   "would be modelled as rock.")
        if why:
            self.show_nothing(why)
            return
        self._ds = ds
        self._pending = True
        if self.isVisible():
            self._load()

    def showEvent(self, ev):  # noqa: N802
        super().showEvent(ev)
        if self._pending:
            self._load()

    def _load(self) -> None:
        """Fill the controls from the dataset and take its first line."""
        from magsurvey.guidance import field_direction

        self._pending = False
        ds = self._ds
        stored = ds.meta.extra.get("section_model")
        self._filling = True
        self.line.blockSignals(True)
        self.line.clear()
        if ds.has("line"):
            self.line.addItems(list(dict.fromkeys(str(v) for v in ds.line_ids())))
        self.line.blockSignals(False)
        self.elev.clear()
        self.elev.addItem("(constant height)", None)
        for c in ds.data.columns:
            if pd.api.types.is_numeric_dtype(ds.data[c]) and not c.startswith("qc_"):
                self.elev.addItem(str(c), str(c))
        note, height = "", ds.meta.survey.get("sensor_height_m")
        inten, inc, dec = 50000.0, 60.0, 0.0
        if stored:
            inten, inc, dec = stored["field"]
            note = "From the saved model."
        else:
            fd = None
            if self._project is not None:
                try:
                    fd = field_direction(self._project, ds.id)
                    height = height or self._project.survey.get("sensor_height_m")
                except Exception:  # noqa: BLE001 - only a convenience
                    fd = None
            if fd:
                inc, dec = round(fd["inclination"], 2), round(fd["declination"], 2)
                inten = round(fd.get("intensity") or inten, 0)
                note = f"Direction from {fd['source']}." + ("" if fd.get("intensity") else " Check the intensity.")
            else:
                note = ("⚠ 50 000 nT, 60°, 0° are only placeholders. Enter the main field of your survey: run 'IGRF "
                        "field parameters' to get it. A wrong direction gives wrong bodies.")
        self.field_note.setText(note)
        for w, val in ((self.inten, inten), (self.inc, inc), (self.dec, dec), (self.strike, (stored or {}).get("strike"))):
            w.set_value(val)
        if stored:  # heights above the datum are stored with the readings
            self.height.set_value(stored.get("height") or 1.0)
            self.elev.setCurrentIndex(max(self.elev.findData("sensor_height"), 0))
        else:
            try:
                self.height.set_value(float(height))
            except (TypeError, ValueError):
                self.height.set_value(1.0)
        self._filling = False
        self._take_line(stored)

    def _line_chosen(self, *_):
        if not self._filling and self._ds is not None:
            self._take_line(None)

    def _take_line(self, stored) -> None:
        from magsurvey.ops_model import profile_of

        self._undo, self._redo, self._drawing, self._drag, self._limits = [], [], None, None, None
        self.selected = 0
        self._cache.clear()
        self.report.setText("")
        try:
            self.profile, _ = profile_of(self._ds, self.line.currentText() or None)
            self._heights()
            if stored:
                data = {k: stored[k] for k in ("bodies", "regional", "strike") if k in stored}
                self.model = SectionModel.from_dict(data, self._inducing(), self.profile.azimuth)
            else:
                base = float(np.median(self.profile.observed))
                first = starting_body(self.profile.distance, self.profile.observed, self.up)
                self.model = SectionModel((first,), self._inducing(), self.profile.azimuth, self.strike.value(), (base, 0.0))
        except (MagSurveyError, ValueError) as exc:
            ds = self._ds
            self.show_nothing(str(exc))
            self._ds = ds  # another line may still work
            self._sync()
            return
        self._sync()
        self.redraw()

    def _inducing(self) -> InducingField:
        return InducingField(self.inten.value(), self.inc.value(), self.dec.value())

    def _height_settings(self) -> dict:
        """The sensor-height parameters of the operation for the current controls."""
        col = self.elev.currentData()
        zero = 0.0 if self._ds is not None and "section_model" in self._ds.meta.extra and col == "sensor_height" else None
        return {"height": self.height.value(), "elevation_column": col, "datum_elevation": zero}

    def _heights(self) -> None:
        from magsurvey.ops_model import sensor_heights

        h = self._height_settings()
        self.up, _ = sensor_heights(self._ds, self.profile.rows, h["height"], h["elevation_column"], h["datum_elevation"])

    def _survey_changed(self, *_):
        if self._filling or self.model is None:
            return
        try:
            self._heights()
            new = replace(self.model, inducing=self._inducing(), strike=self.strike.value())
        except (MagSurveyError, ValueError) as exc:
            self.message.emit(str(exc), "warn")
            self._fill_survey()
            return
        self._cache.clear()
        self._change(new)

    # ============================================================== calculation
    def _parts(self, model: SectionModel | None = None) -> list[np.ndarray]:
        """Each body's anomaly, calculated again only for bodies whose outline or ends changed."""
        model = model or self.model
        p, out, keep = self.profile, [], {}
        for b in model.bodies:
            m = b.magnetization
            key = (b.vertices, b.left, b.right, m.remanent_intensity, m.remanent_inclination, m.remanent_declination,
                   model.strike, model.inducing)
            if key not in self._cache:
                self._cache[key] = model._response(b, p.distance, self.up, p.offset)
            keep[key] = self._cache[key]
            g, r = keep[key]
            out.append(m.susceptibility * g + r)
        self._cache = keep
        return out

    def calculated(self) -> np.ndarray:
        return self.model.regional_values(self.profile.distance) + sum(self._parts(), np.zeros_like(self.profile.distance))

    # ============================================================== changing the model
    def _change(self, model: SectionModel, remember: bool = True) -> bool:
        """Accept a new model if it can be calculated."""
        old = self.model
        self.model = model
        try:
            self._parts()
        except ValueError:
            self.model = old
            self.message.emit("A body may not reach the sensor.", "warn")
            self._sync()
            self.redraw()
            return False
        if remember and model != old:
            self._undo.append(old)
            del self._undo[:-100]
            self._redo.clear()
        self._sync()
        self.redraw()
        return True

    def _with_body(self, i: int, body: SectionBody) -> SectionModel:
        b = list(self.model.bodies)
        b[i] = body
        return replace(self.model, bodies=tuple(b))

    def current_body(self) -> SectionBody | None:
        if self.model is None or not 0 <= self.selected < len(self.model.bodies):
            return None
        return self.model.bodies[self.selected]

    def _set_body(self, **changes) -> None:
        b = self.current_body()
        if self._filling or b is None:
            return
        try:
            self._change(self._with_body(self.selected, replace(b, **changes)))
        except ParameterError as exc:
            self.message.emit(str(exc), "warn")
            self._sync()

    def _set_mag(self, **changes) -> None:
        b = self.current_body()
        if b is not None:
            self._set_body(magnetization=replace(b.magnetization, **changes))

    def _set_regional(self, i: int, value: float) -> None:
        if self._filling or self.model is None:
            return
        r = list(self.model.regional)
        r[i] = value
        self._change(replace(self.model, regional=tuple(r)))

    def _rename(self) -> None:
        b, new = self.current_body(), self.name.text().strip()
        if self._filling or b is None or new == b.name:
            return
        if not new or new in [o.name for o in self.model.bodies]:
            self.message.emit("Each body needs a name of its own.", "warn")
            self._sync()
            return
        self._set_body(name=new)

    def _new_name(self, stem: str) -> str:
        names = {b.name for b in self.model.bodies}
        k = 1
        while f"{stem} {k}" in names:
            k += 1
        return f"{stem} {k}"

    def add_shape(self, kind: str) -> None:
        if self.model is None:
            return
        (d0, d1), depth = self._view_range(), self._depth_range()
        c, w, top = 0.5 * (d0 + d1), (d1 - d0) / 12, 0.2 * depth
        if kind == "block":
            v = ((c - w, top), (c + w, top), (c + w, top + 0.35 * depth), (c - w, top + 0.35 * depth))
        elif kind == "dyke":
            run = 0.6 * depth / np.tan(np.deg2rad(60))
            v = ((c - w / 4, top), (c + w / 4, top), (c + w / 4 + run, top + 0.6 * depth), (c - w / 4 + run, top + 0.6 * depth))
        else:
            v = ((c - 2.5 * w, top), (c + 2.5 * w, top), (c + 2.5 * w, top + 0.08 * depth), (c - 2.5 * w, top + 0.08 * depth))
        self._add(SectionBody(self._new_name(kind), v, Magnetization(0.01)))

    def _add(self, body: SectionBody) -> None:
        self.selected = len(self.model.bodies)
        if not self._change(replace(self.model, bodies=self.model.bodies + (body,))):
            self.selected = max(0, len(self.model.bodies) - 1)

    def duplicate(self) -> None:
        b = self.current_body()
        if b is not None:
            d0, d1 = self._view_range()
            self._add(replace(b.moved(0.06 * (d1 - d0), 0.0), name=self._new_name(b.name.rstrip("0123456789 ") or "body")))

    def delete_body(self) -> None:
        b = self.current_body()
        if b is None:
            return
        bodies = tuple(o for i, o in enumerate(self.model.bodies) if i != self.selected)
        self.selected = max(0, self.selected - 1)
        self._change(replace(self.model, bodies=bodies))

    def undo(self) -> None:
        if self._undo:
            self._redo.append(self.model)
            self._restore(self._undo.pop())

    def redo(self) -> None:
        if self._redo:
            self._undo.append(self.model)
            self._restore(self._redo.pop())

    def _restore(self, model: SectionModel) -> None:
        self.model = model
        self._fill_survey()
        self._sync()
        self.redraw()

    def _fill_survey(self) -> None:
        """Show the model's main field and strike (after undo)."""
        m = self.model
        for w, v in ((self.inten, m.inducing.intensity_nt), (self.inc, m.inducing.inclination),
                     (self.dec, m.inducing.declination), (self.strike, m.strike)):
            w.set_value(v)

    # ============================================================== fitting
    def fit(self) -> None:
        if self.model is None or self._busy:
            return
        if not self.model.bodies:
            self.message.emit("Add a body first.", "warn")
            return
        p, mode, start = self.profile, self.fit_what.currentData(), self.model
        step = slice(None, None, max(1, p.distance.size // 2000))
        regional = self.fit_reg.isChecked()

        def run(progress=None):
            return fit_model(start, p.distance[step], p.observed[step], self.up[step], offset=p.offset[step], mode=mode,
                             fit_regional=regional)

        w = Worker(run)
        self._workers.add(w)
        w.setAutoDelete(False)
        w.signals.finished.connect(lambda r, w=w: (self._workers.discard(w), self._fitted(start, r)))
        w.signals.failed.connect(lambda msg, _tb, w=w: (self._workers.discard(w), self._set_busy(False),
                                                        self.message.emit(msg, "warn")))
        self._set_busy(True)
        self.pool.start(w)

    def _set_busy(self, on: bool) -> None:
        self._busy = on
        self.fit_btn.setText("Fitting…" if on else "Fit")
        self._sync()

    def _fitted(self, start: SectionModel, r) -> None:
        self._set_busy(False)
        if self.model is not start:  # the line or the model was changed meanwhile
            self.message.emit("The model was changed during the fit; its result was not used.", "info")
            return
        self._change(r.model)
        lines = [f"Misfit {r.rms_before:.3g} → {r.rms:.3g} nT."]
        if r.uncertainty:
            lines.append("Standard deviation from the scatter of the readings (for these shapes only):")
            lines += [f"• {k}: ± {v:.2g}" for k, v in r.uncertainty.items()]
        if r.trade_offs:
            lines.append("Hardly told apart by the readings: " + "; ".join(r.trade_offs) + ".")
        if r.at_limit:
            lines.append(f"Susceptibility on its limit: {', '.join(r.at_limit)}. Its place, shape or magnetisation "
                         "direction does not suit the readings.")
        if not r.converged:
            lines.append("The fit had not settled yet: fit again.")
        if r.mode == "shape":
            lines.append("Of all shapes that fit, this is one close to your drawing. Others fit equally well.")
        self.report.setText("\n".join(lines))

    def save(self) -> None:
        if self.model is None or self._ds is None or not self.model.bodies:
            return
        i = self.model.inducing
        self.save_requested.emit(self._ds.id, {
            "line": self.line.currentText(), "model": json.dumps(self.model.to_dict(), ensure_ascii=False),
            "field_intensity": i.intensity_nt, "field_inclination": i.inclination, "field_declination": i.declination,
            **self._height_settings(), "fit": "none", "fit_regional": False})

    # ============================================================== panel
    def _sync(self) -> None:
        """Show the state of the model in the controls."""
        on = self.model is not None
        b = self.current_body()
        self._filling = True
        self.panel.setEnabled(on and not self._busy)
        for w in (self.add_btn, self.save_btn, self.fit_btn, self.fit_what, self.figure_btn, self.zoom_btn):
            w.setEnabled(on and not self._busy)
        self.save_btn.setEnabled(on and bool(self.model.bodies) and not self._busy)
        for w in (self.copy_btn, self.delete_btn):
            w.setEnabled(b is not None and not self._busy)
        self.undo_btn.setEnabled(bool(self._undo) and not self._busy)
        self.redo_btn.setEnabled(bool(self._redo) and not self._busy)
        several = self._ds is not None and self.line.count() > 0
        self.line.setVisible(several)
        self.line_label.setVisible(several)
        self.hint.setVisible(on)
        self.panel.setVisible(on)
        self.bar.setVisible(on or several)
        self.bodies.blockSignals(True)
        self.bodies.clear()
        if on:
            for o in self.model.bodies:
                self.bodies.addItem(f"{o.name}   ·   {o.magnetization.susceptibility:.4g} SI" + ("   ·   fixed" if o.fixed else ""))
            self.bodies.setCurrentRow(self.selected if b is not None else -1)
        self.bodies.blockSignals(False)
        edits = (self.name, self.chi, self.left, self.right, self.rem, self.rem_inc, self.rem_dec, self.fixed, self.corners)
        for w in edits:
            w.setEnabled(b is not None)
        self.corners.blockSignals(True)
        if b is not None:
            m = b.magnetization
            self.name.setText(b.name)
            for w, val in ((self.chi, m.susceptibility), (self.left, b.left), (self.right, b.right),
                           (self.rem, m.remanent_intensity), (self.rem_inc, m.remanent_inclination),
                           (self.rem_dec, m.remanent_declination)):
                w.set_value(val)
            self.fixed.setChecked(b.fixed)
            self.corners.setRowCount(len(b.vertices))
            for r, (d, z) in enumerate(b.vertices):
                for c, val in enumerate((d, z)):
                    self.corners.setItem(r, c, QTableWidgetItem(f"{val:.1f}"))
        else:
            self.name.clear()
            self.corners.setRowCount(0)
        self.corners.blockSignals(False)
        if on:
            self.reg0.set_value(self.model.regional[0])
            self.reg1.set_value(1000 * self.model.regional[1])
            m = rms(self.profile.observed - self.calculated())
            amp = float(np.ptp(self.profile.observed)) or 1.0
            self.misfit.setText(f"Misfit (RMS): {m:.3g} nT, {100 * m / amp:.1f} % of the range")
        else:
            self.misfit.setText("")
        self._filling = False

    def _select(self, row: int) -> None:
        if not self._filling and row >= 0:
            self.selected = row
            self._sync()
            self.redraw()

    def _corner_typed(self, item) -> None:
        b = self.current_body()
        if self._filling or b is None:
            return
        try:
            v = b.xz.copy()
            v[item.row(), item.column()] = float(item.text().replace(",", "."))
            self._change(self._with_body(self.selected, replace(b, vertices=tuple(map(tuple, v)))))
        except (ParameterError, ValueError) as exc:
            self.message.emit(str(exc), "warn")
            self._sync()

    # ============================================================== drawing
    def _depth_range(self) -> float:
        return self._limits[1] if self._limits else default_depth(self.model, self.profile.length)

    def _view_range(self) -> tuple[float, float]:
        return self._limits[0] if self._limits else (float(self.profile.distance[0]), float(self.profile.distance[-1]))

    def reset_view(self) -> None:
        self._limits = None
        self.redraw()

    def redraw(self, *_):
        t = th.current()
        with matplotlib.rc_context(th.mpl_rc(t)):
            self.fig.clear()
            self.fig.set_facecolor(t.surface)
            if self.model is None:
                ax = self.fig.add_subplot(111)
                ax.set_facecolor(t.surface)
                ax.set_axis_off()
                ax.text(0.5, 0.5, self._text, ha="center", va="center", color=t.text_faint, fontsize=10.5, wrap=True)
                self.ax_data = self.ax_sec = None
            else:
                self._paint(self.fig, t, handles=True)
        self.canvas.draw_idle()

    def _paint(self, fig, t, handles: bool) -> None:
        p = self.profile
        line = f", line {self.line.currentText()}" if self.line.currentText() else ""
        look = SectionLook(t.text, t.text_muted, t.text_faint, t.text, t.border_strong, t.surface, t.dark)
        self.ax_data, self.ax_sec = draw_section(
            fig, self.model, p.distance, p.observed, self.up, self._parts(), title=self._ds.name.split(" | ")[-1] + line,
            length_unit=self._unit(), depth=self._depth_range(), view=self._view_range(),
            selected=self.selected if handles else None, sketch=self._drawing if handles else None, look=look)
        self._exaggeration_text(self.ax_sec, t)

    def _unit(self) -> str:
        return {"metre": "m", "unknown": "units"}.get(self._ds.meta.xy_unit, self._ds.meta.xy_unit)

    def _exaggeration_text(self, sec, t) -> None:
        """How many times the section is stretched vertically, as a label."""
        w, h = self.fig.get_size_inches()
        (d0, d1), (z1, z0) = sec.get_xlim(), sec.get_ylim()
        box = sec.get_position()
        v = (box.height * h / max(abs(z1 - z0), 1e-9)) / (box.width * w / max(abs(d1 - d0), 1e-9))
        sec.text(0.995, 0.02, f"vertical × {v:.2g}", transform=sec.transAxes, ha="right", va="bottom", fontsize=7.5,
                 color=t.text_faint)

    def _save_figure(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save the section", "section.png",
                                              "PNG (*.png);;SVG (*.svg);;PDF (*.pdf)")
        if path:
            self.export(path)

    def export(self, path: str, dpi: int = 300) -> None:
        """Save profile and section in the print style (light theme)."""
        t = th.THEMES["light"]
        keep = self.ax_data, self.ax_sec
        with matplotlib.rc_context(th.mpl_rc(t)):
            fig = Figure(figsize=self.fig.get_size_inches(), constrained_layout=True)
            self._paint(fig, t, handles=False)
            fig.savefig(path, dpi=dpi, facecolor="white")
        self.ax_data, self.ax_sec = keep

    # ============================================================== mouse
    def _zoom(self) -> None:
        self.nav.zoom()
        self.zoom_btn.setChecked(str(self.nav.mode) == "zoom rect")

    def _near(self, ev):
        """(vertex index or None, edge index or None) of the selected body near the mouse, within 9 pixels."""
        b = self.current_body()
        if b is None:
            return None, None
        pts = self.ax_sec.transData.transform(b.xz)
        m = np.array([ev.x, ev.y])
        reach = 9 * self.canvas.devicePixelRatioF()
        d = np.hypot(*(pts - m).T)
        if d.min() <= reach:
            return int(d.argmin()), None
        a, c = pts, np.roll(pts, -1, axis=0)
        s = np.clip(((m - a) * (c - a)).sum(1) / np.maximum(((c - a) ** 2).sum(1), 1e-9), 0, 1)
        e = np.hypot(*(a + s[:, None] * (c - a) - m).T)
        return None, (int(e.argmin()) if e.min() <= reach else None)

    def _press(self, ev) -> None:
        if self.model is None or self._busy or ev.inaxes is not self.ax_sec or str(self.nav.mode):
            return
        x, z = float(ev.xdata), float(ev.ydata)
        if self._drawing is not None:
            if ev.button == 3 or ev.dblclick:
                self._finish_drawing()
            else:
                self._drawing.append((x, max(z, 0.0)))
                self.redraw()
            return
        vertex, edge = self._near(ev)
        if ev.button == 3:
            if vertex is not None:
                self.remove_corner(vertex)
            return
        if ev.button != 1:
            return
        if ev.dblclick:
            if edge is not None:
                self.insert_corner(edge, x, z)
            return
        if vertex is not None:
            self._drag = ("vertex", self.selected, vertex, (x, z), self.current_body())
            return
        from magsurvey.modelling.polygon import points_in_polygon
        for i in reversed(range(len(self.model.bodies))):
            if points_in_polygon(x, z, self.model.bodies[i].xz):
                if i != self.selected:
                    self.selected = i
                    self._sync()
                    self.redraw()
                self._drag = ("body", i, None, (x, z), self.model.bodies[i])
                return

    def _move(self, ev) -> None:
        if self._drag is None or ev.inaxes is not self.ax_sec or ev.xdata is None:
            return
        what, i, k, (x0, z0), b = self._drag[:5]
        dx, dz = float(ev.xdata) - x0, float(ev.ydata) - z0
        v = b.xz.copy()
        if what == "body":
            v += (dx, max(dz, -b.top_depth))  # not above the ground
        else:
            v[k] = (v[k, 0] + dx, max(v[k, 1] + dz, 0.0))
        self.move_to(i, v)

    def move_to(self, i: int, vertices) -> None:
        """Show body ``i`` with these corners while dragging (not yet an undo step)."""
        if self._drag is not None and len(self._drag) == 5:
            self._drag = (*self._drag, self.model)  # the model before the drag
        try:
            body = replace(self.model.bodies[i], vertices=tuple(map(tuple, np.asarray(vertices, float))))
            new = self._with_body(i, body)
            old, self.model = self.model, new
            try:
                self._parts()
            except ValueError:
                self.model = old
                return
        except ParameterError:  # the outline would cross itself: stay
            return
        self._sync()
        self.redraw()

    def _release(self, _ev) -> None:
        if str(self.nav.mode) == "zoom rect" and self.ax_sec is not None:
            (d0, d1), (z1, _) = self.ax_sec.get_xlim(), self.ax_sec.get_ylim()
            self._limits = ((float(d0), float(d1)), float(z1))
            self.nav.zoom()
            self.zoom_btn.setChecked(False)
            self.redraw()
            return
        drag, self._drag = self._drag, None
        if drag is not None and len(drag) == 6 and self.model != drag[5]:
            self._undo.append(drag[5])
            self._redo.clear()
            self._sync()

    def _key(self, ev) -> None:
        if ev.key == "escape" and self._drawing is not None:
            self._drawing = None
            self.hint.setText(HINT)
            self.redraw()
        elif ev.key == "enter" and self._drawing is not None:
            self._finish_drawing()
        elif ev.key == "ctrl+z":
            self.undo()
        elif ev.key == "ctrl+y":
            self.redo()

    def insert_corner(self, edge: int, x: float, z: float) -> None:
        b = self.current_body()
        v = list(b.vertices)
        v.insert(edge + 1, (x, max(z, 0.0)))
        self._set_body(vertices=tuple(v))

    def remove_corner(self, k: int) -> None:
        b = self.current_body()
        if len(b.vertices) <= 3:
            self.message.emit("A body needs at least three corners.", "info")
            return
        self._set_body(vertices=tuple(v for i, v in enumerate(b.vertices) if i != k))

    def start_drawing(self) -> None:
        if self.model is None:
            return
        self._drawing = []
        self.canvas.setFocus()
        self.hint.setText("Click the corners of the new body one after the other in the section; double-click or press "
                          "Enter to finish, Esc to give up.")

    def _finish_drawing(self) -> None:
        v, self._drawing = self._drawing or [], None
        self.hint.setText(HINT)
        out = []
        for q in v:  # a double click adds its point twice
            if not out or np.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) > 1e-6 * self.profile.length:
                out.append(q)
        try:
            self._add(SectionBody(self._new_name("body"), tuple(out), Magnetization(0.01)))
        except ParameterError as exc:
            self.message.emit(str(exc), "warn")
            self.redraw()

