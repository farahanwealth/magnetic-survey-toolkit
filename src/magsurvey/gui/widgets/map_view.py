"""Interactive map: grids and survey points, display controls, a live value
read-out under the cursor, a two-click profile tool, and a side-by-side
comparison of a result with the grid it was computed from (linked zoom)."""

from __future__ import annotations

import matplotlib
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLineEdit, QMenu,
    QSlider, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)
from scipy.spatial import cKDTree

from magsurvey.core.dataset import FieldKind, GridDataset, SurveyDataset, VolumeDataset
from magsurvey.gui import theme as th
from magsurvey.gui.widgets.common import label, refresh_icons, tool
from magsurvey.viz.maps import (COLORMAPS, DEFAULT_CMAP, DEFAULT_SIGNED_CMAP, STRETCHES, MapStyle, plot_grid,
                                plot_survey, style_colorbar, unit_label)
from magsurvey.viz.volumes import length_unit, volume_limits

CMAP_NOTES = {
    "magrainbow": "standard aeromagnetic colours (default), as on published maps; "
                  "the bright yellow and cyan bands can look like edges",
    "viridis": "perceptually uniform: equal steps in value look equal",
    "cividis": "perceptually uniform, colour-vision friendly",
    "magma": "perceptually uniform", "gray": "greyscale",
    "RdBu_r": "diverging, for zero-centred values (default for derivatives)", "coolwarm": "diverging",
    "turbo": "rainbow; not perceptually uniform: shows false edges",
    "Spectral_r": "diverging rainbow; not perceptually uniform",
}
#: Preferences: the user's last colour scale, for ordinary and for zero-centred data.
CMAP_KEY, SIGNED_CMAP_KEY = "map/cmap", "map/cmap_signed"


def zero_centred(ds) -> bool:
    """Derivatives and residuals (not the tilt angle), and models with negative values: shown in a diverging scale."""
    if ds.meta.field_kind is FieldKind.MODEL:
        return bool(np.nanmin(ds.values) < 0)
    return ds.meta.field_kind in (FieldKind.DERIVED, FieldKind.RESIDUAL) and "tilt" not in ds.meta.quantity


def remember_cmap(ds, name: str) -> None:
    """Make the colour scale the user chose their default for data of this kind."""
    if ds is not None and name in COLORMAPS:
        th.settings().setValue(SIGNED_CMAP_KEY if zero_centred(ds) else CMAP_KEY, name)
STRETCH_LABELS = {"histeq": "histogram equalised", "linear": "linear (1–99 %)", "symmetric": "symmetric about 0"}


def cmap_icon(name: str, w: int = 56, h: int = 12) -> QIcon:
    cm = matplotlib.colormaps[name]
    rgba = (cm(np.linspace(0, 1, w))[:, :3] * 255).astype(np.uint8)
    img = np.ascontiguousarray(np.repeat(rgba[None, :, :], h, axis=0))
    q = QImage(img.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    return QIcon(QPixmap.fromImage(q))


def map_coords(ds: SurveyDataset):
    """Plot coordinates of a survey: x/y if mapped, else longitude/latitude."""
    if ds.has("x") and ds.has("y"):
        return ds.xy()
    if ds.has("lon") and ds.has("lat"):
        return ds.values("lon"), ds.values("lat")
    return None


class MapView(QWidget):
    cursor_text = Signal(str)
    profile_drawn = Signal(float, float, float, float)
    window_requested = Signal(float, float, float, float)  # x min, x max, y min, y max of the area on show

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fig = Figure(figsize=(7, 6), constrained_layout=True)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.toolbar = NavigationToolbar2QT(self.canvas, self)  # used for pan/zoom/home; our own buttons drive it
        self.toolbar.hide()
        self._ds = None
        self._tree = None
        self._overlay = None
        self._parent_grid = None
        self._p1 = None
        self._axes_main = None

        # ---- controls (kept as attributes: they are the map's state)
        self.cmap = QComboBox()
        self.cmap.setIconSize(QSize(56, 12))
        for c in COLORMAPS:
            self.cmap.addItem(cmap_icon(c), c, c)
            self.cmap.setItemData(self.cmap.count() - 1, CMAP_NOTES.get(c, ""), Qt.ToolTipRole)
        self.cmap.setToolTip("Colour scale")
        self.cmap.setMinimumWidth(self.cmap_full_width())
        self.cmap.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cmap.setMinimumContentsLength(1)
        self.stretch = QComboBox()
        for s in STRETCHES:
            self.stretch.addItem(STRETCH_LABELS.get(s, s), s)
        self.stretch.setToolTip("How values are mapped to colours")
        self.shade = QCheckBox("Sun shading")
        self.sun_az = QDoubleSpinBox(minimum=0, maximum=360, value=45, suffix="°", singleStep=15)
        self.sun_az.setToolTip("Illumination azimuth (degrees from north): shading enhances features striking "
                               "perpendicular to it")
        self.contour = QLineEdit()
        self.contour.setPlaceholderText("none")
        self.contour.setToolTip("Contour interval in the units of the values (empty = no contours)")
        self.points = QCheckBox("Data points (survey the grid came from)")
        self.flags = QCheckBox("QC-flagged records")
        self.flags.setChecked(True)
        self.graticule = QCheckBox("Longitude/latitude grid lines")
        self.graticule.setToolTip("Longitude/latitude lines (needs a declared projected CRS)")
        for w in (self.cmap, self.stretch):
            w.currentIndexChanged.connect(self.redraw)
        self.cmap.activated.connect(lambda _i: remember_cmap(self._ds, self.cmap.currentData()))  # user's choice only
        for w in (self.shade, self.points, self.flags, self.graticule):
            w.toggled.connect(self.redraw)
        self.sun_az.valueChanged.connect(self.redraw)
        self.contour.returnPressed.connect(self.redraw)
        self.contour.editingFinished.connect(self._contour_done)

        # ---- toolbar
        self.home_btn = tool("home", "Reset the view")
        self.home_btn.clicked.connect(self._home)
        self.pan_btn = tool("pan", "Pan (drag the map)", checkable=True)
        self.pan_btn.clicked.connect(self._pan)
        self.zoom_btn = tool("zoom", "Zoom to a rectangle", checkable=True)
        self.zoom_btn.clicked.connect(self._zoom)
        self.profile_btn = tool("profile", "Draw a profile: click two points on a grid", checkable=True)
        self.profile_btn.toggled.connect(self._profile_mode)
        self.window_btn = tool("crop", "Cut out the area on show: zoom to it first, then click here")
        self.window_btn.clicked.connect(self._window)
        self.compare_btn = tool("compare", "Compare with the grid this result was computed from (linked zoom)",
                                checkable=True)
        self.compare_btn.toggled.connect(self.redraw)
        self.compare_btn.setEnabled(False)
        self.display_btn = tool("sliders", "Display options: stretch, shading, contours, overlays", text="Display")
        self.display_btn.setPopupMode(QToolButton.InstantPopup)
        self.display_btn.setMenu(self._display_menu())
        self.save_btn = tool("save", "Save the figure (PNG, SVG or PDF, 300 dpi)")
        self.save_btn.clicked.connect(self.save_figure)
        self.bar = QWidget()
        bl = QHBoxLayout(self.bar)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(2)
        for w in (self.home_btn, self.pan_btn, self.zoom_btn):
            bl.addWidget(w)
        bl.addSpacing(8)
        bl.addWidget(self.cmap)
        bl.addWidget(self.display_btn)
        bl.addSpacing(8)
        for w in (self.profile_btn, self.window_btn, self.compare_btn, self.save_btn):
            bl.addWidget(w)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.canvas, 1)
        self.depth_bar = QWidget()  # only for 3-D models: choose the layer
        db = QHBoxLayout(self.depth_bar)
        db.setContentsMargins(10, 2, 10, 4)
        db.addWidget(label("Depth slice", "muted"))
        self.depth = QSlider(Qt.Horizontal)
        self.depth.setPageStep(1)
        self.depth.setToolTip("The layer of the 3-D model shown on the map (arrow keys step through the layers)")
        self.depth.valueChanged.connect(self._layer_changed)
        self.depth_label = label("", "mono")
        db.addWidget(self.depth, 1)
        db.addWidget(self.depth_label)
        lay.addWidget(self.depth_bar)
        self.depth_bar.hide()
        self._volume = None
        self.canvas.mpl_connect("motion_notify_event", self._on_move)
        self.canvas.mpl_connect("button_press_event", self._on_click)
        th.manager().changed.connect(lambda _t: (refresh_icons(self.bar), self.redraw()))
        self._placeholder()

    def _display_menu(self) -> QMenu:
        m = QMenu(self)
        box = QFrame()
        f = QFormLayout(box)
        f.setContentsMargins(12, 10, 12, 10)
        f.setVerticalSpacing(8)
        f.addRow(label("Colour stretch", "muted"), self.stretch)
        sh = QHBoxLayout()
        sh.addWidget(self.shade)
        sh.addWidget(self.sun_az)
        f.addRow(label("Shading", "muted"), sh)
        f.addRow(label("Contour interval", "muted"), self.contour)
        f.addRow(label("Overlays", "muted"), self.points)
        f.addRow("", self.flags)
        f.addRow("", self.graticule)
        wa = QWidgetAction(m)
        wa.setDefaultWidget(box)
        m.addAction(wa)
        return m

    def _contour_done(self) -> None:
        if self.contour.isModified():
            self.contour.setModified(False)
            self.redraw()

    # ------------------------------------------------------------------ navigation
    def _sync_nav(self) -> None:
        mode = str(getattr(self.toolbar, "mode", ""))
        self.pan_btn.setChecked(mode == "pan/zoom")
        self.zoom_btn.setChecked(mode == "zoom rect")

    def _home(self) -> None:
        self.toolbar.home()

    def _pan(self) -> None:
        self.profile_btn.setChecked(False)
        self.toolbar.pan()
        self._sync_nav()

    def _zoom(self) -> None:
        self.profile_btn.setChecked(False)
        self.toolbar.zoom()
        self._sync_nav()

    def _window(self) -> None:
        """Ask for the part of the grid that is on show, no larger than the grid itself."""
        ds, ax = self._ds, self._axes_main
        if not isinstance(ds, GridDataset) or ax is None:
            return
        x0, x1, y0, y1 = ds.extent
        (ax0, ax1), (ay0, ay1) = sorted(ax.get_xlim()), sorted(ax.get_ylim())
        self.window_requested.emit(max(ax0, x0), min(ax1, x1), max(ay0, y0), min(ay1, y1))

    def _profile_mode(self, on: bool) -> None:
        if on:
            mode = str(getattr(self.toolbar, "mode", ""))
            if mode == "pan/zoom":
                self.toolbar.pan()
            elif mode == "zoom rect":
                self.toolbar.zoom()
            self._sync_nav()
            self.cursor_text.emit("Profile: click the start point A, then the end point B")
        self._p1 = None

    # ------------------------------------------------------------------ content
    def _placeholder(self, text: str = "Select a dataset to map it") -> None:
        t = th.current()
        self.fig.clear()
        self.fig.set_facecolor(t.surface)
        ax = self.fig.add_subplot(111)
        ax.set_facecolor(t.surface)
        ax.text(0.5, 0.5, text, ha="center", va="center", color=t.text_faint, fontsize=11,
                family=th.Fonts.ui())
        ax.set_axis_off()
        self._axes_main = None
        self.canvas.draw_idle()

    def _layer_changed(self, k: int) -> None:
        if self._volume is not None:
            self._ds = self._volume.layer(k)
            self._label_depth(k)
            self.redraw()

    def _label_depth(self, k: int) -> None:
        vol = self._volume
        self.depth_label.setText(f"{vol.depth_edges[k]:.4g}–{vol.depth_edges[k + 1]:.4g} {length_unit(vol)}  "
                                 f"(layer {k + 1} of {vol.nz})")

    def show_dataset(self, ds, overlay: SurveyDataset | None = None, parent_grid: GridDataset | None = None) -> None:
        self._volume = ds if isinstance(ds, VolumeDataset) else None
        self.depth_bar.setVisible(self._volume is not None)
        if self._volume is not None:
            k = ds.strongest()[0]
            self.depth.blockSignals(True)
            self.depth.setRange(0, ds.nz - 1)
            self.depth.setValue(k)
            self.depth.blockSignals(False)
            self._label_depth(k)
            ds = ds.layer(k)
        self._ds = ds
        self._overlay = overlay
        self._parent_grid = parent_grid if isinstance(ds, GridDataset) else None
        self._p1 = None
        self._tree = None
        self.compare_btn.blockSignals(True)
        if self._parent_grid is None:
            self.compare_btn.setChecked(False)
        self.compare_btn.setEnabled(self._parent_grid is not None)
        self.compare_btn.blockSignals(False)
        self.profile_btn.setEnabled(isinstance(ds, GridDataset))
        self.window_btn.setEnabled(isinstance(ds, GridDataset) and self._volume is None)
        for w in (self.cmap, self.stretch):
            w.blockSignals(True)
        self.cmap.setCurrentIndex(self.cmap.findData(self.default_cmap(ds)))
        if isinstance(ds, GridDataset):
            # a model's values are compared by their size; equalisation would make faint blur look like a body
            self.stretch.setCurrentIndex(self.stretch.findData(
                "linear" if ds.meta.field_kind is FieldKind.MODEL else "histeq"))
        for w in (self.cmap, self.stretch):
            w.blockSignals(False)
        if isinstance(ds, SurveyDataset) and map_coords(ds) is not None:
            x, y = map_coords(ds)
            ok = np.isfinite(x) & np.isfinite(y)
            pts = np.column_stack([x[ok], y[ok]])
            if len(pts):
                tree = cKDTree(pts)
                # typical station spacing, to avoid reporting a distant record's value at the cursor
                sample = pts[:: max(1, len(pts) // 2000)]
                d, _ = tree.query(sample, k=2) if len(pts) > 1 else (np.zeros((1, 2)), None)
                spacing = float(np.median(d[:, 1])) if len(pts) > 1 else 0.0
                self._tree = (tree, np.nonzero(ok)[0], spacing)
        self.points.setEnabled(overlay is not None)
        self.flags.setEnabled(isinstance(ds, SurveyDataset) and "qc_any" in ds.data.columns)
        self.graticule.setEnabled(bool(getattr(ds.meta, "crs", None)) and ds.meta.xy_unit != "degree")
        self.redraw()

    def cmap_full_width(self) -> int:
        """Width of the colour-scale box with room for the colour preview, the
        longest name and the arrow."""
        return 56 + max(self.cmap.fontMetrics().horizontalAdvance(c) for c in COLORMAPS) + 52

    @staticmethod
    def default_cmap(ds) -> str:
        """The user's last choice for data of this kind; otherwise the standard
        aeromagnetic colours, or a diverging scale for zero-centred data."""
        signed = zero_centred(ds)
        saved = str(th.settings().value(SIGNED_CMAP_KEY if signed else CMAP_KEY, ""))
        if saved in COLORMAPS:
            return saved
        return DEFAULT_SIGNED_CMAP if signed else DEFAULT_CMAP

    def style(self, screen: bool = False) -> MapStyle:
        """Current display settings. ``screen``: as drawn in the interface (no title, since
        the passport names the dataset; contours in the theme's ink); otherwise print-ready."""
        try:
            ci = float(self.contour.text()) if self.contour.text().strip() else None
        except ValueError:
            ci = None
        t = th.current()
        return MapStyle(cmap=self.cmap.currentData() or DEFAULT_CMAP, stretch=self.stretch.currentData() or "histeq",
                        shade=self.shade.isChecked(), sun_azimuth=self.sun_az.value(), contour_interval=ci,
                        contour_color=t.text if (screen and t.dark) else "k", title="" if screen else None,
                        graticule=self.graticule.isChecked() and self.graticule.isEnabled(),
                        limits=volume_limits(self._volume) if self._volume is not None else None)

    def redraw(self, *_):
        ds = self._ds
        if ds is None:
            self._placeholder()
            return
        t = th.current()
        with matplotlib.rc_context(th.mpl_rc(t)):
            self.fig.clear()
            self.fig.set_facecolor(t.surface)
            if isinstance(ds, GridDataset):
                if self.compare_btn.isChecked() and self._parent_grid is not None:
                    a = self.fig.add_subplot(121)
                    b = self.fig.add_subplot(122, sharex=a, sharey=a)
                    st_parent = MapStyle(**{**self.style(screen=True).__dict__, "cmap": self.default_cmap(self._parent_grid),
                                            "contour_interval": None, "scale_bar": False, "limits": None, "title": "Input: " +
                                            self._parent_grid.name.split(" | ")[-1]})
                    self._colorbar(plot_grid(a, self._parent_grid, st_parent), a, self._parent_grid, horizontal=True)
                    st = MapStyle(**{**self.style(screen=True).__dict__, "title": "Result: " + ds.name.split(" | ")[-1]})
                    self._colorbar(plot_grid(b, ds, st, self._overlay if self.points.isChecked() else None), b, ds,
                                   horizontal=True)
                    b.set_ylabel("")
                    self._axes_main = b
                else:
                    ax = self.fig.add_subplot(111)
                    m = plot_grid(ax, ds, self.style(screen=True), self._overlay if self.points.isChecked() else None)
                    self._colorbar(m, ax, ds)
                    self._axes_main = ax
            elif isinstance(ds, SurveyDataset) and map_coords(ds) is not None:
                ax = self.fig.add_subplot(111)
                flag = "qc_any" if (self.flags.isChecked() and "qc_any" in ds.data.columns) else None
                m = plot_survey(ax, ds, cmap=self.cmap.currentData() or DEFAULT_CMAP, flag_column=flag, title="",
                                graticule=self.graticule.isChecked() and self.graticule.isEnabled())
                if m is not None:
                    self._colorbar(m, ax, ds)
                self._axes_main = ax
            else:
                self._placeholder("This dataset has no coordinates to map (e.g. a base-station time series).\n"
                                  "Use the Table and Profile tabs.")
                return
        self.toolbar.update()  # reset the navigation history for the new axes
        self._sync_nav()
        self.canvas.draw_idle()

    def _colorbar(self, m, ax, ds, horizontal: bool = False) -> None:
        if horizontal:
            cb = self.fig.colorbar(m, ax=ax, orientation="horizontal", shrink=0.9, aspect=30, pad=0.02)
            style_colorbar(cb, m.norm, n_ticks=5)
        else:
            cb = self.fig.colorbar(m, ax=ax, shrink=0.85)
            style_colorbar(cb, m.norm)
        cb.set_label(unit_label(ds.meta), fontsize=8)
        cb.outline.set_edgecolor(th.current().border_strong)

    # ------------------------------------------------------------------ interaction
    def _on_move(self, ev):
        if ev.inaxes is None or self._ds is None or ev.xdata is None:
            return
        x, y = ev.xdata, ev.ydata
        ds = self._ds
        geo = getattr(ds.meta, "xy_unit", "") == "degree" or (isinstance(ds, SurveyDataset) and not ds.has("x"))
        pos = f"lon {x:.5f}°  lat {y:.5f}°" if geo else f"E {x:,.1f}  N {y:,.1f}"
        if isinstance(ds, GridDataset):
            g = self._parent_grid if (self.compare_btn.isChecked() and self._parent_grid is not None
                                      and ev.inaxes is not self._axes_main) else ds
            v = g.sample([x], [y])[0]
            txt = f"{pos}   ·   {'no data' if np.isnan(v) else f'{v:.5g} {g.meta.field_unit}'}"
        elif self._tree is not None and ds.has("field"):
            tree, rows, spacing = self._tree
            d, i = tree.query([x, y])
            row = rows[i]
            if spacing > 0 and d > 3 * spacing:
                txt = f"{pos}   ·   no record nearby (nearest is {d:.4g} away)"
            else:
                v = ds.field_values()[row]
                line = f" · line {ds.column('line')[row]}" if ds.has("line") else ""
                txt = (f"{pos}   ·   {v:.6g} {ds.meta.field_unit}   ·   nearest record #{row + 1}{line} "
                       f"(d = {d:.3g})")
        else:
            txt = pos
        if self.profile_btn.isChecked():
            txt = ("Profile: click the end point B   ·   " if self._p1 else "Profile: click the start point A   ·   ") + txt
        self.cursor_text.emit(txt)

    def _on_click(self, ev):
        if not self.profile_btn.isChecked() or ev.inaxes is None or not isinstance(self._ds, GridDataset):
            return
        if str(getattr(self.toolbar, "mode", "")):  # pan/zoom active
            return
        t = th.current()
        if self._p1 is None:
            self._p1 = (ev.xdata, ev.ydata)
            ev.inaxes.plot([ev.xdata], [ev.ydata], "+", color="k", ms=14, mew=2)
            self.canvas.draw_idle()
            return
        x1, y1 = self._p1
        x2, y2 = ev.xdata, ev.ydata
        ev.inaxes.plot([x1, x2], [y1, y2], "-", color="k", lw=1.8)
        for (px, py), name in (((x1, y1), "A"), ((x2, y2), "B")):
            ev.inaxes.annotate(name, (px, py), fontsize=10, fontweight="bold", color="k",
                               bbox=dict(boxstyle="round,pad=0.2", fc="white", ec=t.border_strong, alpha=0.85))
        self.canvas.draw_idle()
        self._p1 = None
        self.profile_btn.setChecked(False)
        self.profile_drawn.emit(x1, y1, x2, y2)

    def save_figure(self):
        name = (self._ds.name.split(" | ")[-1] if self._ds is not None else "map").replace(" ", "_")
        path, _ = QFileDialog.getSaveFileName(self, "Save figure", f"{name}.png",
                                              "PNG (*.png);;SVG (*.svg);;PDF (*.pdf)")
        if not path:
            return
        compare = self.compare_btn.isChecked() and self._parent_grid is not None
        if self._ds is not None and not (compare and not th.current().dark):
            # print-ready (light, titled) figure, whatever the screen theme
            from magsurvey.viz.maps import grid_figure, survey_figure

            ds = self._ds
            if isinstance(ds, GridDataset):
                fig = grid_figure(ds, self.style())
            else:
                fig = survey_figure(ds, flag_column="qc_any" if "qc_any" in ds.data.columns else None)
            fig.savefig(path, dpi=300)
        else:
            self.fig.savefig(path, dpi=300)
