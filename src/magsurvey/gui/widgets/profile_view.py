"""Profile viewer: survey lines (with QC flags and column comparison), grid
cross-sections (several grids stacked on a common distance axis) and vertical
sections through a 3-D model."""

from __future__ import annotations

import matplotlib
import numpy as np
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QSplitter, QVBoxLayout, QWidget,
)

from magsurvey.core.dataset import GridDataset, SurveyDataset, VolumeDataset
from magsurvey.gui import theme as th
from magsurvey.gui.widgets.common import button, label, refresh_icons, section, tool
from magsurvey.qc.lines import along_line_distance, line_groups


class ProfileView(QWidget):
    #: The user wants to model the profile drawn across a grid: grid id and end points.
    model_requested = Signal(str, float, float, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fig = Figure(figsize=(8, 4), constrained_layout=True)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.nav = NavigationToolbar2QT(self.canvas, self)
        self.nav.hide()
        self.line_combo = QComboBox()
        self.line_combo.setMinimumContentsLength(8)
        self.compare_combo = QComboBox()
        self.compare_combo.setMinimumContentsLength(12)
        self.grid_list = QListWidget()
        self.line_combo.currentIndexChanged.connect(self.redraw)
        self.compare_combo.currentIndexChanged.connect(self.redraw)
        self.grid_list.itemChanged.connect(self.redraw)
        self.prev_btn = tool("back", "Previous line")
        self.prev_btn.clicked.connect(lambda: self._step_line(-1))
        self.next_btn = tool("chevron-right", "Next line")
        self.next_btn.clicked.connect(lambda: self._step_line(1))
        home = tool("home", "Reset the view")
        home.clicked.connect(self.nav.home)
        self.zoom_btn = tool("zoom", "Zoom to a rectangle", checkable=True)
        self.zoom_btn.clicked.connect(lambda: (self.nav.zoom(), self.zoom_btn.setChecked(
            str(self.nav.mode) == "zoom rect")))
        save = tool("save", "Save the figure")
        save.clicked.connect(self._save)
        self.bar = QWidget()
        top = QHBoxLayout(self.bar)
        top.setContentsMargins(8, 6, 8, 2)
        top.setSpacing(4)
        self.line_label = label("Line", "muted")
        top.addWidget(self.line_label)
        top.addWidget(self.prev_btn)
        top.addWidget(self.line_combo)
        top.addWidget(self.next_btn)
        top.addSpacing(10)
        self.compare_label = label("Compare with", "muted")
        top.addWidget(self.compare_label)
        top.addWidget(self.compare_combo)
        top.addStretch(1)
        self.model_btn = button("Model this profile", icon="model")
        self.model_btn.setToolTip("Extract this profile and draw bodies under it in the Section tab")
        self.model_btn.clicked.connect(self._ask_model)
        top.addWidget(self.model_btn)
        top.addWidget(home)
        top.addWidget(self.zoom_btn)
        top.addWidget(save)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.bar)
        ll.addWidget(self.canvas, 1)
        self.right = QFrame()
        self.right.setObjectName("Panel")
        rl = QVBoxLayout(self.right)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.addWidget(section("Grids on the profile"))
        rl.addWidget(label("Tick grids to stack them on a common distance axis.", "faint", wrap=True))
        rl.addWidget(self.grid_list, 1)
        self.split = QSplitter()
        self.split.addWidget(left)
        self.split.addWidget(self.right)
        self.split.setSizes([700, 220])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.split)
        self._ds = None
        self._segment = None
        self._project = None
        self._groups = {}
        th.manager().changed.connect(lambda _t: (refresh_icons(self.bar), self.redraw()))
        self._mode("empty")
        self.redraw()

    def _mode(self, mode: str) -> None:
        survey = mode == "survey"
        for w in (self.line_label, self.prev_btn, self.line_combo, self.next_btn, self.compare_label,
                  self.compare_combo):
            w.setVisible(survey)
        self.right.setVisible(mode == "grid")
        self.model_btn.setVisible(mode == "grid")

    def _ask_model(self) -> None:
        if self._segment is not None and isinstance(self._ds, GridDataset):
            self.model_requested.emit(self._ds.id, *map(float, self._segment))

    def _step_line(self, d: int) -> None:
        i = self.line_combo.currentIndex() + d
        if 0 <= i < self.line_combo.count():
            self.line_combo.setCurrentIndex(i)

    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save profile", "profile.png", "PNG (*.png);;SVG (*.svg);;PDF (*.pdf)")
        if path:
            self.fig.savefig(path, dpi=300)

    # -- survey line profiles -------------------------------------------------
    def show_survey(self, ds: SurveyDataset) -> None:
        self._ds, self._segment = ds, None
        self.line_combo.blockSignals(True)
        self.compare_combo.blockSignals(True)
        self.line_combo.clear()
        self.compare_combo.clear()
        if ds.has("line"):
            self._groups = line_groups(ds.line_ids())
            self.line_combo.addItems([str(k) for k in self._groups])
        else:
            self._groups = {"all": np.arange(ds.n_records)}
            self.line_combo.addItem("all")
        num = [c for c in ds.data.columns if pd.api.types.is_numeric_dtype(ds.data[c]) and not c.startswith("qc_")
               and c != ds.roles.field and c != "_source_line"]
        self.compare_combo.addItem("(nothing)")
        self.compare_combo.addItems(num)
        self.line_combo.blockSignals(False)
        self.compare_combo.blockSignals(False)
        self.grid_list.clear()
        self._mode("survey")
        self.redraw()

    def show_nothing(self, text: str = "") -> None:
        self._ds, self._segment, self._project = None, None, None
        self._mode("empty")
        self._empty_text = text
        self.redraw()

    def showEvent(self, ev):  # noqa: N802
        super().showEvent(ev)
        if isinstance(self._ds, VolumeDataset):
            self.redraw()  # the colour scale may have been changed on the map

    # -- sections through a 3-D model ----------------------------------------------
    def show_volume(self, vol: VolumeDataset, segment: tuple | None = None) -> None:
        """The section along ``segment`` (x1, y1, x2, y2), or the two through the strongest cell."""
        self._ds, self._segment, self._project = vol, segment, None
        self._mode("empty")
        self.redraw()

    def _draw_volume(self, t) -> None:
        from magsurvey.gui.widgets.map_view import MapView
        from magsurvey.viz.volumes import plot_volume_section, value_label

        vol = self._ds
        cmap = MapView.default_cmap(vol)  # the colours of the map
        west, east, south, north = vol.extent
        _, i, j = vol.strongest()
        x, y = float(vol.x[j]), float(vol.y[i])
        if self._segment is not None:
            views = [(self._segment, ("A", "B"), "Section along the profile drawn on the map")]
        else:
            views = [((west, y, east, y), ("W", "E"), f"West–east through the strongest cell (N {y:,.0f})"),
                     ((x, south, x, north), ("S", "N"), f"South–north through the strongest cell (E {x:,.0f})")]
        axes = self.fig.subplots(len(views), 1, squeeze=False)[:, 0]
        m = None
        for ax, (seg, names, title) in zip(axes, views):
            m = plot_volume_section(ax, vol, *seg, labels=names, cmap=cmap)
            ax.set_title(title, pad=14)
        cb = self.fig.colorbar(m, ax=list(axes), shrink=0.85, label=value_label(vol))
        cb.outline.set_edgecolor(t.border_strong)

    # -- grid cross-sections -----------------------------------------------------
    def show_grid_profile(self, project, grid: GridDataset, x1, y1, x2, y2) -> None:
        self._project, self._ds = project, grid
        self._segment = (x1, y1, x2, y2)
        self.grid_list.blockSignals(True)
        self.grid_list.clear()
        for did, e in project.dataset_entries().items():
            if e["kind"] != "grid":
                continue
            item = QListWidgetItem(e["name"].split(" | ")[-1])
            item.setToolTip(e["name"])
            item.setData(Qt.UserRole, did)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if did == grid.id else Qt.Unchecked)
            self.grid_list.addItem(item)
        self.grid_list.blockSignals(False)
        self._mode("grid")
        self.redraw()

    def redraw(self, *_):
        t = th.current()
        with matplotlib.rc_context(th.mpl_rc(t)):
            self.fig.clear()
            self.fig.set_facecolor(t.surface)
            self._draw(t)
        self.nav.update()
        self.canvas.draw_idle()

    def _draw(self, t) -> None:
        if isinstance(self._ds, VolumeDataset):
            self._draw_volume(t)
            return
        if self._segment is not None and self._project is not None:
            x1, y1, x2, y2 = self._segment
            n = 400
            s = np.linspace(0, 1, n)
            xs, ys = x1 + s * (x2 - x1), y1 + s * (y2 - y1)
            dist = s * np.hypot(x2 - x1, y2 - y1)
            ids = [self.grid_list.item(i).data(Qt.UserRole) for i in range(self.grid_list.count())
                   if self.grid_list.item(i).checkState() == Qt.Checked]
            if not ids:
                self._message("Tick at least one grid on the right.", t)
                return
            axes = self.fig.subplots(len(ids), 1, sharex=True, squeeze=False)[:, 0]
            for ax, did in zip(axes, ids):
                g = self._project.get(did)
                ax.plot(dist, g.sample(xs, ys), lw=1.4, color=t.accent)
                ax.set_ylabel(g.meta.field_unit, fontsize=8)
                ax.set_title(g.name.split(" | ")[-1], fontsize=8.5, loc="left")
                ax.grid(True, lw=0.4)
            unit = {"metre": "m", "degree": "°"}.get(self._ds.meta.xy_unit, "grid units") if self._ds else ""
            axes[-1].set_xlabel(f"Distance from A [{unit}]")
            return
        if isinstance(self._ds, SurveyDataset) and self._ds.has("field"):
            ds = self._ds
            key = self.line_combo.currentText()
            idx = next((v for k, v in self._groups.items() if str(k) == key), None)
            if idx is None:
                return
            if ds.has("x") and ds.has("y"):
                x, y = ds.xy()
                d = along_line_distance(x[idx], y[idx])
                xlabel = "Distance along line"
            else:
                d = np.arange(idx.size, dtype=float)
                xlabel = "Record number"
            ax = self.fig.add_subplot(111)
            f = ds.field_values()[idx]
            ax.plot(d, f, lw=1.1, color=t.accent, label=ds.roles.field)
            comp = self.compare_combo.currentText()
            if comp and comp != "(nothing)":
                ax.plot(d, ds.data[comp].to_numpy(float)[idx], lw=1.0, alpha=0.85, color=t.kind_fg["total_field"],
                        label=comp)
            if "qc_any" in ds.data.columns:
                fl = ds.data["qc_any"].fillna(False).to_numpy(bool)[idx]
                if fl.any():
                    ax.plot(d[fl], f[fl], "o", mfc="none", mec=t.danger, mew=1.2, label=f"QC flagged ({int(fl.sum())})")
            ax.set_xlabel(xlabel)
            ax.set_ylabel(ds.meta.field_unit)
            ax.set_title(f"{ds.name.split(' | ')[-1]} — line {key}", loc="left")
            ax.grid(True, lw=0.4)
            ax.legend(fontsize=8)
            return
        if isinstance(self._ds, GridDataset):
            self._message("Draw a profile on the Map tab: choose the profile tool and click two points.", t)
            return
        self._message(getattr(self, "_empty_text", "") or "Select a survey dataset to see its lines, or draw a "
                      "profile across a grid on the Map tab.", t)

    def _message(self, text: str, t) -> None:
        ax = self.fig.add_subplot(111)
        ax.set_facecolor(t.surface)
        ax.text(0.5, 0.5, text, ha="center", va="center", color=t.text_faint, fontsize=10.5, wrap=True)
        ax.set_axis_off()

    def show_grid_hint(self, grid: GridDataset) -> None:
        self._ds, self._segment, self._project = grid, None, None
        self._mode("empty")
        self.redraw()
