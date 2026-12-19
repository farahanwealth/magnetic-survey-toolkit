"""Import a survey table (CSV / TXT / XYZ) on one screen.

The file is read as soon as it is chosen (or dropped on the dialog). Column
roles are suggested with the reason for each; what cannot be guessed — what the
values are, the coordinate reference system, the clock's time zone — is asked
for explicitly, with the values' own statistics as a hint. A live checklist,
re-computed in the background after every change, says whether the import is
ready and what the file contains: no separate check step to remember.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import QThreadPool, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QRadioButton, QScrollArea, QSizePolicy,
    QSpinBox, QSplitter, QTableView, QToolButton, QVBoxLayout, QWidget,
)

from magsurvey.core.errors import ImportFormatError
from magsurvey.core.units import SUPPORTED_FIELD_UNITS
from magsurvey.gui import theme as th
from magsurvey.gui.icons import themed
from magsurvey.gui.models import PandasModel
from magsurvey.gui.util import fit_to_screen
from magsurvey.gui.widgets.common import Note, button, clear_layout, label, section, status_chip
from magsurvey.gui.workers import Worker
from magsurvey.io.crs import crs_name, parse_crs
from magsurvey.io.sniff import DELIMITERS, explain_roles, sniff_file
from magsurvey.io.tabular import TIME_KINDS, ImportSpec, read_table

KIND_CHOICES = [
    ("— choose the field kind —", None),
    ("Total field — absolute raw readings, main field included (~22 000–67 000 nT)", "total_field"),
    ("Anomaly — main field (IGRF) already removed; incl. NGSA 'residual magnetic intensity'", "anomaly"),
    ("Residual — output of a regional–residual separation", "residual"),
    ("Regional — output of a regional–residual separation", "regional"),
    ("Unknown — some corrections will be refused", "unknown"),
]
KIND_CARDS = {
    "total_field": ("Total field", "Absolute readings that still contain the main (core) field: about "
                                   "22 000–67 000 nT. Raw magnetometer data."),
    "anomaly": ("Anomaly", "The main field (IGRF) is already removed: values of tens to hundreds of nT around "
                           "zero. NGSA 'residual magnetic intensity' grids are anomalies."),
    "residual": ("Residual", "Output of a regional–residual separation."),
    "regional": ("Regional", "Output of a regional–residual separation."),
    "unknown": ("I don't know", "Allowed, but corrections and transforms that depend on it will be refused "
                                "until you declare it."),
}
ROLE_LABELS = {
    "field": ("Magnetic values", "required"),
    "x": ("Easting (x)", "projected"),
    "y": ("Northing (y)", "projected"),
    "lon": ("Longitude", "degrees"),
    "lat": ("Latitude", "degrees"),
    "time": ("Time", ""),
    "elevation": ("Elevation / height", ""),
    "line": ("Line number", ""),
    "line_type": ("Line type (line / tie)", ""),
    "station": ("Station / fiducial", ""),
}
ROLE_ORDER = ("field", "x", "y", "lon", "lat", "time", "elevation", "line", "line_type", "station")
#: Delimiter-combo data values for files whose layout is not a delimiter: sniffer format -> (value, label).
GDF_DELIM = "__aseg_gdf2__"
GDB_DELIM = "__geosoft_gdb__"
LAYOUTS = {"aseg_gdf2": (GDF_DELIM, "ASEG-GDF2 (.dfn)"), "geosoft_gdb": (GDB_DELIM, "Geosoft database")}
#: Short role names for the preview-table headers.
ROLE_TAGS = {"field": "values ★", "x": "x", "y": "y", "lon": "lon", "lat": "lat", "time": "time",
             "elevation": "height", "line": "line", "line_type": "line type", "station": "station"}
#: Report warnings already expressed by a checklist item.
_DUPLICATE_WARNINGS = ("No coordinate reference system declared", "The nature of the magnetic values")
CRS_PRESETS = ["", "EPSG:4326", "EPSG:32631", "EPSG:32632", "EPSG:32633", "EPSG:26331", "EPSG:26332",
               "EPSG:32735", "EPSG:26911"]
TZ_PRESETS = ["", "UTC", "Africa/Lagos", "Europe/London", "Europe/Vienna", "America/Toronto", "Australia/Perth"]
TIME_KIND_LABELS = {"auto": "detect automatically", "datetime": "date and time", "time_of_day": "time of day (+ date)",
                    "seconds_of_day": "seconds of day", "decimal_hours": "decimal hours", "none": "do not convert"}


#: The dialog's checks read at most this much of a file. A larger file is checked
#: on its first records (the report says so); the import reads all of it.
CHECK_BYTES = 32 << 20


def dry_run(spec: ImportSpec, allow_nodata_prefill: bool, progress=None) -> dict:
    """Read the file as the import would (nothing is stored); a large file only up
    to CHECK_BYTES. With ``allow_nodata_prefill``, values that look like no-data
    markers in the field column are declared as no-data and the file is read again."""
    ds, rep = read_table(spec, max_bytes=CHECK_BYTES)
    prefilled: list[tuple[str, int]] = []
    fcol = spec.roles.get("field")
    sent = rep.possible_sentinels.get(fcol) if fcol else None
    if sent and allow_nodata_prefill and not spec.nodata_values:
        prefilled = [(format(float(k), "g"), n) for k, n in sent.items()]
        ds, rep = read_table(replace(spec, nodata_values=[v for v, _ in prefilled]), max_bytes=CHECK_BYTES)
    med = None
    if ds.has("field"):
        f = ds.field_values()
        if np.isfinite(f).any():
            med = float(np.nanmedian(f))
    return {"rep": rep, "prefilled": prefilled, "median": med}


class RolePreviewModel(PandasModel):
    """Preview table whose headers show the role assigned to each column."""

    def __init__(self):
        super().__init__()
        self.roles: dict[str, str] = {}

    def set_roles(self, roles: dict[str, str]) -> None:
        self.roles = {c: r for r, c in roles.items() if c}
        self.headerDataChanged.emit(Qt.Horizontal, 0, max(0, self.columnCount() - 1))
        if self.rowCount():
            self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, self.columnCount() - 1))

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and section < len(self._cols):
            col = self._cols[section]
            if role == Qt.DisplayRole:
                r = self.roles.get(col)
                return f"{col}\n→ {ROLE_TAGS.get(r, r)}" if r else f"{col}\n"
            if role == Qt.ForegroundRole and col in self.roles:
                return QColor(th.current().accent)
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.BackgroundRole and index.isValid() and self.roles.get(self._cols[index.column()]) == "field":
            return QColor(th.current().accent_soft)
        return super().data(index, role)


class KindCard(QFrame):
    clicked = Signal()

    def __init__(self, value: str, title: str, text: str, parent=None):
        super().__init__(parent)
        self.value = value
        self.setObjectName("Card")
        self.setCursor(Qt.PointingHandCursor)
        self.radio = QRadioButton(title)
        f = self.radio.font()
        f.setBold(True)
        self.radio.setFont(f)
        self.match = status_chip("matches the values", "ok")
        self.match.hide()
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(self.radio)
        top.addStretch(1)
        top.addWidget(self.match)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 7, 10, 8)
        v.setSpacing(2)
        v.addLayout(top)
        d = label(text, "muted", wrap=True)
        d.setContentsMargins(24, 0, 0, 0)
        v.addWidget(d)

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self.radio.setChecked(True)
            self.clicked.emit()

    def set_selected(self, on: bool) -> None:
        t = th.current()
        self.setStyleSheet(f"QFrame#Card {{ border: 1.5px solid {t.accent}; background: {t.accent_soft}; }}"
                           if on else "")


class KindSelector(QWidget):
    """What the values are, as cards; a QComboBox-like API (index 0 = not chosen)."""

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = [v for _, v in KIND_CHOICES]
        self.group = QButtonGroup(self)
        self.cards: dict[str, KindCard] = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(5)
        self.hint = Note("", "info")
        self.hint.hide()
        v.addWidget(self.hint)
        for i, val in enumerate(self.values[1:], start=1):
            title, text = KIND_CARDS[val]
            c = KindCard(val, title, text)
            self.group.addButton(c.radio, i)
            self.cards[val] = c
            v.addWidget(c)
        self.group.idToggled.connect(self._toggled)

    def _toggled(self, i: int, on: bool) -> None:
        if on:
            for val, c in self.cards.items():
                c.set_selected(val == self.values[i])
            self.currentIndexChanged.emit(i)

    def currentIndex(self) -> int:  # noqa: N802
        return max(0, self.group.checkedId())

    def currentData(self):  # noqa: N802
        return self.values[self.currentIndex()]

    def currentText(self) -> str:  # noqa: N802
        return KIND_CHOICES[self.currentIndex()][0]

    def findData(self, v) -> int:  # noqa: N802
        return self.values.index(v) if v in self.values else -1

    def setCurrentIndex(self, i: int) -> None:  # noqa: N802
        if i <= 0:
            self.group.setExclusive(False)
            for b in self.group.buttons():
                b.setChecked(False)
            self.group.setExclusive(True)
            for c in self.cards.values():
                c.set_selected(False)
            self.currentIndexChanged.emit(0)
        else:
            self.group.button(i).setChecked(True)

    def set_match(self, kinds: set[str], text: str) -> None:
        for val, c in self.cards.items():
            c.match.setVisible(val in kinds)
        self.hint.set_text(text)
        self.hint.setVisible(bool(text))


class ImportDialog(QDialog):
    def __init__(self, parent=None, path: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Import survey table (CSV / TXT / XYZ / GDB)")
        self.setAcceptDrops(True)
        self.sniff = None
        self._conflicts: list[str] = []
        self._nodata_prefilled = False
        self._crs_prefilled = False
        self._crs_from_proj = False
        self._last: dict | None = None
        self._last_key: str | None = None
        self._token = 0
        self._workers: set = set()
        self._checking = False
        self.pool = QThreadPool.globalInstance()
        self.timer = QTimer(self, singleShot=True, interval=450)
        self.timer.timeout.connect(self._check_async)
        self.reasons: dict[str, str] = {}

        # ---- header: file
        self.path = QLineEdit(placeholderText="Choose a file, or drop it on this window")
        self.path.returnPressed.connect(lambda: self.load(self.path.text()))
        browse = button("Choose file…", icon="folder")
        browse.clicked.connect(self._browse)
        self.delim = QComboBox()
        for d, n in DELIMITERS.items():
            self.delim.addItem(n, d)
        self.delim.currentIndexChanged.connect(self._resniff_delim)
        self.header = QSpinBox(minimum=0, maximum=100000)
        self.header.setSpecialValueText("no header")
        self.header.setToolTip("File line number of the header row (0 = none)")
        self.header.valueChanged.connect(self._changed)
        self.file_info = label("", "faint")
        head = QFrame()
        head.setObjectName("Header")
        hl = QGridLayout(head)
        hl.setContentsMargins(18, 12, 18, 10)
        hl.setHorizontalSpacing(8)
        hl.addWidget(label("Import survey table", "title"), 0, 0, 1, 2)
        hl.addWidget(self.file_info, 0, 2, 1, 4, Qt.AlignRight | Qt.AlignVCenter)
        hl.addWidget(self.path, 1, 0)
        hl.addWidget(browse, 1, 1)
        hl.addWidget(label("Delimiter", "muted"), 1, 2)
        hl.addWidget(self.delim, 1, 3)
        hl.addWidget(label("Header line", "muted"), 1, 4)
        hl.addWidget(self.header, 1, 5)
        hl.setColumnStretch(0, 1)

        # ---- left: columns
        self.preview = QTableView()
        self.preview_model = RolePreviewModel()
        self.preview.setModel(self.preview_model)
        self.preview.setMinimumHeight(120)
        self.preview.verticalHeader().setDefaultSectionSize(22)
        self.preview.horizontalHeader().setMinimumHeight(38)
        #: Columns chosen for import (None = all). Columns with a role are always imported.
        self._columns: list[str] | None = None
        self.cols_btn = button("Columns to import: all", icon="table")
        self.cols_btn.setToolTip("Leave out columns you do not need: a large file then takes less time and memory. "
                                 "Columns with a role are always imported.")
        self.cols_btn.clicked.connect(self._choose_columns)
        self.role_combos: dict[str, QComboBox] = {}
        self.role_reason: dict[str, QLabel] = {}
        roles_grid = QGridLayout()
        roles_grid.setHorizontalSpacing(14)
        roles_grid.setVerticalSpacing(2)
        for i, r in enumerate(ROLE_ORDER):
            name, tag = ROLE_LABELS[r]
            cb = QComboBox()
            cb.setMinimumContentsLength(10)
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.currentIndexChanged.connect(self._roles_changed)
            self.role_combos[r] = cb
            why = label("", "faint")
            why.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.role_reason[r] = why
            cell = QWidget()
            cl = QGridLayout(cell)
            cl.setContentsMargins(0, 4, 0, 4)
            cl.setHorizontalSpacing(8)
            cl.setVerticalSpacing(1)
            lab = label(name + ("  *" if r == "field" else ""), "cardtitle")
            from magsurvey.core.dataset import ROLE_DESCRIPTIONS
            lab.setToolTip(ROLE_DESCRIPTIONS[r])
            cl.addWidget(lab, 0, 0)
            cl.addWidget(cb, 0, 1)
            cl.addWidget(why, 1, 1)
            cl.setColumnMinimumWidth(0, 128)
            cl.setColumnStretch(1, 1)
            roles_grid.addWidget(cell, i % 5, i // 5)
        self.alt_note = Note("", "info")
        self.alt_note.hide()
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(18, 12, 10, 12)
        ll.setSpacing(8)
        ll.addWidget(section("1 · Columns"))
        ll.addWidget(self.preview, 1)
        hint_row = QHBoxLayout()
        hint_row.addWidget(label("Roles were suggested from the column names, units and values — check them. "
                                 "* required.", "faint", wrap=True), 1)
        hint_row.addWidget(self.cols_btn)
        ll.addLayout(hint_row)
        ll.addLayout(roles_grid)
        ll.addWidget(self.alt_note)

        # ---- right: declarations
        self.kind = KindSelector()
        self.kind.currentIndexChanged.connect(self._changed)
        self.unit = QComboBox()
        self.unit.addItems(SUPPORTED_FIELD_UNITS)
        self.unit.currentIndexChanged.connect(self._changed)
        self.crs = QComboBox(editable=True)
        self.crs.addItems(CRS_PRESETS)
        self.crs.lineEdit().setPlaceholderText("e.g. EPSG:32632 (empty = undeclared / local)")
        self.crs.currentTextChanged.connect(self._crs_changed)
        self.crs_name = label("", "faint", wrap=True)
        self._update_crs_label("")
        self.elev_unit = QComboBox()
        self.elev_unit.addItems(["m", "ft"])
        self.elev_unit.currentIndexChanged.connect(self._changed)
        self.nodata = QLineEdit(placeholderText="e.g. -9999, 1e30")
        self.nodata.textChanged.connect(self._changed)
        self.time_kind = QComboBox()
        for k in TIME_KINDS:
            self.time_kind.addItem(TIME_KIND_LABELS.get(k, k), k)
        self.time_kind.currentIndexChanged.connect(self._changed)
        self.tz = QComboBox(editable=True)
        self.tz.addItems(TZ_PRESETS)
        self.tz.lineEdit().setPlaceholderText("zone of the recording clock, e.g. UTC")
        self.tz.currentTextChanged.connect(self._changed)
        self.date_col = QComboBox()
        self.date_col.currentIndexChanged.connect(self._changed)
        self.survey_date = QLineEdit(placeholderText="YYYY-MM-DD (if times are time of day only)")
        self.survey_date.textChanged.connect(self._changed)
        self.time_fmt = QLineEdit(placeholderText="optional, e.g. %d/%m/%Y %H:%M:%S")
        self.time_fmt.textChanged.connect(self._changed)
        self.name = QLineEdit()
        self.desc = QLineEdit(placeholderText="optional")

        right_body = QWidget()
        rl = QVBoxLayout(right_body)
        rl.setContentsMargins(10, 12, 18, 12)
        rl.setSpacing(8)
        rl.addWidget(section("2 · What are the values?  *"))
        rl.addWidget(self.kind)
        rl.addSpacing(4)
        rl.addWidget(section("3 · Units and coordinates"))
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(6)
        g.addWidget(label("Field unit", "muted"), 0, 0)
        g.addWidget(self.unit, 0, 1)
        g.addWidget(label("Coordinate system", "muted"), 1, 0)
        g.addWidget(self.crs, 1, 1)
        g.addWidget(self.crs_name, 2, 1)
        g.addWidget(label("Elevation unit", "muted"), 3, 0)
        g.addWidget(self.elev_unit, 3, 1)
        g.addWidget(label("No-data values", "muted"), 4, 0)
        g.addWidget(self.nodata, 4, 1)
        g.setColumnStretch(1, 1)
        rl.addLayout(g)
        self.time_box = QWidget()
        tg = QGridLayout(self.time_box)
        tg.setContentsMargins(0, 4, 0, 0)
        tg.setHorizontalSpacing(10)
        tg.setVerticalSpacing(6)
        tg.addWidget(section("4 · Time"), 0, 0, 1, 2)
        tg.addWidget(label("Format", "muted"), 1, 0)
        tg.addWidget(self.time_kind, 1, 1)
        tg.addWidget(label("Clock time zone", "muted"), 2, 0)
        tg.addWidget(self.tz, 2, 1)
        tg.addWidget(label("Date column", "muted"), 3, 0)
        tg.addWidget(self.date_col, 3, 1)
        tg.addWidget(label("Survey date", "muted"), 4, 0)
        tg.addWidget(self.survey_date, 4, 1)
        tg.addWidget(label("Explicit format", "muted"), 5, 0)
        tg.addWidget(self.time_fmt, 5, 1)
        tg.setColumnStretch(1, 1)
        rl.addWidget(self.time_box)
        rl.addSpacing(4)
        rl.addWidget(section("Name"))
        ng = QGridLayout()
        ng.setHorizontalSpacing(10)
        ng.addWidget(label("Dataset name", "muted"), 0, 0)
        ng.addWidget(self.name, 0, 1)
        ng.addWidget(label("Description", "muted"), 1, 0)
        ng.addWidget(self.desc, 1, 1)
        ng.setColumnStretch(1, 1)
        rl.addLayout(ng)
        rl.addStretch(1)
        rs = QScrollArea()
        rs.setWidgetResizable(True)
        rs.setFrameShape(QFrame.NoFrame)
        rs.setWidget(right_body)
        ls = QScrollArea()
        ls.setWidgetResizable(True)
        ls.setFrameShape(QFrame.NoFrame)
        ls.setWidget(left)
        split = QSplitter()
        split.addWidget(ls)
        split.addWidget(rs)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([640, 420])

        # ---- bottom: readiness checklist + buttons
        foot = QFrame()
        foot.setObjectName("Header")
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(18, 10, 18, 12)
        fl.setSpacing(6)
        top = QHBoxLayout()
        self.status_title = label("Choose a file to begin", "cardtitle")
        top.addWidget(self.status_title)
        top.addStretch(1)
        self.details_btn = QToolButton()
        self.details_btn.setText("Full import report")
        self.details_btn.setCheckable(True)
        self.details_btn.toggled.connect(lambda on: self.report.setVisible(on))
        top.addWidget(self.details_btn)
        fl.addLayout(top)
        self.checklist = QGridLayout()
        self.checklist.setHorizontalSpacing(18)
        self.checklist.setVerticalSpacing(3)
        fl.addLayout(self.checklist)
        self.report = QPlainTextEdit(readOnly=True)
        self.report.setProperty("role", "code")
        self.report.setMinimumHeight(110)
        self.report.hide()
        fl.addWidget(self.report)
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        self.import_btn = button("Import", "primary", icon="import")
        self.import_btn.setDefault(True)
        self.import_btn.setMinimumWidth(170)
        self.import_btn.clicked.connect(self._accept)
        btns.addWidget(cancel)
        btns.addWidget(self.import_btn)
        fl.addLayout(btns)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        lay.addWidget(split, 1)
        lay.addWidget(foot)
        fit_to_screen(self, 1180, 760)
        self._set_enabled(False)
        if path:
            self.load(path)

    # ------------------------------------------------------------------ drag and drop
    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        urls = e.mimeData().urls()
        if urls and urls[0].isLocalFile():
            self.load(urls[0].toLocalFile())

    # ------------------------------------------------------------------ file
    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Survey file", "", "Survey data (*.csv *.txt *.xyz *.dat *.dfn *.gdb);;All files (*)")
        if p:
            self.load(p)

    def _set_enabled(self, on: bool) -> None:
        for w in (*self.role_combos.values(), self.kind, self.unit, self.crs, self.elev_unit, self.nodata,
                  self.time_kind, self.tz, self.date_col, self.survey_date, self.time_fmt, self.name, self.desc,
                  self.delim, self.header):
            w.setEnabled(on)
        self.import_btn.setEnabled(on)

    def load(self, path: str, delimiter: str | None = None) -> None:
        if not path or not Path(path).is_file():
            return
        try:
            s = sniff_file(path, delimiter=None if delimiter in (GDF_DELIM, GDB_DELIM) else delimiter)
        except ImportFormatError as exc:
            QMessageBox.warning(self, "This file cannot be read", str(exc))
            return
        self.path.setText(path)
        self.sniff = s
        self._nodata_prefilled = False
        self._crs_prefilled = False
        self._crs_from_proj = False
        self._last = None
        self._last_key = None
        self._columns = None
        self._update_cols_btn()
        gdf, gdb = s.format == "aseg_gdf2", s.format == "geosoft_gdb"
        for w in (self.delim, self.header):
            w.blockSignals(True)
        for value, _ in LAYOUTS.values():
            if self.delim.findData(value) >= 0:
                self.delim.removeItem(self.delim.findData(value))
        if s.format in LAYOUTS:
            value, text = LAYOUTS[s.format]
            self.delim.insertItem(0, text, value)
            self.delim.setCurrentIndex(0)
        else:
            self.delim.setCurrentIndex(max(0, self.delim.findData(s.delimiter)))
        self.header.setValue(s.header_line or 0)
        for w in (self.delim, self.header):
            w.blockSignals(False)
        size = Path(s.path).stat().st_size
        if gdf:
            self.file_info.setText(f"{Path(s.path).name} · {size / 1e6:.2f} MB · ASEG-GDF2, {s.delimiter_name} "
                                   "records laid out by its .dfn")
        elif gdb:
            self.file_info.setText(f"{Path(s.path).name} · {size / 1e6:.2f} MB · Geosoft database, "
                                   f"{len(s.column_info)} channel(s)")
        else:
            self.file_info.setText(f"{Path(path).name} · {size / 1e6:.2f} MB · {s.delimiter_name}"
                                   + (f" · header on line {s.header_line}" if s.header_line else " · no header row")
                                   + (" · line tags found" if s.has_line_tags else ""))
        self.preview_model.set_frame(s.preview)
        self.preview.resizeColumnsToContents()
        try:
            _roles, self.reasons, alternatives = explain_roles(s.columns, s.preview)
        except Exception:  # noqa: BLE001 - explanations are optional
            self.reasons, alternatives = {}, []
        for r, cb in self.role_combos.items():
            cb.blockSignals(True)
            cb.clear()
            cb.addItem("(none)", None)
            for c in s.columns:
                cb.addItem(c, c)
            if r in s.suggested_roles:
                cb.setCurrentIndex(cb.findData(s.suggested_roles[r]))
            cb.blockSignals(False)
        alts = [a for a in alternatives if a != s.suggested_roles.get("field")]
        self.alt_note.set_text("Other columns that may hold magnetic values: " + ", ".join(f"'{a}'" for a in alts)
                               + ". Choose the right one for 'Magnetic values'." if alts else "")
        self.alt_note.setVisible(bool(alts))
        self.date_col.blockSignals(True)
        self.date_col.clear()
        self.date_col.addItem("(none)", None)
        for c in s.columns:
            self.date_col.addItem(c, c)
        if "Date" in s.columns or "date" in s.columns:
            self.date_col.setCurrentIndex(self.date_col.findData("Date" if "Date" in s.columns else "date"))
        self.date_col.blockSignals(False)
        if not self.name.text():
            self.name.setText(Path(path).stem)
        self._set_enabled(True)
        if gdf:  # the layout comes from the .dfn, not from a delimiter or header row
            for w in (self.delim, self.header):
                w.setEnabled(False)
                w.setToolTip("Set by the .dfn definition file of this ASEG-GDF2 data set.")
        elif gdb:
            for w in (self.delim, self.header):
                w.setEnabled(False)
                w.setToolTip("A Geosoft database stores its channels itself; there is nothing to set.")
        self._roles_changed()

    def _resniff_delim(self):
        if self.path.text():
            self.load(self.path.text(), delimiter=self.delim.currentData())

    # ------------------------------------------------------------------ changes
    def _roles_changed(self, *_):
        roles = {r: cb.currentData() for r, cb in self.role_combos.items() if cb.currentData()}
        self.preview_model.set_roles(roles)
        self.preview.resizeColumnsToContents()
        for r, lab in self.role_reason.items():
            col = self.role_combos[r].currentData()
            sug = self.sniff.suggested_roles.get(r) if self.sniff else None
            if col and col == sug and r in self.reasons:
                lab.setText(self.reasons[r])
            elif col:
                lab.setText("chosen by you")
            else:
                lab.setText("")
        self.time_box.setVisible(bool(roles.get("time")))
        self._update_cols_btn()
        self._changed()

    def _crs_changed(self, text: str) -> None:
        self._update_crs_label(text)
        self._changed()

    def _update_crs_label(self, text: str) -> None:
        t = th.current()
        text = text.strip()
        if not text:
            self.crs_name.setText("Undeclared: treated as local coordinates (IGRF and lon/lat lines unavailable).")
            self.crs_name.setStyleSheet(f"color: {t.warn};")
        else:
            try:
                c = parse_crs(text)
                self.crs_name.setText(crs_name(text) if c is not None else "")
                self.crs_name.setStyleSheet(f"color: {t.text_muted};")
            except Exception:  # noqa: BLE001
                self.crs_name.setText("Not a recognised CRS (use an EPSG code such as EPSG:32632).")
                self.crs_name.setStyleSheet(f"color: {t.danger};")

    def _changed(self, *_):
        if self.sniff is None:
            return
        self._token += 1  # results of checks already running are now out of date
        self.status_title.setText("Checking the file…")
        self.timer.start()

    def spec(self) -> ImportSpec:
        roles = {r: cb.currentData() for r, cb in self.role_combos.items() if cb.currentData()}
        delim = self.delim.currentData()
        return ImportSpec(
            path=self.path.text(), delimiter="auto" if delim in (None, GDF_DELIM, GDB_DELIM) else delim,
            format=self.sniff.format if self.sniff else "auto",
            header_line=self.header.value() or None, roles=roles, crs=self.crs.currentText().strip() or None,
            field_unit=self.unit.currentText(), field_kind=self.kind.currentData() or "unknown",
            nodata_values=[v.strip() for v in self.nodata.text().split(",") if v.strip()],
            time_kind=self.time_kind.currentData() or "auto", time_format=self.time_fmt.text().strip() or None,
            time_zone=self.tz.currentText().strip() or None, date_column=self.date_col.currentData(),
            survey_date=self.survey_date.text().strip() or None, elevation_unit=self.elev_unit.currentText(),
            name=self.name.text().strip() or None, description=self.desc.text().strip(),
            columns=list(self._columns) if self._columns is not None else None,
        )

    # ------------------------------------------------------------------ columns to import
    def _always_imported(self) -> set[str]:
        keep = {cb.currentData() for cb in self.role_combos.values() if cb.currentData()}
        if self.date_col.currentData():
            keep.add(self.date_col.currentData())
        return keep

    def _update_cols_btn(self) -> None:
        cols = self.sniff.columns if self.sniff else []
        if self._columns is None:
            self.cols_btn.setText(f"Columns to import: all {len(cols)}" if cols else "Columns to import: all")
        else:
            n = len(set(self._columns) | self._always_imported())
            self.cols_btn.setText(f"Columns to import: {n} of {len(cols)}")

    def _choose_columns(self) -> None:
        if self.sniff is None:
            return
        cols = list(self.sniff.columns)
        keep = self._always_imported()
        chosen = set(cols if self._columns is None else self._columns) | keep
        dlg = QDialog(self)
        dlg.setWindowTitle("Columns to import")
        lay = QVBoxLayout(dlg)
        lay.addWidget(label("Columns with a role (and the date column) are always imported. Leaving out columns "
                            "you do not need saves time and memory on large files.", "faint", wrap=True))
        lst = QListWidget()
        for c in cols:
            it = QListWidgetItem(c + ("   (has a role)" if c in keep else ""))
            it.setData(Qt.UserRole, c)
            it.setCheckState(Qt.Checked if c in chosen else Qt.Unchecked)
            if c in keep:
                it.setFlags(it.flags() & ~Qt.ItemIsUserCheckable & ~Qt.ItemIsEnabled)
            lst.addItem(it)
        lay.addWidget(lst, 1)
        row = QHBoxLayout()
        b_all = QToolButton(text="All")
        b_roles = QToolButton(text="Only the columns with a role")
        for b, state in ((b_all, True), (b_roles, False)):
            b.clicked.connect(lambda _=False, st=state: [lst.item(i).setCheckState(
                Qt.Checked if st or lst.item(i).data(Qt.UserRole) in keep else Qt.Unchecked)
                for i in range(lst.count())])
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        lay.addWidget(box)
        dlg.resize(380, 460)
        self._columns_dialog = dlg  # (reachable by tests)
        if dlg.exec() != QDialog.Accepted:
            return
        picked = [lst.item(i).data(Qt.UserRole) for i in range(lst.count())
                  if lst.item(i).checkState() == Qt.Checked]
        self._columns = None if len(picked) == len(cols) else picked
        self._update_cols_btn()
        self._changed()

    def _required(self) -> list[str]:
        """Choices the user must make before the Import button will proceed."""
        todo = []
        if self.role_combos["field"].currentData() is None:
            todo.append("Map the column that holds the magnetic values to 'Magnetic values' (the 'field' role).")
        if self.kind.currentData() is None:
            todo.append("Choose what the values are (the 'Field kind'), e.g. Anomaly. Choose 'I don't know' if you "
                        "genuinely do not know.")
        return todo

    def _prefill_crs(self) -> None:
        # An ASEG-GDF2 PROJ record whose name matches an EPSG name exactly: pre-fill it (visible, editable,
        # explained in the report and the checklist) when x/y are mapped and no CRS has been typed.
        hint = self.sniff.crs_hint if self.sniff else None
        if (hint and not self._crs_from_proj and self.role_combos["x"].currentData()
                and self.role_combos["y"].currentData() and not self.crs.currentText().strip()):
            self.crs.blockSignals(True)
            self.crs.setCurrentText(hint)
            self.crs.blockSignals(False)
            self._update_crs_label(hint)
            self._crs_from_proj = True
        # Longitude/latitude columns with no CRS given: pre-fill WGS 84 (visible, editable)
        if (self.role_combos["lon"].currentData() and self.role_combos["lat"].currentData()
                and not self.role_combos["x"].currentData() and not self.crs.currentText().strip()):
            self.crs.blockSignals(True)
            self.crs.setCurrentText("EPSG:4326")
            self.crs.blockSignals(False)
            self._update_crs_label("EPSG:4326")
            self._crs_prefilled = True

    def _spec_key(self) -> str:
        return json.dumps(self.spec().to_dict(), sort_keys=True, default=str)

    # ------------------------------------------------------------------ checking
    def _check_async(self) -> None:
        if self.sniff is None:
            return
        self._prefill_crs()
        spec = self.spec()
        self._token += 1
        token = self._token
        allow = not self._nodata_prefilled and not self.nodata.text().strip()
        w = Worker(dry_run, spec, allow)
        self._workers.add(w)
        w.signals.finished.connect(lambda res, w=w, tok=token: (self._workers.discard(w),
                                                                self._async_done(tok, res)))
        w.signals.failed.connect(lambda msg, _tb, w=w, tok=token: (self._workers.discard(w),
                                                                   self._async_failed(tok, msg)))
        w.setAutoDelete(False)
        self.pool.start(w)

    def _async_done(self, token: int, res: dict) -> None:
        if token != self._token:
            return  # the settings changed since this check started
        self._apply_result(res)
        # unchanged since launch (token), so the current spec (+ any pre-filled no-data) is what was read
        self._last, self._last_key = res, self._spec_key()

    def _async_failed(self, token: int, msg: str) -> None:
        if token != self._token:
            return
        self._last = self._last_key = None
        self._show_failure(msg)

    def _check(self) -> bool:
        """Synchronous check (used before importing). Returns False if the file cannot be read."""
        if self.sniff is None:
            self._show_failure("No file chosen.")
            return False
        self.timer.stop()
        self._token += 1  # discard results of checks still running
        self._prefill_crs()
        allow = not self._nodata_prefilled and not self.nodata.text().strip()
        try:
            res = dry_run(self.spec(), allow)
        except Exception as exc:  # noqa: BLE001
            self._show_failure(str(exc))
            return False
        self._apply_result(res)
        self._last, self._last_key = res, self._spec_key()
        return True

    def _show_failure(self, msg: str) -> None:
        self._conflicts = []
        self.report.setPlainText(f"✗ Import would FAIL:\n{msg}")
        self.status_title.setText("The file cannot be imported with these settings")
        self._fill_checklist([("error", f"Cannot read the file: {msg.splitlines()[0][:160]}")])
        self.import_btn.setText("Import")

    def _apply_result(self, res: dict) -> None:
        rep = res["rep"]
        prefilled = res["prefilled"]
        fcol = self.role_combos["field"].currentData()
        if prefilled:
            # Pre-filled once per file (visible, editable); if the user clears the box it is not filled again.
            self._nodata_prefilled = True
            self.nodata.blockSignals(True)
            self.nodata.setText(", ".join(v for v, _ in prefilled))
            self.nodata.blockSignals(False)
        self._conflicts = list(rep.declaration_conflicts)
        todo = self._required()
        # field-kind hint from the values (never chosen for the user)
        med = res.get("median")
        if med is not None and fcol:
            if 15000 <= abs(med) <= 75000:
                self.kind.set_match({"total_field"}, f"The median of '{fcol}' is {med:,.0f} nT, typical of an "
                                                     "absolute total field (main field included).")
            elif abs(med) < 3000:
                self.kind.set_match({"anomaly", "residual"}, f"The median of '{fcol}' is {med:,.1f} nT, typical of "
                                                             "an anomaly (main field already removed).")
            else:
                self.kind.set_match(set(), "")
        else:
            self.kind.set_match(set(), "")
        # report text (also used by the full-report box)
        head = [f"✓ The file can be read: {rep.n_records:,} records."]
        if rep.sampled:
            head = [f"✓ The first {rep.n_records:,} records can be read. Only the first "
                    f"{rep.bytes_read / 1e6:,.0f} MB of this {rep.file_bytes / 1e6:,.0f} MB file were checked here; "
                    "the import reads and checks all of it, which takes longer."]
        if self._crs_prefilled:
            head += ["", "ℹ Coordinates are longitude/latitude, so the CRS box was set to EPSG:4326 (WGS 84). "
                     "Change it if the documentation gives another datum."]
        if self._crs_from_proj and self.sniff is not None:
            head += ["", f"ℹ The CRS box was set to {self.sniff.crs_hint} from the file's "
                     f"{self.sniff.crs_hint_source or 'PROJ record'}. {self.sniff.crs_note} Change it if the survey "
                     "documentation says otherwise."]
            head += [f"⚠ {c}" for c in self.sniff.crs_conflicts]
        if prefilled:
            head += ["", f"⚠ '{fcol}' contains value(s) that look like NO-DATA markers: "
                     + ", ".join(f"{v} ({n:,} records)" for v, n in prefilled)
                     + ". They were entered in 'No-data values' and will be treated as missing. "
                       "Clear the box if they are real measurements."]
        if self._conflicts:
            head += ["", "⚠ CHECK YOUR DECLARATION:"] + [f"  • {c}" for c in self._conflicts]
        if todo:
            head += ["", "Before you can click Import:"] + [f"  • {t}" for t in todo]
        else:
            head += ["Click Import to add it to the project."]
        body = [ln for ln in rep.summary_lines() if not ln.startswith("WARNING: No magnetic field column")]
        self.report.setPlainText("\n".join(head + ["", "Import report:"] + body + rep.notes))
        # checklist
        items: list[tuple[str, str]] = [("ok", f"{rep.n_records:,} records can be read" if not rep.sampled else
                                         f"The first {rep.n_records:,} records can be read (a quick check of a "
                                         f"{rep.file_bytes / 1e9:,.1f} GB file)")]
        if fcol:
            items.append(("ok", f"Magnetic values: '{fcol}'"))
        else:
            items.append(("error", "Choose the column with the magnetic values"))
        kind = self.kind.currentData()
        if kind:
            items.append(("ok", f"Values declared as: {KIND_CARDS[kind][0].lower()}"))
        else:
            items.append(("error", "Choose what the values are (step 2)"))
        for c in self._conflicts:
            items.append(("error", c))
        roles = {r: cb.currentData() for r, cb in self.role_combos.items() if cb.currentData()}
        if roles.get("x") and roles.get("y"):
            crs = self.crs.currentText().strip()
            items.append(("ok" if crs else "warn", f"Coordinates {roles['x']} / {roles['y']}"
                          + (f" in {crs}" if crs else " — no CRS declared (IGRF removal and lon/lat lines need one)")
                          + (f" (from the file's {self.sniff.crs_hint_source or 'PROJ record'} — check)"
                             if self._crs_from_proj and self.sniff is not None and crs == self.sniff.crs_hint
                             else "")))
        elif roles.get("lon") and roles.get("lat"):
            items.append(("ok", f"Longitude/latitude {roles['lon']} / {roles['lat']}"
                          + (" (WGS 84 assumed — check)" if self._crs_prefilled else "")))
        else:
            items.append(("warn", "No coordinate columns: the data cannot be mapped (fine for a base station)"))
        if rep.crs_check and rep.crs_check["verdict"] == "agree":
            items.append(("ok", f"x/y agree with the longitude/latitude columns in {rep.crs_check['crs']}"))
            datums = rep.crs_check.get("datum_candidates") or []
            if "different datums" in rep.crs_check.get("message", ""):
                off = (rep.crs_check["offset_east_m"] ** 2 + rep.crs_check["offset_north_m"] ** 2) ** 0.5
                items.append(("info", f"The longitude/latitude are {off:.1f} m off the x/y everywhere: another datum"
                              + (f", {datums[0]['name']} ({datums[0]['crs']})" if datums else "")
                              + " (see the report)"))
        if rep.n_malformed:
            items.append(("warn", f"{rep.n_malformed:,} malformed record(s) will be excluded (listed in the report)"))
        if prefilled:
            items.append(("warn", "No-data marker(s) " + ", ".join(f"{v} ({n:,})" for v, n in prefilled)
                          + " will be treated as missing"))
        for col, sent in rep.possible_sentinels.items():
            if col != fcol or not prefilled:
                items.append(("warn", f"'{col}' may contain no-data markers {list(sent)} (not converted)"))
        shown = {i[1] for i in items}
        for wmsg in rep.warnings:
            if wmsg.startswith("No magnetic field column") or wmsg.startswith(_DUPLICATE_WARNINGS):
                continue
            if wmsg not in shown:
                items.append(("warn", wmsg))
        if self.sniff is not None and self.sniff.format == "geosoft_gdb":
            items.append(("info", "Geosoft database: channels, lines and tie lines as stored; dummy values are missing "
                                  "values"))
        if self.sniff is not None and self.sniff.format == "aseg_gdf2":
            items.append(("info", f"ASEG-GDF2: {rep.delimiter} records, columns, units and NULL values from the "
                                  ".dfn (departures from the standard are listed in the report)"))
        for n in rep.notes:
            if "GRID" in n or "lattice" in n:
                items.append(("info", n))
        self._fill_checklist(items)
        ready = not todo
        self.status_title.setText("Ready to import" + (" — but check the declaration" if self._conflicts else "")
                                  if ready else "Almost there — " + str(len(todo)) + " choice(s) left")
        if rep.sampled and rep.bytes_read:  # the whole file is imported: give its size, not the checked head's
            est = rep.total_records or rep.n_records * rep.file_bytes / rep.bytes_read
            self.import_btn.setText(f"Import all (about {est / 1e6:,.1f} million records)" if est >= 1e6
                                    else f"Import all (about {est:,.0f} records)")
        else:
            self.import_btn.setText(f"Import {rep.n_records:,} records")

    def _fill_checklist(self, items: list[tuple[str, str]]) -> None:
        clear_layout(self.checklist)
        role = {"ok": ("ok", "ok"), "warn": ("warn", "warn"), "error": ("error", "danger"), "info": ("info", "accent")}
        for i, (level, text) in enumerate(items[:12]):
            name, r = role[level]
            ic = QLabel()
            ic.setPixmap(themed(name, 15, r).pixmap(15, 15))
            lab = label(text, None, wrap=True)
            if level == "error":
                lab.setStyleSheet(f"color: {th.current().danger}; font-weight: 600;")
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            row, col = i // 2, (i % 2) * 2
            self.checklist.addWidget(ic, row, col, Qt.AlignTop)
            self.checklist.addWidget(lab, row, col + 1, Qt.AlignTop)  # level with its icon beside a long item
        self.checklist.setColumnStretch(1, 1)
        self.checklist.setColumnStretch(3, 1)

    def _accept(self):
        if self._last is None or self._last_key != self._spec_key():
            self.setCursor(Qt.WaitCursor)
            try:
                ok = self._check()
            finally:
                self.unsetCursor()
            if not ok:
                QMessageBox.warning(self, "Import problem", "The file cannot be imported; see the report.")
                return
        todo = self._required()
        if todo:
            QMessageBox.warning(self, "Declaration required", "\n\n".join(todo))
            return
        if self._conflicts:
            ans = QMessageBox.question(
                self, "Declaration looks wrong", "\n\n".join(self._conflicts) + "\n\nImport with this declaration anyway?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return
        self.accept()

    def done(self, r):  # noqa: D401 - stop pending checks when the dialog closes
        self.timer.stop()
        self._token += 1
        super().done(r)
