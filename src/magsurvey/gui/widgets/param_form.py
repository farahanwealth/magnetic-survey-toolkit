"""Parameter forms generated automatically from operation specifications.

Each parameter is shown as a block: label (with unit), input, and its help text
underneath, so nothing has to be discovered by hovering. Values are validated
as they are typed (the field turns red and says why). Advanced parameters sit in
a collapsible section. Choice values are shown with readable names; the stored
value (used in recipes and on the command line) is in the tooltip.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QCompleter, QLineEdit, QPlainTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from magsurvey.core.errors import ParameterError
from magsurvey.core.operations import OperationSpec, Param
from magsurvey.gui import theme as th
from magsurvey.gui.icons import themed
from magsurvey.gui.widgets.common import label

#: Readable names for choice values that are identifiers.
CHOICE_LABELS = {
    "fd": "finite differences", "fft": "wavenumber domain (FFT)",
    "median3": "median of 3 (recommended)", "hampel": "Hampel filter",
    "plane": "plane", "mean": "mean", "none": "none", "reflect": "mirror and taper", "zeros": "zeros",
    "set_nan": "set to no-data", "interpolate": "interpolate along the line", "remove_rows": "remove the rows",
    "time_column": "from the time column", "fixed_date": "a fixed date",
    "elevation_column": "from the elevation column", "constant": "a constant height",
    "ellipsoid": "above the ellipsoid", "mean_sea_level": "above mean sea level",
    "line_type_column": "from the line-type column", "direction": "by line direction",
    "ties_fixed_constant": "constant per line (ties fixed)", "ties_fixed_linear": "constant + trend per line (ties fixed)",
    "network_least_squares": "network least squares",
    "network_robust": "network, robust (Huber)",
    "minimum_curvature": "minimum curvature (recommended)", "linear": "linear (triangulation)",
    "cubic": "cubic (triangulation)", "idw": "inverse distance weighting", "nearest": "nearest neighbour",
    "block_mean": "block mean", "block_median": "block median",
    "butterworth": "Butterworth", "gaussian": "Gaussian",
    "edge_level": "median along the edges", "fit_constant": "constant, fitted with the model",
    "fit_plane": "plane, fitted with the model", "susceptibility": "susceptibility only",
    "position": "susceptibility and position", "shape": "susceptibility and shape",
    "keep": "keep as it is", "total_field": "total field", "anomaly": "anomaly", "regional": "regional",
    "residual": "residual", "derived": "derived", "model": "model of the ground", "unknown": "unknown",
    "NS": "north–south", "EW": "east–west", "median": "median", "first": "first reading", "value": "a given value",
}


def choice_label(v: Any) -> str:
    return CHOICE_LABELS.get(str(v), str(v).replace("_", " "))


class ParamForm(QWidget):
    """Builds one input widget per :class:`Param`; advanced ones are collapsible."""

    validity_changed = Signal(bool)

    def __init__(self, spec: OperationSpec, columns: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.spec = spec
        self._widgets: dict[str, QWidget] = {}
        self._errors: dict[str, QWidget] = {}
        self._helps: dict[str, QWidget] = {}
        self._valid = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        basic = [p for p in spec.params if not p.advanced]
        adv = [p for p in spec.params if p.advanced]
        if not spec.params:
            lay.addWidget(label("This operation has no parameters.", "muted"))
        for p in basic:
            lay.addWidget(self._block(p, columns or []))
        self._adv_box = QWidget()
        al = QVBoxLayout(self._adv_box)
        al.setContentsMargins(0, 4, 0, 0)
        al.setSpacing(10)
        for p in adv:
            al.addWidget(self._block(p, columns or []))
        if adv:
            self.adv_toggle = QToolButton()
            self.adv_toggle.setCheckable(True)
            self.adv_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            self.adv_toggle.setCursor(Qt.PointingHandCursor)
            self.adv_toggle.toggled.connect(self._toggle_adv)
            self._toggle_adv(False)
            lay.addWidget(self.adv_toggle, 0, Qt.AlignLeft)
            lay.addWidget(self._adv_box)
        else:
            self.adv_toggle = None
            self._adv_box.hide()
        lay.addStretch(1)
        for name in self._widgets:
            self._check(name)

    def _toggle_adv(self, on: bool) -> None:
        n = sum(1 for p in self.spec.params if p.advanced)
        self.adv_toggle.setText(("Hide" if on else "Show") + f" advanced parameters ({n})")
        self.adv_toggle.setIcon(themed("chevron-down" if on else "chevron-right", 14))
        self._adv_box.setVisible(on)

    # ------------------------------------------------------------------ building
    def _block(self, p: Param, columns: list[str]) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        rng = ""
        if p.minimum is not None and p.maximum is not None:
            rng = f"{p.minimum:g} – {p.maximum:g}"
        elif p.minimum is not None:
            rng = f"≥ {p.minimum:g}"
        elif p.maximum is not None:
            rng = f"≤ {p.maximum:g}"
        lab_txt = p.label or p.name.replace("_", " ").capitalize()
        if p.unit:
            lab_txt += f"  ({p.unit})"
        head = label(lab_txt, "cardtitle")
        head.setToolTip(f"Parameter name: {p.name}" + (f"; range {rng}" if rng else ""))
        w = self._make_widget(p, columns)
        w.setToolTip(f"{p.name}" + (f" — {p.help}" if p.help else ""))
        self._widgets[p.name] = w
        v.addWidget(head)
        v.addWidget(w)
        hint_parts = [p.help] if p.help else []
        if rng:
            hint_parts.append(f"Range {rng}.")
        if p.allow_none:
            hint_parts.append("Leave empty for automatic / not set.")
        hl = label(" ".join(hint_parts), "faint", wrap=True)
        hl.setVisible(bool(hint_parts))
        err = label("", "error", wrap=True)
        err.hide()
        v.addWidget(hl)
        v.addWidget(err)
        self._helps[p.name] = hl
        self._errors[p.name] = err
        return box

    def _make_widget(self, p: Param, columns: list[str]) -> QWidget:
        if p.kind == "bool":
            w = QCheckBox("Yes")
            w.setChecked(bool(p.default))
            return w
        if p.kind == "choice":
            w = QComboBox()
            for c in p.choices:
                w.addItem(choice_label(c), c)
                w.setItemData(w.count() - 1, f"value: {c}", Qt.ToolTipRole)
            if p.default is not None:
                k = w.findData(p.default)
                w.setCurrentIndex(max(0, k))
            return w
        if p.kind == "text":
            w = QPlainTextEdit()
            w.setPlainText("" if p.default is None else str(p.default))
            w.setMinimumHeight(110)
            w.setProperty("role", "code")
            w.textChanged.connect(lambda n=p.name: self._check(n))
            return w
        if p.kind == "column" and columns:
            w = QComboBox()
            w.setEditable(True)
            w.addItems(columns)
            w.setCurrentText("" if p.default is None else str(p.default))
            w.currentTextChanged.connect(lambda _t, n=p.name: self._check(n))
            return w
        w = QLineEdit()
        if p.default is not None:
            w.setText(", ".join(map(str, p.default)) if p.kind == "floats" else str(p.default))
        if p.allow_none:
            w.setPlaceholderText("automatic")
        elif p.default is None:
            w.setPlaceholderText("required")
        if p.kind in ("str", "column") and columns:
            w.setCompleter(QCompleter(columns))
        w.textChanged.connect(lambda _t, n=p.name: self._check(n))
        return w

    # ------------------------------------------------------------------ values
    def _raw(self, p: Param) -> Any:
        w = self._widgets[p.name]
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QComboBox):
            if w.isEditable():
                t = w.currentText().strip()
                return None if t == "" else t
            return w.currentData()
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText()
        t = w.text().strip()
        v = None if (t == "" and p.kind not in ("str",)) else t
        if p.kind == "str" and t == "" and p.default is None and not p.allow_none:
            v = None
        return v

    def _check(self, name: str) -> None:
        p = self.spec.param(name)
        w = self._widgets[name]
        try:
            p.validate(self._raw(p))
            msg = ""
        except ParameterError as exc:
            msg = str(exc)
        required_empty = msg.endswith("is required")
        err = self._errors[name]
        err.setText("" if required_empty else msg)
        err.setVisible(bool(msg) and not required_empty)
        if isinstance(w, (QLineEdit, QComboBox)):
            w.setProperty("invalid", bool(msg) and not required_empty)
            w.setProperty("required", required_empty)
            th.repolish(w)
        valid = self.validate() is None
        if valid != self._valid:
            self._valid = valid
            self.validity_changed.emit(valid)

    def values(self) -> dict[str, Any]:
        """Current values, validated against the specs (raises ParameterError)."""
        return {p.name: p.validate(self._raw(p)) for p in self.spec.params}

    def set_values(self, values: dict[str, Any]) -> None:
        for k, v in values.items():
            w = self._widgets.get(k)
            if w is None:
                continue
            if isinstance(w, QCheckBox):
                w.setChecked(bool(v))
            elif isinstance(w, QComboBox):
                if w.isEditable():
                    w.setCurrentText("" if v is None else str(v))
                else:
                    i = w.findData(v)
                    if i < 0:
                        i = w.findText(str(v))
                    if i >= 0:
                        w.setCurrentIndex(i)
            elif isinstance(w, QPlainTextEdit):
                w.setPlainText(str(v))
            else:
                if isinstance(v, (list, tuple)):
                    v = ", ".join(map(str, v))
                w.setText("" if v is None else str(v))
            self._check(k)

    def reset(self) -> None:
        self.set_values({p.name: p.default for p in self.spec.params})

    def validate(self) -> str | None:
        try:
            self.values()
        except ParameterError as exc:
            return str(exc)
        return None
