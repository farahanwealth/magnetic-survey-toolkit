"""Import a raster grid: choose the file, then declare what the values are."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QVBoxLayout

from magsurvey.gui.widgets.common import Note, button, label

GRID_KINDS = [
    ("anomaly", "Anomaly — main field already removed (e.g. NGSA residual magnetic intensity)"),
    ("total_field", "Total field — absolute values including the main field"),
    ("residual", "Residual — output of a regional–residual separation"),
    ("regional", "Regional — output of a regional–residual separation"),
    ("derived", "Derived — a transform such as a derivative, tilt or analytic signal"),
    ("unknown", "I don't know — some operations will be refused"),
]


class GridImportDialog(QDialog):
    def __init__(self, parent=None, path: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Import grid")
        self.setMinimumWidth(600)
        self.path = QLineEdit(path)
        self.path.setPlaceholderText("GeoTIFF, ESRI ASCII (.asc), Surfer or Geosoft (.grd) grid")
        browse = button("Choose file…", icon="folder")
        browse.clicked.connect(self._browse)
        self.kind = QComboBox()
        self.kind.addItem("— choose what the values are —", None)
        for v, t in GRID_KINDS:
            self.kind.addItem(t, v)
        self.unit = QLineEdit("nT")
        self.note = Note("Toolkit metadata (field kind, unit, CRS) is restored automatically from GeoTIFFs written "
                         "by this toolkit; for other files declare it here. The CRS is read from the file (for a Geosoft grid, from the "
                         ".grd.gi or .grd.xml file beside it).", "info")
        self.ok = button("Import grid", "primary", icon="import")
        self.ok.clicked.connect(self.accept)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(8)
        g.addWidget(label("File", "muted"), 0, 0)
        g.addWidget(self.path, 0, 1)
        g.addWidget(browse, 0, 2)
        g.addWidget(label("Values are", "muted"), 1, 0)
        g.addWidget(self.kind, 1, 1, 1, 2)
        g.addWidget(label("Unit", "muted"), 2, 0)
        g.addWidget(self.unit, 2, 1)
        g.setColumnStretch(1, 1)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(12)
        v.addWidget(label("Import grid", "title"))
        v.addLayout(g)
        v.addWidget(self.note)
        b = QHBoxLayout()
        b.addStretch(1)
        b.addWidget(cancel)
        b.addWidget(self.ok)
        v.addLayout(b)
        for w in (self.path,):
            w.textChanged.connect(self._validate)
        self.kind.currentIndexChanged.connect(self._validate)
        self._validate()

    def _browse(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Grid file", "", "Grids (*.tif *.tiff *.asc *.grd *.gxf);;All (*)")
        if p:
            self.path.setText(p)

    def _validate(self, *_) -> None:
        self.ok.setEnabled(Path(self.path.text().strip()).is_file() and self.kind.currentData() is not None)

    def values(self) -> tuple[str, str, str]:
        return self.path.text().strip(), self.kind.currentData(), self.unit.text().strip() or "nT"
