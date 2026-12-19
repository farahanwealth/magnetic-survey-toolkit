"""3D view: a grid as a relief surface, a grid with the Euler depth estimates made
from it, a survey's readings at their elevations, or the cells of a 3-D model.

Two engines draw the same views:

* **GPU** (PyVista/VTK, :mod:`magsurvey.viz.vtk3d`): lit surfaces, hidden
  surfaces, smooth rotation, the value under the mouse. Used when PyVista is
  installed and the graphics driver offers OpenGL 3.2 or later.
* **Simple** (matplotlib, :mod:`magsurvey.viz.scene3d`): everywhere else, e.g.
  remote desktops without OpenGL, or off screen. ``MAGSURVEY_3D=simple`` forces it.
"""

from __future__ import annotations

import os
import time

import matplotlib
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QMenu, QSizePolicy, QStackedWidget,
    QToolButton, QVBoxLayout, QWidget,
)

from magsurvey.core.dataset import GridDataset, SurveyDataset, VolumeDataset
from magsurvey.gui import theme as th
from magsurvey.gui.widgets.common import label, refresh_icons, tool
from magsurvey.viz.maps import COLORMAPS, DEFAULT_CMAP, MapStyle
from magsurvey.viz.scene3d import (
    RELIEF_HEIGHT, colorbar, plot_relief, plot_scene, plot_volume, scene_exaggeration, style_axes,
)

RELIEF, SCENE, READINGS = "Relief", "Depths below the grid", "Readings at their elevations"
CELLS = "Cells of the model"
MODE_TIPS = {
    RELIEF: "The grid as a surface: height and colour both show the field value.",
    SCENE: "The grid as a plane at its observation height, with the Euler depth estimates made from it "
           "drawn at their depths. All axes in metres.",
    READINGS: "Each reading at its position and elevation, coloured by its value.",
    CELLS: "The cells whose value is at least the chosen part of the largest value. The outline of the model "
           "depends on that choice: smooth models have no sharp edges.",
}
CAMERAS = (("oblique", "Oblique (from the south-south-west)"), ("top", "From above (map view)"),
           ("south", "From the south"), ("west", "From the west"))
EULER_QUANTITY = "Euler depth estimate"
ALL_SETS = "All Euler sets"

_GPU: tuple[bool, str] | None = None


def gpu_available() -> tuple[bool, str]:
    """(usable, reason if not) for the GPU engine; checked once per session."""
    global _GPU
    if _GPU is not None:
        return _GPU
    if os.environ.get("MAGSURVEY_3D", "").lower() in ("simple", "matplotlib", "off"):
        _GPU = (False, "the simple 3D view was chosen (MAGSURVEY_3D=simple)")
        return _GPU
    app = QGuiApplication.instance()
    if app is None or app.platformName() in ("offscreen", "minimal"):
        return False, "no screen to draw on"  # not cached: tests may create a real screen later
    try:
        import pyvista  # noqa: F401
        import pyvistaqt  # noqa: F401

        from magsurvey.viz.vtk3d import opengl_available
    except Exception as exc:  # noqa: BLE001
        _GPU = (False, f"PyVista/VTK is not available ({type(exc).__name__})")
        return _GPU
    _GPU = opengl_available()  # in a separate process: a bad driver cannot take the program down
    return _GPU


def _interactor_class():
    """pyvistaqt's QtInteractor, sized by the display scale of the screen the view
    is on. (VTK takes the scale of the screen under the mouse cursor, so with
    fractional scaling such as 125 % or 150 %, or two screens, it draws into only
    part of the view and reads mouse positions wrongly.)"""
    from pyvistaqt import QtInteractor

    class _Interactor(QtInteractor):
        def _getPixelRatio(self):  # noqa: N802 - VTK's name
            return self.devicePixelRatioF()

    return _Interactor


def euler_sets(project, grid_id: str) -> list:
    """Euler solution datasets made from the grid ``grid_id``."""
    out = []
    for did, e in project.dataset_entries().items():
        if grid_id in e.get("parents", []) and e.get("kind") != "grid":
            try:
                ds = project.get(did)
            except Exception:  # noqa: BLE001 - a missing file must not break the view
                continue
            if isinstance(ds, SurveyDataset) and ds.meta.quantity.startswith(EULER_QUANTITY):
                out.append(ds)
    return out


def _has_positions(ds) -> bool:
    return ds.has("x") and ds.has("y")


class View3D(QWidget):
    #: Text describing the point under the mouse (GPU engine), for the status bar.
    cursor_text = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        # -- the simple engine's canvas (always available)
        self.fig = Figure(figsize=(8, 5), constrained_layout=True)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.canvas)
        self.gpu = None  # pyvistaqt.QtInteractor, created when the tab is first shown
        self._creating = False
        self.engine = "simple"
        self._scene = None
        self._last_pick = 0.0
        # -- controls
        self.mode = QComboBox()
        self.mode.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.mode.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)  # its full name, even when narrow
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.sets = QComboBox()
        self.sets.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.sets.setToolTip("Which Euler solutions to show")
        self.sets.currentIndexChanged.connect(self._schedule)
        self.exag = QDoubleSpinBox(decimals=1, minimum=0.1, maximum=50.0, singleStep=0.5, value=1.0)
        self.exag.setPrefix("× ")
        self.exag.setKeyboardTracking(False)  # typing "10" redraws once, not for "1" and "10"
        self.exag.setMaximumWidth(84)
        self.exag.setToolTip("Vertical exaggeration. Relief: 1 = the field's range is 35 % of the larger side. "
                             "Depths and elevations: 1 = true scale.")
        self.exag.valueChanged.connect(self._schedule)
        self.cmap = QComboBox()
        self.cmap.addItems(COLORMAPS)
        self.cmap.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.cmap.setMaximumWidth(120)
        self.cmap.currentTextChanged.connect(self._schedule)
        self.cmap.activated.connect(self._cmap_chosen)  # the user's choice only, not a change of dataset
        self.cutoff = QDoubleSpinBox(decimals=0, minimum=1, maximum=99, singleStep=5, value=50)
        self.cutoff.setPrefix("≥ ")
        self.cutoff.setSuffix(" % of the largest")
        self.cutoff.setKeyboardTracking(False)
        self.cutoff.setToolTip("Only cells with at least this part of the model's largest value are drawn")
        self.cutoff.valueChanged.connect(self._schedule)
        self.contours = QCheckBox("Contours")
        self.contours.setToolTip("Contour lines on the relief surface")
        self.contours.toggled.connect(self._schedule)
        self.camera_btn = QToolButton()
        self.camera_btn.setText("View")
        self.camera_btn.setToolTip("Look from a set direction")
        self.camera_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.camera_btn)
        for key, text in CAMERAS:
            a = QAction(text, menu)
            a.triggered.connect(lambda _=False, k=key: self.set_camera(k))
            menu.addAction(a)
        self.camera_btn.setMenu(menu)
        home = tool("home", "Reset the view angle")
        home.clicked.connect(self._reset_view)
        save = tool("save", "Save the figure (print style: light background)")
        save.clicked.connect(self._save)
        # Toolbar: [Show + mode + sets] [Vertical, colour map, contours, buttons]; on a narrow view
        # the second group moves to a second row instead of squeezing the first.
        self.bar = QWidget()
        rows = QVBoxLayout(self.bar)
        rows.setContentsMargins(8, 6, 8, 2)
        rows.setSpacing(4)
        self._row1, self._row2 = QHBoxLayout(), QHBoxLayout()
        for r in (self._row1, self._row2):
            r.setSpacing(6)
            rows.addLayout(r)
        self._first = QWidget()
        fl = QHBoxLayout(self._first)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(6)
        fl.addWidget(label("Show", "muted"))
        fl.addWidget(self.mode)
        fl.addWidget(self.sets)
        fl.addWidget(self.cutoff)
        fl.addStretch(1)
        self._second = QWidget()
        sl = QHBoxLayout(self._second)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        sl.addWidget(label("Vertical", "muted"))
        sl.addWidget(self.exag)
        sl.addWidget(self.cmap)
        sl.addWidget(self.contours)
        sl.addStretch(1)
        sl.addWidget(self.camera_btn)
        sl.addWidget(home)
        sl.addWidget(save)
        self._row1.addWidget(self._first)
        self._row1.addWidget(self._second, 1)
        self._two_rows = False
        self.hint = label("", "faint", wrap=True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.bar)
        lay.addWidget(self.stack, 1)
        lay.addWidget(self.hint)
        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self.redraw)
        self._ds = None
        self._project = None
        self._euler: list = []
        self._grid_for_euler = None
        self._dirty = True
        self._view = None
        self._reset_angle = True  # the next drawing uses the default angle
        self._camera = "oblique"
        th.manager().changed.connect(lambda _t: (refresh_icons(self.bar), self.redraw()))
        self.show_nothing()

    # -- engines --------------------------------------------------------------
    def _ensure_engine(self) -> None:
        """Create the GPU view the first time the tab is shown, if it can be used."""
        if self.gpu is not None or self.engine == "gpu-failed" or self._creating:
            return
        ok, why = gpu_available()
        if not ok:
            self._simple_reason = why
            return
        # Creating VTK's native window lets Qt process pending events (e.g. a queued
        # redraw); without this guard they re-enter here and build a second view
        # inside the first, which then fails.
        self._creating = True
        try:
            gpu = _interactor_class()(self.stack, auto_update=False)
            self.gpu = gpu
            self._smoothing_on = False  # anti-aliasing: only after the first render (earlier, it crashes)
            self.gpu.iren.add_observer("MouseMoveEvent", self._on_mouse_move)
            self.stack.addWidget(self.gpu)
            self.engine = "gpu"
        except Exception as exc:  # noqa: BLE001 - fall back to the simple view
            self.gpu = None
            self.engine = "gpu-failed"
            self._simple_reason = f"the GPU view could not start ({exc})"
        finally:
            self._creating = False

    def _cmap_chosen(self, _index: int) -> None:
        from magsurvey.gui.widgets.map_view import remember_cmap

        remember_cmap(self._ds, self.cmap.currentText())

    def shutdown(self) -> None:
        """Release the GPU view (call before the window closes)."""
        if self.gpu is not None:
            try:
                self.gpu.close()
            except Exception:  # noqa: BLE001
                pass
            self.gpu._initialized = False  # pyvistaqt's destructor otherwise complains at exit
            self.gpu = None

    # -- data -----------------------------------------------------------------
    def show_nothing(self) -> None:
        self._ds, self._euler, self._grid_for_euler = None, [], None
        self._set_modes([RELIEF])
        self._set_sets([])
        self.redraw()

    def show_dataset(self, ds, project=None) -> None:
        """Remember the dataset; draw now if the view is visible, otherwise when shown.
        Never raises: a dataset that cannot be drawn shows a message instead."""
        self._ds, self._project = ds, project
        self._euler, self._grid_for_euler = [], None
        try:
            if isinstance(ds, GridDataset) and project is not None:
                self._euler = euler_sets(project, ds.id)
                if self._euler:
                    self._grid_for_euler = ds
            elif isinstance(ds, SurveyDataset) and ds.meta.quantity.startswith(EULER_QUANTITY) and project is not None:
                for p in (ds.meta.provenance.parents if ds.meta.provenance else ()):
                    g = project.get(p)
                    if isinstance(g, GridDataset):
                        self._grid_for_euler, self._euler = g, [ds]
                        break
        except Exception:  # noqa: BLE001 - related datasets are optional
            self._euler, self._grid_for_euler = [], None
        if isinstance(ds, VolumeDataset):
            self._set_modes([CELLS])
        elif isinstance(ds, GridDataset):
            keep = self.mode.currentText() if self.mode.count() > 1 else RELIEF
            self._set_modes([RELIEF, SCENE] if self._euler else [RELIEF], keep)
        elif self._grid_for_euler is not None:
            self._set_modes([SCENE])
        else:
            self._set_modes([READINGS])
        self._set_sets(self._euler)
        self.cmap.blockSignals(True)
        self.cmap.setCurrentText(_default_cmap(ds))
        self.cmap.blockSignals(False)
        self._reset_angle = True
        self._camera = "oblique"
        self._auto_exaggeration()
        self._dirty = True
        if self.isVisible():
            self.redraw()

    def _set_modes(self, modes: list[str], keep: str | None = None) -> None:
        self.mode.blockSignals(True)
        self.mode.clear()
        for m in modes:
            self.mode.addItem(m)
            self.mode.setItemData(self.mode.count() - 1, MODE_TIPS[m], 3)  # Qt.ToolTipRole
        if keep in modes:
            self.mode.setCurrentText(keep)
        self.mode.setEnabled(len(modes) > 1)
        self.mode.setToolTip(MODE_TIPS[self.mode.currentText()] if modes else "")
        self.mode.blockSignals(False)
        self._update_option_visibility()

    def _set_sets(self, sets: list) -> None:
        self.sets.blockSignals(True)
        self.sets.clear()
        if len(sets) > 1:
            self.sets.addItem(ALL_SETS)
        for e in sets:
            self.sets.addItem(e.name.split(" | ")[-1])
        self.sets.blockSignals(False)
        self._update_option_visibility()

    def _update_option_visibility(self) -> None:
        mode = self.mode.currentText()
        self.sets.setVisible(mode == SCENE and self.sets.count() > 1)
        self.cutoff.setVisible(mode == CELLS)
        self.contours.setVisible(mode == RELIEF and self.engine == "gpu")
        self.camera_btn.setVisible(self.engine == "gpu")

    def _selected_euler(self) -> list:
        if self.sets.count() <= 1 or self.sets.currentText() == ALL_SETS:
            return self._euler
        return [e for e in self._euler if e.name.split(" | ")[-1] == self.sets.currentText()]

    def _mode_changed(self) -> None:
        self.mode.setToolTip(MODE_TIPS.get(self.mode.currentText(), ""))
        self._reset_angle = True
        self._update_option_visibility()
        self._auto_exaggeration()
        self._schedule()

    def _auto_exaggeration(self) -> None:
        """A readable vertical exaggeration for the current dataset and view: 1 for
        the relief (its own scale); for depths and elevations, the value that makes
        their extent about 30 % (depths) or 15 % (elevations) of the larger side."""
        ds, value = self._ds, 1.0
        try:
            mode = self.mode.currentText()
            if mode == SCENE and self._grid_for_euler is not None:
                g = self._grid_for_euler
                side = max(g.nx * g.dx, g.ny * g.dy)
                d = np.concatenate([e.data["depth_below_datum"].to_numpy(float) for e in self._euler]) \
                    if self._euler else np.array([])
                zs = [self._observation_height()]
                if d.size and np.isfinite(d).any():
                    zs += [-float(np.nanmax(d)), -float(np.nanmin(d))]
                value = scene_exaggeration(side, max(zs) - min(zs), 0.3)
            elif mode == READINGS and ds is not None and _has_positions(ds) and ds.has("elevation"):
                x, y = ds.xy()
                z = np.asarray(ds.column("elevation"), float)
                side = max(float(np.nanmax(x) - np.nanmin(x)), float(np.nanmax(y) - np.nanmin(y)))
                value = scene_exaggeration(side, float(np.nanmax(z) - np.nanmin(z)), 0.15)
        except Exception:  # noqa: BLE001 - the default is fine
            value = 1.0
        self.exag.blockSignals(True)
        self.exag.setValue(value)
        self.exag.blockSignals(False)

    def _observation_height(self) -> float:
        e = self._euler[0] if self._euler else None
        if e is not None and e.meta.provenance:
            try:
                return float(e.meta.provenance.parameters.get("observation_height", 0.0))
            except (TypeError, ValueError):
                return 0.0
        return 0.0

    # -- events ---------------------------------------------------------------
    def showEvent(self, ev):  # noqa: N802
        super().showEvent(ev)
        self._ensure_engine()
        self._update_option_visibility()
        self._arrange_toolbar()
        if self._dirty:
            self.redraw()

    def resizeEvent(self, ev):  # noqa: N802
        super().resizeEvent(ev)
        self._arrange_toolbar()

    def _arrange_toolbar(self) -> None:
        need = self._first.sizeHint().width() + self._second.minimumSizeHint().width() + 30
        two = self.width() < need
        if two == self._two_rows:
            return
        self._two_rows = two
        (self._row1 if two else self._row2).removeWidget(self._second)
        if two:
            self._row2.addWidget(self._second, 1)
        else:
            self._row1.addWidget(self._second, 1)

    # -- drawing --------------------------------------------------------------
    def _schedule(self) -> None:
        self._timer.start()

    def _reset_view(self) -> None:
        self._reset_angle = True
        self._camera = "oblique"
        self.redraw()

    def set_camera(self, preset: str) -> None:
        """Look from a preset direction (GPU view)."""
        self._camera = preset
        if self.engine == "gpu" and self.gpu is not None:
            from magsurvey.viz.vtk3d import set_camera

            self._sync_size()
            sc = self._scene
            set_camera(self.gpu, preset, sc.fit_points if sc else None, sc.reserve_bottom if sc else 0.0)
            self.gpu.render()

    def _sync_size(self) -> None:
        """Give VTK the view's current size in device pixels before the camera is
        placed (VTK learns it from its own resize handler, which may not have run
        yet when the tab has just been shown)."""
        pl = self.gpu
        r = pl.devicePixelRatioF()
        w, h = max(1, int(round(pl.width() * r))), max(1, int(round(pl.height() * r)))
        if tuple(pl.render_window.GetSize()) != (w, h):
            pl.render_window.SetSize(w, h)
            pl.iren.interactor.SetSize(w, h)

    def redraw(self) -> None:
        if not self.isVisible():
            self._dirty = True
            return
        if self._creating:  # the GPU view is being built: draw when it is ready
            self._dirty = True
            QTimer.singleShot(50, self.redraw)
            return
        self._dirty = False
        self._ensure_engine()
        if self.engine == "gpu" and self._ds is not None and self._drawable():
            self.stack.setCurrentIndex(1)
            if self.gpu.width() < 50 or self.gpu.height() < 50:  # not laid out yet: draw once it has a size
                self._dirty = True
                QTimer.singleShot(60, self.redraw)
                return
            try:
                hint = self._render_gpu(th.current())
            except Exception as exc:  # noqa: BLE001 - a drawing problem must not break the interface
                hint = f"This dataset could not be drawn in 3D: {exc}"
            self.hint.setText(hint)
            return
        self.stack.setCurrentIndex(0)
        if self._reset_angle:  # new dataset, other view, or the reset button
            self._view, self._reset_angle = None, False
        else:  # keep the angle the user rotated to
            self._remember_view()
        self.fig.clear()
        try:
            hint = self._render_simple(self.fig, th.current(), self._view)
        except Exception as exc:  # noqa: BLE001
            self.fig.clear()
            hint = ""
            self._message(f"This dataset could not be drawn in 3D: {exc}")
        drawn = any(getattr(a, "name", "") == "3d" for a in self.fig.axes)
        for w in (self.exag, self.cmap):
            w.setEnabled(drawn)
        self.mode.setEnabled(drawn and self.mode.count() > 1)
        if drawn and self.engine != "gpu" and getattr(self, "_simple_reason", ""):
            hint += f" (Simple 3D view: {self._simple_reason}.)"
        self.hint.setText(hint)
        self.canvas.draw_idle()

    def _drawable(self) -> bool:
        ds = self._ds
        if ds is None:
            return False
        if isinstance(ds, SurveyDataset) and self._grid_for_euler is None and not _has_positions(ds):
            return False
        return True

    # -- the GPU engine ------------------------------------------------------
    def _render_gpu(self, t, pl=None) -> str:
        """Draw the current dataset with the GPU engine, on the 3D view or on ``pl``
        (an off-screen plotter, for exports). Returns the hint text."""
        from magsurvey.viz import vtk3d

        target = pl
        pl = pl if pl is not None else self.gpu
        keep = None if (self._reset_angle or target is not None) else pl.camera_position
        if target is None:
            self._reset_angle = False
        pl.clear()
        for k in list(pl.scalar_bars.keys()):
            pl.remove_scalar_bar(k)
        pl.set_background(t.surface)
        style = MapStyle(cmap=self.cmap.currentText())
        exag = self.exag.value()
        text, box = t.text_muted, t.border_strong
        ds = self._ds
        mode = self.mode.currentText()
        for w in (self.exag, self.cmap):
            w.setEnabled(True)
        self.mode.setEnabled(self.mode.count() > 1)
        if mode == SCENE and self._grid_for_euler is not None:
            sets = self._selected_euler()
            depths = {e.name.split(" | ")[-1]: (e.data["x"].to_numpy(float), e.data["y"].to_numpy(float),
                                                e.data["depth_below_datum"].to_numpy(float)) for e in sets}
            h = self._observation_height()
            self._scene = vtk3d.draw_depths(pl, self._grid_for_euler, h, depths, style, exaggeration=exag,
                                            text_colour=text, box_colour=box)
            lu = self._scene.length_unit
            n = sum(len(d[0]) for d in depths.values())
            hint = (f"{n} Euler depth estimate(s) below the grid, which is drawn at its observation height "
                    f"({h:g} {lu}). Each depth assumes the structural index in its name. "
                    f"Vertical × {exag:g} (× 1 = true scale).")
        elif isinstance(ds, VolumeDataset):
            self._scene = vtk3d.draw_volume(pl, ds, style, cutoff=self._cutoff_value(ds), exaggeration=exag,
                                            text_colour=text, box_colour=box)
            hint = self._volume_hint(ds, exag)
        elif isinstance(ds, GridDataset):
            self._scene = vtk3d.draw_relief(pl, ds, style, exaggeration=exag, contours=self.contours.isChecked(),
                                            text_colour=text, box_colour=box)
            hint = (f"Height and colour show the field value; vertical × {exag:g} makes its range "
                    f"{RELIEF_HEIGHT * exag:.0%} of the larger side.")
        else:
            self._scene = vtk3d.draw_readings(pl, ds, style, exaggeration=exag, text_colour=text, box_colour=box)
            hint = self._readings_hint(ds, exag)
        if target is not None:  # an export: the caller places the camera
            return hint
        self._sync_size()
        if keep is not None:
            pl.camera_position = keep
        else:
            vtk3d.set_camera(pl, self._camera, self._scene.fit_points, self._scene.reserve_bottom)
        pl.render()
        if not self._smoothing_on:  # smooth edges (FXAA), once the window has rendered
            self._smoothing_on = True
            try:
                pl.enable_anti_aliasing("fxaa")
                pl.render()
            except Exception:  # noqa: BLE001 - optional
                pass
        return (hint + " Drag to rotate, scroll to zoom, middle-drag to pan; the value under the mouse is shown "
                "in the status bar.")

    def _on_mouse_move(self, *_):
        """Read out the value under the mouse (GPU engine), at most 20 times a second."""
        now = time.perf_counter()
        if now - self._last_pick < 0.05 or self._scene is None or self.gpu is None:
            return
        self._last_pick = now
        try:
            from magsurvey.viz.vtk3d import pick, read_out

            x, y = self.gpu.iren.get_event_position()
            world = pick(self.gpu.renderer, self._scene, x, y)
            self.cursor_text.emit(read_out(self._scene, world) if world is not None else "")
        except Exception:  # noqa: BLE001 - a read-out must never disturb the view
            pass

    # -- the simple engine ---------------------------------------------------
    def _remember_view(self) -> None:
        axes = [a for a in self.fig.axes if getattr(a, "name", "") == "3d"]
        if axes:
            self._view = (axes[0].elev, axes[0].azim)

    def _render_simple(self, fig, t, view) -> str:
        """Draw the current dataset on ``fig`` in theme ``t``; returns the hint text."""
        ds = self._ds
        style = MapStyle(cmap=self.cmap.currentText())
        exag = self.exag.value()
        with matplotlib.rc_context(th.mpl_rc(t)):
            fig.set_facecolor(t.surface)
            if ds is None:
                return self._message("Select a grid to see it as a 3D surface, or a survey to see its readings at "
                                     "their elevations.", fig, t)
            if not self._drawable():
                return self._message(f"'{ds.name}' has no positions (x and y), for example a base-station time "
                                     "series: there is nothing to place in 3D.", fig, t)
            ax = fig.add_subplot(111, projection="3d")
            ax.set_facecolor(t.surface)
            mode = self.mode.currentText()
            if mode == SCENE and self._grid_for_euler is not None:
                g = self._grid_for_euler
                sets = self._selected_euler()
                depths = [(e.name.split(" | ")[-1], e.data["x"].to_numpy(float), e.data["y"].to_numpy(float),
                           e.data["depth_below_datum"].to_numpy(float)) for e in sets]
                h = self._observation_height()
                _, dsm = plot_scene(ax, grid=g, grid_height=h, depths=depths, style=style, exaggeration=exag)
                lu = _len_unit(g)
                if dsm is not None:
                    colorbar(fig, ax, dsm, f"Depth below the datum [{lu}]")
                n = sum(len(d[1]) for d in depths)
                hint = (f"{n} Euler depth estimate(s) below the grid, which is drawn at its observation height "
                        f"({h:g} {lu}). Each depth assumes the structural index in its name. "
                        f"Vertical × {exag:g} (× 1 = true scale).")
                if n == 0:
                    hint = "The Euler results of this grid have no accepted solutions. " + hint
                default = (18, -60)
            elif isinstance(ds, VolumeDataset):
                sm = plot_volume(ax, ds, style, cutoff=self._cutoff_value(ds), exaggeration=exag)
                colorbar(fig, ax, sm, f"[{ds.meta.field_unit}]")
                hint = self._volume_hint(ds, exag)
                default = (22, -60)
            elif isinstance(ds, GridDataset):
                sm = plot_relief(ax, ds, style, exaggeration=exag)
                colorbar(fig, ax, sm, f"[{ds.meta.field_unit}]")
                hint = (f"Height and colour show the field value; vertical × {exag:g} makes its range "
                        f"{RELIEF_HEIGHT * exag:.0%} of the larger side.")
                if not np.isfinite(ds.values).any():
                    hint = "The grid has no values."
                default = (35, -60)
            else:
                fsm, _ = plot_scene(ax, survey=ds, style=style, exaggeration=exag)
                if fsm is not None:
                    colorbar(fig, ax, fsm, f"[{ds.meta.field_unit}]")
                hint = self._readings_hint(ds, exag)
                default = (25, -60)
            style_axes(ax, pane=t.surface_alt if t.dark else "#F2F2F2", grid=t.border, text=t.text_muted)
            ax.view_init(*(view or default))
        return hint + " Drag to rotate."

    def _cutoff_value(self, ds) -> float:
        """The smallest size of a value drawn (always above zero: empty ground is not drawn)."""
        return self.cutoff.value() / 100 * ds.peak if ds.peak > 0 else np.inf

    def _volume_hint(self, ds, exag: float) -> str:
        if not ds.peak > 0:
            return "The model has no susceptibility anywhere."
        c = self._cutoff_value(ds)
        n = int((np.abs(ds.values) >= c).sum())
        sign = " (negative: magnetised against the field)" if np.nanmin(ds.values) <= -c else ""
        return (f"{n:,} of {ds.values.size:,} cells with at least {c:.3g} {ds.meta.field_unit}{sign}. The model is smooth, so "
                f"the size of the body shown depends on this choice. Vertical × {exag:g} (× 1 = true scale).")

    @staticmethod
    def _readings_hint(ds, exag: float) -> str:
        lu = _len_unit(ds)
        if not ds.has("elevation"):
            return "No elevation column is mapped: the readings are drawn at height 0."
        z = np.asarray(ds.column("elevation"), float)
        z = z[np.isfinite(z)]
        if not z.size:
            return "The elevation column has no values: nothing to place in 3D."
        if np.ptp(z) == 0:
            return f"All readings are at the same elevation ({z[0]:g} {lu}): the survey is level."
        return (f"Elevations {z.min():g}–{z.max():g} {lu}; vertical × {exag:g} (× 1 = true scale). "
                f"Colour shows the value of each reading.")

    def _message(self, text: str, fig=None, t=None) -> str:
        fig = fig or self.fig
        t = t or th.current()
        ax = fig.add_subplot(111)
        ax.axis("off")
        ax.text(0.5, 0.5, text, ha="center", va="center", wrap=True, color=t.text_muted)
        return ""

    # -- export ----------------------------------------------------------------
    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save 3D view", "view3d.png",
                                              "PNG (*.png);;PDF (*.pdf);;SVG (*.svg)")
        if path:
            self.export(path)

    def export(self, path: str, dpi: int = 300) -> None:
        """Save the current view in the print style (light theme), whatever the
        interface theme, as the maps are exported. The GPU view saves PNG images
        at twice the screen resolution."""
        if self.engine == "gpu" and self.gpu is not None and self.stack.currentIndex() == 1:
            self._export_gpu(path)
            return
        axes = [a for a in self.fig.axes if getattr(a, "name", "") == "3d"]
        view = (axes[0].elev, axes[0].azim) if axes else self._view
        fig = Figure(figsize=(self.fig.get_figwidth(), self.fig.get_figheight()), constrained_layout=True)
        self._render_simple(fig, th.THEMES["light"], view)
        fig.savefig(path, dpi=dpi, facecolor="white")


    def _export_gpu(self, path: str, factor: float = 2.0) -> None:
        """Redraw the current GPU view off screen, in the light print style, at
        ``factor`` × the view's size in device pixels, with the same camera and
        text scaled to match, and save it as PNG."""
        import pyvista as pv

        r = self.gpu.devicePixelRatioF()
        w = int(round(self.gpu.width() * r * factor))
        h = int(round(self.gpu.height() * r * factor))
        scene = self._scene
        cam = self.gpu.camera_position
        view_angle = self.gpu.camera.GetViewAngle()
        off = pv.Plotter(off_screen=True, window_size=(w, h))
        try:
            off.render_window.SetDPI(int(round(72 * r * factor)))
            self._render_gpu(th.THEMES["light"], off)
            off.set_background("white")
            off.camera_position = cam
            off.camera.SetViewAngle(view_angle)
            off.reset_camera_clipping_range()
            off.screenshot(path if path.lower().endswith(".png") else path + ".png")
        finally:
            off.close()
            self._scene = scene  # the read-out keeps referring to the view on screen

def _len_unit(ds) -> str:
    return {"metre": "m", "degree": "deg", "unknown": "units"}.get(ds.meta.xy_unit, ds.meta.xy_unit)


def _default_cmap(ds) -> str:
    from magsurvey.gui.widgets.map_view import MapView

    return MapView.default_cmap(ds) if ds is not None else DEFAULT_CMAP
