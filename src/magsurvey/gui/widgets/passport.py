"""The data passport: what the selected dataset *is*, always visible above the map.

Field kind, unit, coordinate reference system, size and the corrections applied
are the facts that decide which processing is valid next; most beginner errors
(an anomaly treated as a total field, degrees treated as metres) come from
losing sight of them.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout

from magsurvey.core.dataset import GridDataset, VolumeDataset
from magsurvey.gui.widgets.common import (
    CORRECTION_LABELS, ElidedLabel, button, clear_layout, kind_chip, label, status_chip,
)
from magsurvey.io.crs import crs_name


def _fmt_len(v: float, unit: str) -> str:
    if unit == "m" and v >= 1000 and abs(v / 1000 - round(v / 1000, 2)) < 1e-9:
        return f"{v / 1000:g} km"
    return f"{v:.4g} {unit}".strip()


def _crs_short(crs: str) -> str:
    """'EPSG:32633 · WGS 84 / UTM zone 33N' (the code first, so it survives truncation)."""
    full = crs_name(crs)
    if full.endswith(")") and "(" in full:
        name, code = full[:-1].rsplit("(", 1)
        return f"{code} · {name.strip()}"
    return full


def dataset_facts(ds) -> list[tuple[str, str]]:
    """(label, value) facts for the passport and tooltips."""
    m = ds.meta
    unit = {"metre": "m", "degree": "°", "unknown": "units"}.get(m.xy_unit, m.xy_unit)
    out = []
    if isinstance(ds, GridDataset):
        filled = float(np.isfinite(ds.values).mean())
        out.append(("Size", f"{ds.nx} × {ds.ny} nodes · {_fmt_len(ds.dx, unit)} cells"
                    + (f" · {filled:.0%} filled" if filled < 0.995 else "")))
    elif isinstance(ds, VolumeDataset):
        out.append(("Size", f"{ds.nx} × {ds.ny} × {ds.nz} cells of {_fmt_len(ds.dx, unit)}, to "
                            f"{_fmt_len(ds.depth_edges[-1], unit)} depth"))
    else:
        out.append(("Size", f"{ds.n_records:,} records"))
    out.append(("Unit", m.field_unit or "—"))
    out.append(("CRS", _crs_short(m.crs) if m.crs else "no CRS declared"))
    if m.time_zone and not isinstance(ds, (GridDataset, VolumeDataset)):
        out.append(("Time", f"UTC (clock declared as {m.time_zone})"))
    return out


class Passport(QFrame):
    warnings_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.title = QLabel()
        self.title.setProperty("role", "title")
        self.title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.subtitle = ElidedLabel("", "muted")
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        self.corr = QHBoxLayout()
        self.corr.setSpacing(5)
        self.facts = ElidedLabel("", "muted")
        self.warn_btn = button("", "ghost", icon="warn", icon_role="warn")
        self.warn_btn.clicked.connect(self.warnings_clicked.emit)
        self.warn_btn.hide()
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.title, 1)
        top.addLayout(self.chips)
        top.addWidget(self.warn_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 8, 12, 8)
        lay.setSpacing(3)
        mid = QHBoxLayout()
        mid.setSpacing(8)
        mid.addWidget(self.subtitle, 1)
        mid.addLayout(self.corr)
        lay.addLayout(top)
        lay.addLayout(mid)
        lay.addWidget(self.facts)
        self.clear()

    def clear(self, text: str = "No dataset selected") -> None:
        self.title.setText(text)
        self.title.setToolTip("")
        self.subtitle.setText("Select a dataset in the list on the left.")
        clear_layout(self.chips)
        clear_layout(self.corr)
        self.facts.setText("")
        self.warn_btn.hide()

    def show_dataset(self, ds) -> None:
        m = ds.meta
        parts = ds.name.split(" | ")
        self.title.setText(parts[-1] if len(parts) > 1 else ds.name)
        self.title.setToolTip(ds.name)
        lineage = " → ".join(parts[:-1])
        what = m.quantity or m.field_kind.description
        self.subtitle.setText(what + (f"   ·   from {lineage}" if lineage else ""))
        clear_layout(self.chips)
        self.chips.addWidget(kind_chip(m.field_kind.value, m.field_kind.description))
        if m.is_synthetic:
            self.chips.addWidget(status_chip("SYNTHETIC", "danger", "Computed from a forward model, not observed."))
        if not m.crs and getattr(m, "xy_unit", "") != "degree":
            self.chips.addWidget(status_chip("No CRS", "warn", "No coordinate reference system declared: IGRF removal, "
                                             "lon/lat grid lines and georeferenced export need one."))
        facts = [v for k, v in dataset_facts(ds) if not (k == "CRS" and not m.crs)]
        self.facts.setText("   ·   ".join(facts))
        clear_layout(self.corr)
        if m.field_kind.value == "model":
            self.corr.addWidget(label("one possible explanation of the data", "faint"))
        elif m.corrections:
            for c in m.corrections:
                self.corr.addWidget(status_chip("✓ " + CORRECTION_LABELS.get(c, c), "ok",
                                                "Correction recorded in this dataset's metadata"))
        else:
            self.corr.addWidget(label("no corrections recorded", "faint"))
        prov = m.provenance
        n = len(prov.warnings) if prov else 0
        self.warn_btn.setVisible(n > 0)
        self.warn_btn.setText(f"{n} warning{'s' if n != 1 else ''}")
        self.warn_btn.setToolTip("Scientific warnings recorded when this dataset was made — click to read them")
