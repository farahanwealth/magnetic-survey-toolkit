"""Import geomagnetic observatory data (IAGA-2002) as a base station.

The files are read as soon as they are chosen, so the station, data type, time
span and the total field that will be used are shown before anything is
imported. A file the reader refuses cannot be imported from here.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QVBoxLayout,
)

from magsurvey.gui.widgets.common import Note, button, label

F_SOURCES = [
    ("auto", "Scalar F from the file (or F(v) − G); otherwise F from the vector components"),
    ("scalar", "Scalar F only: refuse files without it"),
    ("vector", "F computed from the vector components (not absolute for variation data)"),
]
TIME_ZONES = ["UTC", "Africa/Lagos", "Etc/GMT-1", "Etc/GMT+1"]


class IagaImportDialog(QDialog):
    def __init__(self, parent=None, paths: list[str] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Import observatory data (IAGA-2002)")
        self.setMinimumWidth(680)
        self.files = QLineEdit("; ".join(paths or []))
        self.files.setPlaceholderText("IAGA-2002 file(s) of one observatory, e.g. bou20240301vmin.min")
        browse = button("Choose files…", icon="folder")
        browse.clicked.connect(self._browse)
        self.tz = QComboBox(editable=True)
        self.tz.addItems(TIME_ZONES)
        self.tz.setToolTip("INTERMAGNET observatories time-stamp on UTC. Change only for a station documented to "
                           "log local time.")
        self.f_source = QComboBox()
        for v, t in F_SOURCES:
            self.f_source.addItem(t, v)
        self.name = QLineEdit()
        self.name.setPlaceholderText("automatic: station, date and data type")
        self.summary = QPlainTextEdit(readOnly=True)
        self.summary.setMinimumHeight(170)
        self.note = Note("Observatory data serve as a base station for diurnal correction. The variation at the "
                         "observatory resembles the variation over your survey less and less with distance; the "
                         "diurnal correction reports how far the observatory is.", "info")
        self.ok = button("Import", "primary", icon="import")
        self.ok.clicked.connect(self.accept)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(8)
        g.addWidget(label("Files", "muted"), 0, 0)
        g.addWidget(self.files, 0, 1)
        g.addWidget(browse, 0, 2)
        g.addWidget(label("Time zone", "muted"), 1, 0)
        g.addWidget(self.tz, 1, 1, 1, 2)
        g.addWidget(label("Total field", "muted"), 2, 0)
        g.addWidget(self.f_source, 2, 1, 1, 2)
        g.addWidget(label("Name", "muted"), 3, 0)
        g.addWidget(self.name, 3, 1, 1, 2)
        g.setColumnStretch(1, 1)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(12)
        v.addWidget(label("Import observatory data (IAGA-2002)", "title"))
        v.addLayout(g)
        v.addWidget(self.summary, 1)
        v.addWidget(self.note)
        b = QHBoxLayout()
        b.addStretch(1)
        b.addWidget(cancel)
        b.addWidget(self.ok)
        v.addLayout(b)
        self.files.textChanged.connect(self._check)
        self.tz.currentTextChanged.connect(self._check)
        self.f_source.currentIndexChanged.connect(self._check)
        self._check()

    def _browse(self) -> None:
        ps, _ = QFileDialog.getOpenFileNames(self, "IAGA-2002 files", "",
                                             "IAGA-2002 (*.min *.sec *.hor *.day *.txt *.iaga);;All files (*)")
        if ps:
            self.files.setText("; ".join(ps))

    def paths(self) -> list[str]:
        return [p.strip() for p in self.files.text().split(";") if p.strip()]

    def _check(self, *_) -> None:
        from magsurvey.core.errors import MagSurveyError
        from magsurvey.io.iaga2002 import read_iaga2002

        ps = self.paths()
        if not ps or not all(Path(p).is_file() for p in ps):
            self.summary.setPlainText("Choose one or more IAGA-2002 files of the same observatory.")
            self.ok.setEnabled(False)
            return
        try:
            ds, rep = read_iaga2002(ps, time_zone=self.tz.currentText().strip() or "UTC",
                                    f_source=self.f_source.currentData())
        except (MagSurveyError, OSError, ValueError) as exc:
            self.summary.setPlainText(f"✗ These files cannot be imported:\n{exc}")
            self.ok.setEnabled(False)
            return
        sv = ds.meta.survey
        t = ds.data["time_utc"]
        lines = [f"✓ {sv.get('station_name') or sv.get('observatory_code')} ({sv.get('observatory_code')}), "
                 f"{sv.get('station_latitude')}° N, {sv.get('station_longitude')}° E",
                 f"Data type: {sv.get('data_type')} ({rep.data_type}); elements {rep.reported}; "
                 f"interval {sv.get('data_interval_type')}",
                 f"{rep.n_records:,} records, {t.min():%Y-%m-%d %H:%M} to {t.max():%Y-%m-%d %H:%M} UTC",
                 f"Total field used: {rep.f_source}", ""]
        lines += [f"⚠ {w}" for w in rep.warnings] + [f"• {n}" for n in rep.notes]
        self.summary.setPlainText("\n".join(lines))
        self.ok.setEnabled(True)

    def values(self) -> dict:
        return {"paths": self.paths(), "time_zone": self.tz.currentText().strip() or "UTC",
                "f_source": self.f_source.currentData(), "name": self.name.text().strip()}
