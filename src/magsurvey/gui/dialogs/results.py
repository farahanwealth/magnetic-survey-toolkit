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
    "gridding.kriging": [("variogram_range", "Variogram range", "", ".4g"),
                         ("variogram_nugget", "Nugget", "", ".3g"),
                         ("cv_rms_error", "Cross-validation RMS error", "", ".3g"),
                         ("cv_std_standardised_error", "Standardised errors: std (ideal 1)", "", ".2f")],
    "analysis.sample_grid": [("difference_rms", "Grid minus readings (RMS)", "", ".3g"),
                             ("tie_line_difference_rms", "... on the tie lines (RMS)", "", ".3g"),
                             ("tie_line_difference_median_abs", "... on the tie lines (median)", "", ".3g")],
    "gridding.equivalent_sources": [("sources", "Sources", "", "d"),
                                    ("source_depth", "Source depth", "", ".4g"),
                                    ("damping", "Damping", "", ".3g"),
                                    ("data_rms_misfit", "Misfit at the observations (RMS)", "", ".3g")],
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
        if spec.name == "gridding.kriging" and "variogram" in (res.tables or {}):
            tabs.addTab(self._variogram(res.tables["variogram"], rep), "Variogram")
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
    def _variogram(df, rep: dict) -> QWidget:
        from magsurvey.gridding.kriging import Variogram

        t = th.current()
        with matplotlib.rc_context(th.mpl_rc(t)):
            fig = Figure(figsize=(7, 4), constrained_layout=True)
            fig.set_facecolor(t.surface)
            ax = fig.add_subplot(111)
            pairs = np.asarray(df["pairs"], float)
            ax.scatter(df["lag"], df["gamma"], s=12 + 60 * pairs / max(pairs.max(), 1), color=t.accent, zorder=3,
                       label="experimental (dot size = number of pairs)")
            vg = rep.get("variogram") or {}
            if vg:
                h = np.linspace(0, float(np.max(df["lag"])) * 1.05, 200)[1:]
                model = Variogram(vg["model"], vg["nugget"], vg["sill"], vg["range"])
                ax.plot(h, model(h), "-", lw=2, color=t.kind_fg["total_field"],
                        label=f"{vg['model']} model: nugget {vg['nugget']:.3g}, sill {vg['sill']:.3g}, "
                              f"range {vg['range']:.4g}")
            ax.set_xlim(left=0)
            ax.set_ylim(bottom=0)
            ax.legend(loc="lower right")
            ax.set_xlabel("Lag distance h")
            ax.set_ylabel("Semivariance γ(h)")
            ax.set_title("Variogram", loc="left")
            ax.grid(True, lw=0.4)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 6, 0, 0)
        v.addWidget(FigureCanvasQTAgg(fig), 1)
        v.addWidget(label("γ(h) is half the mean squared difference between values h apart. The nugget (the value "
                          "at h → 0) is noise and very short-scale variation; the range is the distance beyond which "
                          "values are about uncorrelated. A curve that keeps rising has no sill: a regional trend.",
                          "faint", wrap=True))
        return w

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
