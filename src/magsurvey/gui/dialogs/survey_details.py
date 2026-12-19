"""Edit the survey details that the processing report states."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QVBoxLayout

from magsurvey.gui.widgets.common import Note, button, label
from magsurvey.project.survey import SURVEY_FIELDS, SURVEY_TYPES


class SurveyDetailsDialog(QDialog):
    def __init__(self, parent=None, survey: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("Survey details")
        self.setMinimumWidth(560)
        self._other = {k: v for k, v in (survey or {}).items() if k not in {f[0] for f in SURVEY_FIELDS}}
        self.fields: dict[str, QLineEdit | QComboBox] = {}
        form = QFormLayout()
        form.setVerticalSpacing(8)
        for key, lab, kind, hint in SURVEY_FIELDS:
            v = (survey or {}).get(key)
            if key == "survey_type":
                w = QComboBox()
                w.setEditable(True)
                w.addItems(("",) + SURVEY_TYPES)
                w.setCurrentText("" if v is None else str(v))
            else:
                w = QLineEdit("" if v is None else (f"{v:g}" if isinstance(v, float) else str(v)))
                w.setPlaceholderText(hint)
                if kind == "number":
                    w.textChanged.connect(self._validate)
            w.setToolTip(hint)
            self.fields[key] = w
            form.addRow(label(lab, "muted"), w)
        self.note = Note("These details head the processing report. Leave unknown ones empty.", "info")
        self.ok = button("Save", "primary")
        self.ok.clicked.connect(self.accept)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        b = QHBoxLayout()
        b.addStretch(1)
        b.addWidget(cancel)
        b.addWidget(self.ok)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(12)
        v.addWidget(label("Survey details", "title"))
        v.addLayout(form)
        v.addWidget(self.note)
        v.addLayout(b)
        self._validate()

    def _number(self, key: str) -> tuple[bool, float | None]:
        t = self.fields[key].text().strip().replace(",", ".")
        if not t:
            return True, None
        try:
            return True, float(t)
        except ValueError:
            return False, None

    def _validate(self, *_) -> None:
        bad = [lab for key, lab, kind, _ in SURVEY_FIELDS if kind == "number" and not self._number(key)[0]]
        for key, _, kind, _ in SURVEY_FIELDS:
            if kind == "number":
                w = self.fields[key]
                w.setProperty("invalid", not self._number(key)[0])
                w.style().unpolish(w)
                w.style().polish(w)
        self.ok.setEnabled(not bad)
        self.note.set_level("warn" if bad else "info")
        self.note.set_text(f"Not a number: {', '.join(bad)}." if bad else
                           "These details head the processing report. Leave unknown ones empty.")

    def values(self) -> dict:
        out = dict(self._other)
        for key, _, kind, _ in SURVEY_FIELDS:
            w = self.fields[key]
            if kind == "number":
                val = self._number(key)[1]
            else:
                val = (w.currentText() if isinstance(w, QComboBox) else w.text()).strip() or None
            if val is not None:
                out[key] = val
        return out
