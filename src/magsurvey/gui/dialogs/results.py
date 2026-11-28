"""Results of operations that report numbers rather than (only) datasets: IGRF
field parameters, power spectra, levelling statistics..."""

from __future__ import annotations

import json

import matplotlib
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QTableView, QTabWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from magsurvey.gui import theme as th
from magsurvey.gui.models import PandasModel
from magsurvey.gui.util import fit_to_screen
from magsurvey.gui.widgets.common import Note, label

#: Headline numbers per operation: (report key, label, unit, format)
HEADLINES = {
    "corrections.igrf_parameters": [("inclination_deg", "Inclination I", "°", ".2f"),
                                     ("declination_deg", "Declination D", "°", ".2f"),
                                     ("intensity_nT", "Intensity F", "nT", ",.0f")],
    "corrections.tie_line_levelling": [("crossovers", "Crossovers", "", "d"),
                                       ("misfit_rms_before", "RMS misfit before", "", ".3g"),
                                       ("misfit_rms_after", "RMS misfit after", "", ".3g")],
}


def _fmt(v) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, (list, tuple)):
        return ", ".join(_fmt(x) for x in v[:10]) + (" …" if len(v) > 10 else "")
    if isinstance(v, dict):
        return "; ".join(f"{k} = {_fmt(x)}" for k, x in v.items())
    return str(v)


class Stat(QFrame):
    def __init__(self, title: str, value: str, unit: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Sunken")
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(0)
        v.addWidget(label(title, "muted"))
        val = QLabel(f"{value}<span style='font-size:11pt; color:{th.current().text_muted}'> {unit}</span>")
        val.setTextFormat(Qt.RichText)
        val.setFont(th.font("display", 20, QFont.DemiBold))
        val.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(val)


class ResultsDialog(QDialog):
    def __init__(self, spec, res, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{spec.title} — results")
        fit_to_screen(self, 880, 660)
        rep = dict(res.report)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 12)
        lay.setSpacing(10)
        lay.addWidget(label(spec.title, "title"))
        lay.addWidget(label("Results are also stored in the processing history (History tab) and in the report.",
                            "muted", wrap=True))
        heads = [(k, t, u, f) for k, t, u, f in HEADLINES.get(spec.name, []) if isinstance(rep.get(k), (int, float))]
        if heads:
            row = QHBoxLayout()
            for k, t, u, f in heads:
                row.addWidget(Stat(t, format(rep[k], f), u))
            lay.addLayout(row)
        for w in res.warnings:
            lay.addWidget(Note(w, "warn"))
        tabs = QTabWidget()
        if spec.name == "analysis.power_spectrum" and "k" in rep:
            tabs.addTab(self._spectrum(rep), "Spectrum")
            rep = {k: v for k, v in rep.items() if k not in ("k", "wavelength", "power", "log_power", "counts")}
        tabs.addTab(self._kv_table(rep), "Results")
        for name, df in (res.tables or {}).items():
            tv = QTableView()
            tv.setModel(PandasModel(df))
            tv.setAlternatingRowColors(True)
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 6, 0, 0)
            bl.addWidget(label(f"{len(df):,} rows · saved with the project history", "faint"))
            bl.addWidget(tv, 1)
            tabs.addTab(box, name.replace("_", " ").capitalize())
        raw = QPlainTextEdit(readOnly=True)
        raw.setProperty("role", "code")
        raw.setPlainText(json.dumps(res.report, indent=2, default=str))
        tabs.addTab(raw, "Raw JSON")
        lay.addWidget(tabs, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    @staticmethod
    def _kv_table(rep: dict) -> QTableWidget:
        tw = QTableWidget(len(rep), 2)
        tw.setHorizontalHeaderLabels(["Quantity", "Value"])
        tw.verticalHeader().hide()
        tw.setAlternatingRowColors(True)
        tw.setEditTriggers(QTableWidget.NoEditTriggers)
        for i, (k, v) in enumerate(rep.items()):
            tw.setItem(i, 0, QTableWidgetItem(str(k).replace("_", " ")))
            tw.setItem(i, 1, QTableWidgetItem(_fmt(v)))
        tw.resizeColumnToContents(0)
        tw.horizontalHeader().setStretchLastSection(True)
        return tw

    @staticmethod
    def _spectrum(rep: dict) -> QWidget:
        t = th.current()
        with matplotlib.rc_context(th.mpl_rc(t)):
            fig = Figure(figsize=(7, 4), constrained_layout=True)
            fig.set_facecolor(t.surface)
            ax = fig.add_subplot(111)
            k = np.asarray(rep["k"])
            ax.plot(k, rep["log_power"], ".-", lw=0.9, ms=3, color=t.accent, label="ln P(k)")
            if "depth_fit" in rep:
                f = rep["depth_fit"]
                kk = np.linspace(f["k_min"], f["k_max"], 10)
                ax.plot(kk, f["intercept"] + f["slope"] * kk, "-", lw=2, color=t.kind_fg["total_field"],
                        label=f"fit: h = {f['depth']:.4g} (R² = {f['r2']:.3f})")
            ax.legend()
            ax.set_xlabel("Angular wavenumber k [rad / unit]")
            ax.set_ylabel("ln P(k)")
            ax.set_title("Radially averaged power spectrum", loc="left")
            ax.grid(True, lw=0.4)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 6, 0, 0)
        v.addWidget(FigureCanvasQTAgg(fig), 1)
        v.addWidget(label("Straight segments of ln P against k indicate ensembles of sources; the slope of a "
                          "segment is −2h (Spector & Grant). Choose filter cut-offs at breaks in slope.", "faint",
                          wrap=True))
        return w
