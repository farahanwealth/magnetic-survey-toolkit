"""Main application window.

Layout (left to right): the workflow rail (the processing chain), the dataset
list, the workspace (data passport + Map / Table / Profile / Details / History),
and the operation panel (suggested next steps, operations of the current stage,
and the self-explaining form of the selected operation). The header holds the
command palette (Ctrl+K), Import and the light/dark switch; the status bar shows
progress, the value under the cursor and the activity log.
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt, QThreadPool, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMessageBox,
    QProgressBar, QSplitter, QStackedWidget, QTableView, QToolButton, QVBoxLayout, QWidget,
)

from magsurvey._version import __version__
from magsurvey.core.dataset import GridDataset, SurveyDataset, VolumeDataset
from magsurvey.core.operations import REGISTRY, get_operation, run_operation
from magsurvey.gui import theme as th
from magsurvey.gui.dialogs.import_dialog import ImportDialog
from magsurvey.gui.icons import brand_pixmap, themed
from magsurvey.gui.models import PandasModel
from magsurvey.gui.util import fit_to_screen
from magsurvey.gui.widgets.activity import ActivityPanel, Toast, show_error, show_text
from magsurvey.gui.widgets.common import button, label, refresh_icons, tool
from magsurvey.gui.widgets.dataset_panel import DatasetPanel
from magsurvey.gui.widgets.details_view import DetailsView
from magsurvey.gui.widgets.history_view import HistoryView
from magsurvey.gui.widgets.map_view import MapView
from magsurvey.gui.widgets.operation_panel import OperationPanel
from magsurvey.gui.widgets.palette import CommandPalette
from magsurvey.gui.widgets.passport import Passport
from magsurvey.gui.widgets.profile_view import ProfileView
from magsurvey.gui.widgets.section_view import SectionView
from magsurvey.gui.widgets.view3d import View3D
from magsurvey.gui.widgets.rail import WorkflowRail
from magsurvey.gui.widgets.welcome import WelcomePage, forget_project, recent_projects, remember_project
from magsurvey.gui.workers import Worker
from magsurvey.guidance import stage_states, suggest_next_steps
from magsurvey.project import Project, ProjectError
from magsurvey.workflow import ACTIONS, KEYWORDS, PaletteEntry, stage_of

DOCS = Path(__file__).resolve().parents[3] / "docs"
#: The documentation online, rendered with its figures and equations. The Windows
#: application carries a copy in its docs folder for reading offline.
DOCS_URL = "https://github.com/farahanwealth/magnetic-survey-toolkit/{}/main/docs/{}"


def open_doc(rel: str) -> None:
    """Open a document: from a source checkout, the local file (it matches the
    code); in the Windows application, the rendered page online, since Windows
    has no viewer for Markdown files."""
    local = DOCS / rel
    if local.exists() and not getattr(sys, "frozen", False):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(local)))
    else:
        QDesktopServices.openUrl(QUrl(DOCS_URL.format("tree" if local.suffix == "" else "blob", rel)))


TABLE_EXT = {".csv", ".txt", ".xyz", ".dat", ".gdb"}
GRID_EXT = {".tif", ".tiff", ".asc", ".grd", ".gxf"}
TABS = ("Map", "Table", "Profile", "Details", "History", "3D", "Section")
TAB_ICONS = {"Map": "map", "Table": "table", "Profile": "chart", "Details": "info", "History": "history",
             "3D": "relief", "Section": "section"}


class HeaderBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Header")
        self.setFixedHeight(52)
        self.logo = QLabel()
        self.word = label("Magnetic Survey Toolkit", None)
        self.word.setFont(th.font("display", 12.5, QFont.DemiBold))
        self.sep = label("/", "faint")
        self.project = label("", "muted")
        self.project.setFont(th.font("ui", th.BASE_PT + 0.5, QFont.DemiBold))
        self.search = button("   Search operations and actions…", "search", icon="search", icon_role="faint")
        self.search.setMinimumWidth(300)
        self.search.setMaximumWidth(460)
        self.kbd = label("Ctrl K", "faint")
        self.import_btn = button("Import data", "primary", icon="import")
        self.theme_btn = tool("moon", "Switch between light and dark theme")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 6, 12, 6)
        lay.setSpacing(10)
        lay.addWidget(self.logo)
        lay.addWidget(self.word)
        lay.addWidget(self.sep)
        lay.addWidget(self.project)
        lay.addStretch(1)
        s = QHBoxLayout()
        s.setSpacing(0)
        s.addWidget(self.search)
        lay.addLayout(s)
        lay.addWidget(self.kbd)
        lay.addStretch(1)
        lay.addWidget(self.import_btn)
        lay.addWidget(self.theme_btn)
        self.restyle()

    def restyle(self) -> None:
        t = th.current()
        self.logo.setPixmap(brand_pixmap(32, t.accent, t.text, background=t.accent_soft))
        self.theme_btn.setIcon(themed("sun" if t.dark else "moon", 18))
        self.theme_btn.setProperty("icon_name", "sun" if t.dark else "moon")

    def set_project(self, name: str | None, path: str = "") -> None:
        self.sep.setVisible(bool(name))
        self.project.setText(name or "")
        self.project.setToolTip(path)
        self.import_btn.setVisible(bool(name))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Magnetic Survey Toolkit {__version__}")
        self.setAcceptDrops(True)
        fit_to_screen(self, 1500, 920, fraction=0.95)
        self.project: Project | None = None
        self.current_id: str | None = None
        self.pool = QThreadPool.globalInstance()
        self._busy = False
        self._busy_title = ""
        self._workers: set = set()

        # ---- header
        self.header = HeaderBar()
        self.header.search.clicked.connect(self.show_palette)
        self.header.import_btn.clicked.connect(lambda: self.import_table())
        self.header.theme_btn.clicked.connect(self.toggle_theme)

        # ---- welcome page
        self.welcome = WelcomePage()
        self.welcome.new_project.connect(self.new_project)
        self.welcome.open_project.connect(self.open_project_dialog)
        self.welcome.example_project.connect(self.example_project)
        self.welcome.open_recent.connect(self.open_project)

        # ---- workspace
        self.rail = WorkflowRail()
        self.rail.stage_selected.connect(self._stage_clicked)
        self.datasets = DatasetPanel()
        self.datasets.selected.connect(self._on_select)
        self.datasets.context_action.connect(self._dataset_action)
        self.tree = self.datasets.tree
        self.passport = Passport()
        self.passport.warnings_clicked.connect(self._show_warnings)
        self.map = MapView()
        self.table = QTableView()
        self.table.setAlternatingRowColors(True)
        self.table_model = PandasModel()
        self.table.setModel(self.table_model)
        self.profile = ProfileView()
        self.details = DetailsView()
        self.history = HistoryView()
        self.view3d = View3D()
        self.section = SectionView()
        self.section.save_requested.connect(self._save_section)
        self.section.message.connect(self._section_message)
        self.profile.model_requested.connect(self._model_profile)
        self._after_run = None  # called with the new dataset's id once the running operation has finished
        self.pages = QStackedWidget()
        for w in (self.map, self.table, self.profile, self.details, self.history, self.view3d, self.section):
            self.pages.addWidget(w)
        self.tabs_group = QButtonGroup(self)
        seg = QFrame()
        seg.setObjectName("Segmented")
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(3, 3, 3, 3)
        sl.setSpacing(2)
        for i, name in enumerate(TABS):
            b = QToolButton()
            b.setText(name)
            b.setIcon(themed(TAB_ICONS[name], 16))
            b.setProperty("icon_name", TAB_ICONS[name])
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setProperty("variant", "segment")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{name} (Ctrl+{i + 1})")
            self.tabs_group.addButton(b, i)
            sl.addWidget(b)
        self.tabs_group.idClicked.connect(self.show_tab)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(seg)
        top.addStretch(1)
        top.addWidget(self.map.bar)
        self.tab_row = top
        self.tool_row = QHBoxLayout()  # second row for the map tools on very narrow windows
        self.tool_row.setContentsMargins(0, 0, 0, 0)
        center = QFrame()
        center.setObjectName("Transparent")
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        cl.addWidget(self.passport)
        canvas_panel = QFrame()
        canvas_panel.setObjectName("Panel")
        cpl = QVBoxLayout(canvas_panel)
        cpl.setContentsMargins(8, 8, 8, 8)
        cpl.setSpacing(6)
        cpl.addLayout(top)
        cpl.addLayout(self.tool_row)
        cpl.addWidget(self.pages, 1)
        cl.addWidget(canvas_panel, 1)
        self.center = center
        self.toast = Toast(canvas_panel)
        self.canvas_panel = canvas_panel
        canvas_panel.installEventFilter(self)

        self.ops = OperationPanel()
        self.toolbox = self.ops  # name kept for scripts and tests
        self.ops.run_requested.connect(self.run_operation)
        self.ops.action_requested.connect(self.do_action)
        self.ops.stage_changed.connect(self.rail.set_current)

        self.body_split = QSplitter(Qt.Horizontal)
        self.body_split.addWidget(self.datasets)
        self.body_split.addWidget(center)
        self.body_split.addWidget(self.ops)
        self.body_split.setChildrenCollapsible(False)
        self.datasets.setMinimumWidth(210)
        self.ops.setMinimumWidth(300)
        center.setMinimumWidth(380)
        self.body_split.setStretchFactor(1, 1)
        W = self.width()  # side panels in proportion to the window, so small screens keep a usable map
        self.body_split.setSizes([int(0.17 * W), int(0.55 * W), int(0.26 * W)])

        self.activity = ActivityPanel()
        self.log = self.activity  # compatible: toPlainText()
        self.activity.counts_changed.connect(self._activity_counts)
        self.v_split = QSplitter(Qt.Vertical)
        self.v_split.addWidget(self.body_split)
        self.v_split.addWidget(self.activity)
        self.v_split.setChildrenCollapsible(True)
        self.v_split.setSizes([800, 0])

        work = QWidget()
        wl = QHBoxLayout(work)
        wl.setContentsMargins(0, 0, 10, 10)
        wl.setSpacing(10)
        wl.addWidget(self.rail)
        wl.addWidget(self.v_split, 1)
        self.workspace = work

        self.stack = QStackedWidget()
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(work)
        root = QWidget()
        rl = QVBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self.header)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 10, 0, 0)
        il.addWidget(self.stack)
        rl.addWidget(inner, 1)
        self.setCentralWidget(root)

        # ---- status bar
        self.busy_label = label("", "muted")
        self.progress = QProgressBar(maximumWidth=160)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.stop_btn = button("Stop", "ghost")
        self.stop_btn.setToolTip("Stop the running operation. Nothing is added to the project.")
        self.stop_btn.setVisible(False)
        self.stop_btn.clicked.connect(self.stop_operation)
        self._stop = None  # threading.Event of the running operation
        self.cursor_label = label("", "mono")
        self.activity_btn = button("Activity", "ghost", icon="activity")
        self.activity_btn.setCheckable(True)
        self.activity_btn.toggled.connect(self.show_activity)
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        sb.addWidget(self.busy_label)
        sb.addWidget(self.progress)
        sb.addWidget(self.stop_btn)
        sb.addWidget(self.cursor_label, 1)
        sb.addPermanentWidget(self.activity_btn)
        self.map.cursor_text.connect(self.cursor_label.setText)
        self.view3d.cursor_text.connect(self.cursor_label.setText)
        self.map.profile_drawn.connect(self._on_profile)
        self.map.window_requested.connect(self._on_window)

        self._build_menus()
        self._shortcuts()
        th.manager().changed.connect(self._theme_changed)
        self.show_tab(0)
        self.rail.set_current(self.ops.stage_key)
        self._update_actions()
        self.set_project(None)
        self._restore_state()
        self.message("Welcome. Create or open a project, or try the example project.")

    # ================================================================== menus & shortcuts
    def _act(self, menu, text, slot, shortcut=None, needs_project=False, needs_dataset=False):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setProperty("needs_project", needs_project)
        a.setProperty("needs_dataset", needs_dataset)
        menu.addAction(a)
        self._actions.append(a)
        return a

    def _build_menus(self):
        self._actions: list[QAction] = []
        mb = self.menuBar()
        f = mb.addMenu("&File")
        self._act(f, "&New project…", self.new_project, "Ctrl+N")
        self._act(f, "&Open project…", self.open_project_dialog, "Ctrl+O")
        self.recent_menu = f.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self._act(f, "E&xample project…", self.example_project)
        self._act(f, "&Close project", lambda: self.set_project(None), needs_project=True)
        f.addSeparator()
        self._act(f, "Import &table (CSV/TXT/XYZ/GDB)…", lambda: self.import_table(), "Ctrl+I", needs_project=True)
        self._act(f, "Import &grid (GeoTIFF, ASCII, Surfer, Geosoft)…", lambda: self.import_grid(), needs_project=True)
        self._act(f, "Import &observatory data (IAGA-2002)…", lambda: self.import_iaga2002(), needs_project=True)
        self._act(f, "Write example data &files…", self.generate_examples)
        f.addSeparator()
        self._act(f, "&Export selected dataset…", self.export_dataset, "Ctrl+E", needs_dataset=True)
        self._act(f, "Export processing &recipe…", self.export_recipe, needs_project=True)
        self._act(f, "Re&play recipe into this project…", self.replay_recipe, needs_project=True)
        f.addSeparator()
        self._act(f, "Processing report (&HTML)…", lambda: self.report(False), needs_project=True)
        self._act(f, "Processing report (&PDF)…", lambda: self.report(True), needs_project=True)
        f.addSeparator()
        self._act(f, "E&xit", self.close, "Ctrl+Q")
        d = mb.addMenu("&Dataset")
        self._act(d, "Declare / correct metadata…", lambda: self._goto_op("io.declare_metadata"), needs_dataset=True)
        self._act(d, "Run quality-control checks…", lambda: self._goto_op("qc.run_checks"), needs_dataset=True)
        self._act(d, "Remove selected derived dataset…", self.remove_dataset, needs_dataset=True)
        p = mb.addMenu("&Project")
        self._act(p, "Survey details…", self.edit_survey_metadata, needs_project=True)
        self._act(p, "Interpretation notes…", self.edit_notes, needs_project=True)
        self._act(p, "Verify raw files (SHA-256)", self.verify_raw, needs_project=True)
        self._act(p, "Open project folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.root))),
                  needs_project=True)
        v = mb.addMenu("&View")
        self._act(v, "Command palette…", self.show_palette)
        tg = QActionGroup(self)
        self.theme_actions = {}
        for key, text in (("light", "Light theme (Paper)"), ("dark", "Dark theme (Night)")):
            a = QAction(text, self, checkable=True)
            a.setChecked(th.current().name == key)
            a.triggered.connect(lambda _=False, k=key: th.manager().set(k))
            tg.addAction(a)
            v.addAction(a)
            self.theme_actions[key] = a
        v.addSeparator()
        for i, name in enumerate(TABS):
            self._act(v, f"{name}", lambda _=False, i=i: self.show_tab(i), f"Ctrl+{i + 1}")
        v.addSeparator()
        self.act_datasets = QAction("Datasets panel", self, checkable=True, checked=True)
        self.act_datasets.toggled.connect(self.datasets.setVisible)
        self.act_ops = QAction("Operations panel", self, checkable=True, checked=True)
        self.act_ops.toggled.connect(self.ops.setVisible)
        self.act_activity = QAction("Activity log", self, checkable=True)
        self.act_activity.toggled.connect(lambda on: self.activity_btn.setChecked(on))
        for a in (self.act_datasets, self.act_ops, self.act_activity):
            v.addAction(a)
        h = mb.addMenu("&Help")
        self._act(h, "User guide", lambda: open_doc("USER_GUIDE.md"))
        self._act(h, "Theory notes", lambda: open_doc("theory"))
        self._act(h, "Validation (accuracy checks)", lambda: open_doc("VALIDATION.md"))
        self._act(h, "Keyboard shortcuts", self.show_shortcuts)
        self._act(h, "About", self.about)

    def _shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.show_palette)
        QShortcut(QKeySequence("Ctrl+Shift+P"), self, activated=self.show_palette)

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        items = recent_projects()
        if not items:
            a = self.recent_menu.addAction("(none yet)")
            a.setEnabled(False)
        for pth in items:
            a = self.recent_menu.addAction(pth)
            a.triggered.connect(lambda _=False, pth=pth: self.open_project(pth))

    def _update_actions(self):
        for a in self._actions:
            ok = True
            if a.property("needs_project"):
                ok = self.project is not None
            if a.property("needs_dataset"):
                ok = self.project is not None and self.current_id is not None
            a.setEnabled(ok)

    def show_tab(self, i: int) -> None:
        self.pages.setCurrentIndex(i)
        b = self.tabs_group.button(i)
        if b is not None:
            b.setChecked(True)
        self.map.bar.setVisible(i == 0)
        self._adapt_tabs()

    def eventFilter(self, obj, ev):  # noqa: N802
        if obj is getattr(self, "canvas_panel", None) and ev.type() == ev.Type.Resize:
            self._adapt_tabs()
            self.toast.reposition()
        return super().eventFilter(obj, ev)

    def _adapt_tabs(self) -> None:
        """Fit the tabs and the map tools on one row, measured rather than guessed, so
        it holds for any font and display scale. Steps, as the panel narrows: inactive
        tabs show only their icons, then the Display button, then the colour-scale box
        shows only its colours; below that the map tools move to a second row."""
        if not hasattr(self, "canvas_panel"):
            return
        m, buttons = self.map, self.tabs_group.buttons()
        seg = buttons[0].parentWidget()
        margins = self.canvas_panel.layout().contentsMargins()
        avail = self.canvas_panel.width() - margins.left() - margins.right() - 2 * self.tab_row.spacing() - 8
        full_cmap = m.cmap_full_width()

        def width(w) -> int:
            w.layout().invalidate()  # measure the new arrangement, not the cached one
            return w.layout().sizeHint().width()

        def arrange(compact: bool, display_text: bool, cmap_full: bool) -> int:
            for b in buttons:
                b.setToolButtonStyle(Qt.ToolButtonIconOnly if (compact and not b.isChecked())
                                     else Qt.ToolButtonTextBesideIcon)
            m.display_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if display_text else Qt.ToolButtonIconOnly)
            m.cmap.setMinimumWidth(full_cmap if cmap_full else 78)
            return width(seg)

        if self.pages.currentIndex() != 0:  # no map tools: only the tab names need room
            if arrange(False, True, True) > avail:
                arrange(True, True, True)
            return
        two_rows = True
        for state in ((False, True, True), (True, True, True), (True, False, True), (True, False, False)):
            if arrange(*state) + width(m.bar) <= avail:
                two_rows = False
                break
        if two_rows:  # the tools have a row of their own
            compact = arrange(False, True, True) > avail
            arrange(compact, True, True)
            roomy = width(m.bar) <= avail
            arrange(compact, roomy, roomy)
        bar = m.bar
        if two_rows and self.tab_row.indexOf(bar) >= 0:
            self.tab_row.removeWidget(bar)
            self.tool_row.addWidget(bar)
            self.tool_row.addStretch(1)
        elif not two_rows and self.tool_row.indexOf(bar) >= 0:
            while self.tool_row.count():
                self.tool_row.takeAt(0)
            self.tab_row.addWidget(bar)

    # ================================================================== theme & state
    def toggle_theme(self) -> None:
        th.manager().toggle()

    def _theme_changed(self, t) -> None:
        self.header.restyle()
        refresh_icons(self)
        for k, a in self.theme_actions.items():
            a.setChecked(k == t.name)
        self.welcome.build()
        page = self.ops.stack.currentIndex()
        if self.ops.spec is not None:
            self.ops.select_operation(self.ops.spec.name)  # re-colours the teaching notes
        if page == 0:
            self.ops.show_browse()
        self.refresh(select=self.current_id)
        self.rail.update()
        for b in self.rail.buttons.values():
            b.update()

    def _restore_state(self) -> None:
        s = th.settings()
        sizes = s.value("body_split")
        if sizes:
            try:
                self.body_split.setSizes([int(x) for x in sizes])
            except (TypeError, ValueError):
                pass

    def closeEvent(self, e):  # noqa: N802
        th.settings().setValue("body_split", self.body_split.sizes())
        self.view3d.shutdown()
        self.stop_operation()  # otherwise the program would go on calculating without a window
        super().closeEvent(e)

    # ================================================================== messages
    def message(self, text: str, level: str = "info", details: str = "") -> None:
        self.activity.add(text, level, details)

    def _activity_counts(self, warn: int, err: int) -> None:
        txt = "Activity"
        if err:
            txt += f"  ·  {err} error{'s' if err > 1 else ''}"
        elif warn:
            txt += f"  ·  {warn} warning{'s' if warn > 1 else ''}"
        self.activity_btn.setText(txt)
        self.activity_btn.setProperty("icon_role", "danger" if err else ("warn" if warn else "muted"))
        self.activity_btn.setIcon(themed("activity", 16, self.activity_btn.property("icon_role")))

    def show_activity(self, on: bool) -> None:
        self.v_split.setSizes([600, 220] if on else [800, 0])
        self.act_activity.blockSignals(True)
        self.act_activity.setChecked(on)
        self.act_activity.blockSignals(False)
        if on:
            self.activity.mark_seen()

    def show_shortcuts(self) -> None:
        show_text(self, "Keyboard shortcuts", "Keyboard shortcuts", "\n".join([
            "Ctrl+K           Command palette: find any operation or action",
            "Ctrl+Enter       Run the operation shown in the operation panel",
            "Ctrl+I           Import a survey table",
            "Ctrl+E           Export the selected dataset",
            "Ctrl+1 … Ctrl+7  Map, Table, Profile, Details, History, 3D, Section",
            "Ctrl+N / Ctrl+O  New / open project",
            "Ctrl+Q           Quit"]))

    # ================================================================== command palette
    def _palette_entries(self) -> list[PaletteEntry]:
        out = []
        for name, spec in REGISTRY.items():
            if name in ("io.import_table", "io.import_grid", "io.import_iaga2002"):
                continue
            st = stage_of(name)
            out.append(PaletteEntry(f"op:{name}", spec.title, " ".join(spec.description.split())[:140],
                                    f"{KEYWORDS.get(name, '')} {name} {st.title if st else ''}",
                                    tag=st.short if st else ""))
        for key, (title, text) in ACTIONS.items():
            out.append(PaletteEntry(f"action:{key}", title, text, tag="action"))
        for key, title, text in (("new_project", "New project…", "Create a project folder"),
                                 ("open_project", "Open project…", "Open an existing project"),
                                 ("example_project", "Example project…", "Synthetic data with a known answer"),
                                 ("toggle_theme", "Switch light / dark theme", "Paper or Night"),
                                 ("activity", "Show activity log", "Warnings, errors and finished operations")):
            out.append(PaletteEntry(f"action:{key}", title, text, tag="app"))
        for i, name in enumerate(TABS):
            out.append(PaletteEntry(f"tab:{i}", f"Go to {name}", f"Show the {name.lower()} view", tag="view"))
        return out

    def show_palette(self) -> None:
        pal = CommandPalette(self._palette_entries(), self)
        pal.chosen.connect(self._palette_chosen)
        pal.popup(self)
        self._palette = pal

    def _palette_chosen(self, key: str) -> None:
        kind, _, val = key.partition(":")
        if kind == "op":
            if self.project is None:
                self.toast.show_message("Open or create a project first.", "info")
                return
            self.ops.show()
            self.ops.select_operation(val)
        elif kind == "tab":
            self.show_tab(int(val))
        else:
            self.do_action(val)

    def do_action(self, key: str) -> None:
        simple = {"new_project": self.new_project, "open_project": self.open_project_dialog,
                  "example_project": self.example_project, "toggle_theme": self.toggle_theme,
                  "activity": lambda: self.activity_btn.setChecked(True)}
        if key in simple:
            simple[key]()
            return
        if self.project is None:
            self.toast.show_message("Open or create a project first.", "info")
            return
        if key == "import_table":
            self.import_table()
        elif key == "import_grid":
            self.import_grid()
        elif key == "import_iaga2002":
            self.import_iaga2002()
        elif key == "export_dataset":
            if self.current_id is None:
                self.toast.show_message("Select a dataset to export.", "info")
            else:
                self.export_dataset()
        elif key == "report_html":
            self.report(False)
        elif key == "report_pdf":
            self.report(True)
        elif key == "export_recipe":
            self.export_recipe()
        elif key == "section_editor":
            self.show_tab(TABS.index("Section"))
        elif key == "compare":
            if self.map.compare_btn.isEnabled():
                self.show_tab(0)
                self.map.compare_btn.setChecked(True)
            else:
                self.toast.show_message("This grid has no input grid to compare with.", "info")

    # ================================================================== project
    def new_project(self):
        from magsurvey.gui.dialogs.new_project import NewProjectDialog

        dlg = NewProjectDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            p = Project.create(dlg.target(), dlg.name.text().strip(), description=dlg.description.text().strip())
        except (ProjectError, OSError) as exc:
            show_error(self, "Cannot create the project", str(exc))
            return
        self.set_project(p)

    def open_project_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Open project folder")
        if d:
            self.open_project(d)

    def open_project(self, path: str):
        try:
            self.set_project(Project.open(path))
        except ProjectError as exc:
            if not Path(path).exists():
                forget_project(path)
                self.welcome.build()
            show_error(self, "Cannot open the project", str(exc))

    def example_project(self):
        from magsurvey.gui.dialogs.new_project import NewProjectDialog

        dlg = NewProjectDialog(self, "Example project", name="Magnetic example project",
                               description="SYNTHETIC example data with a known answer, for learning.")
        if dlg.exec() != QDialog.Accepted:
            return
        from magsurvey.modelling.examples import make_example_project

        target, name = dlg.target(), dlg.name.text().strip()
        self._set_busy(True, "Creating the example project")
        w = Worker(lambda progress=None: make_example_project(target, name))
        self._workers.add(w)

        def done(p, w=w):
            self._workers.discard(w)
            self._set_busy(False)
            self.set_project(p)
            self.toast.show_message("Example project ready: three SYNTHETIC datasets imported with their declarations. "
                                    "Follow the suggested next steps on the right.", "ok", timeout_ms=9000)

        def failed(msg, tb, w=w):
            self._workers.discard(w)
            self._set_busy(False)
            show_error(self, "Example project not created", msg, tb)

        w.signals.finished.connect(done)
        w.signals.failed.connect(failed)
        w.setAutoDelete(False)
        self.pool.start(w)

    def set_project(self, project: Project | None):
        self.project = project
        self.current_id = None
        self.ops.set_project(project)
        if project is None:
            self.header.set_project(None)
            self.setWindowTitle(f"Magnetic Survey Toolkit {__version__}")
            self.welcome.build()
            self.stack.setCurrentIndex(0)
            self.refresh()
            return
        self.stack.setCurrentIndex(1)
        self.header.set_project(project.name, str(project.root))
        self.setWindowTitle(f"{project.name} — Magnetic Survey Toolkit {__version__}")
        remember_project(str(project.root))
        self.message(f"Project '{project.name}' opened ({project.root})")
        bad = [k for k, ok in project.verify_raw_files().items() if not ok]
        if bad:
            self.message(f"Raw file(s) changed or missing since import: {bad}", "warn")
        self.refresh()
        if not project.dataset_entries():
            self.ops.set_stage("import")

    def refresh(self, select: str | None = None):
        # populate() re-selects ``select``, which runs _on_select for it
        self.datasets.populate(self.project, select=select)
        self.history.set_project(self.project)
        self.rail.set_states(stage_states(self.project) if self.project else {})
        if self.project is None:
            self.passport.clear()
            self.map._ds = None
            self.map.redraw()
            self._update_actions()
            return
        if select is None or select not in self.datasets.items:
            self.current_id = None
            self._show_no_dataset()
        self.ops.refresh_inputs(prefer=self.current_id)
        self._update_actions()

    def _show_no_dataset(self) -> None:
        empty = not self.project.dataset_entries()
        self.passport.clear("No data yet" if empty else "No dataset selected")
        if empty:
            self.passport.subtitle.setText("Import a survey table (CSV, TXT, XYZ) or a grid to begin — or drop a "
                                           "file onto this window.")
        self.map._ds = None
        self.map._placeholder("Import data to begin: use 'Import data' at the top, or drop a file here"
                              if empty else "Select a dataset in the list to map it")
        self.table_model.set_frame(pd.DataFrame())
        self.details.show_nothing()
        self.profile.show_nothing()
        self.view3d.show_nothing()
        self.section.show_nothing()
        self.ops.set_suggestions(suggest_next_steps(self.project, None))

    def _on_select(self, did: str):
        if self.project is None or not did:
            return
        self.current_id = did
        ds = self.project.get(did)
        self.passport.show_dataset(ds)
        overlay = parent_grid = None
        if ds.meta.provenance:
            for p in ds.meta.provenance.parents:
                try:
                    cand = self.project.get(p)
                except ProjectError:
                    continue
                if isinstance(cand, SurveyDataset) and isinstance(ds, GridDataset):
                    overlay = cand
                if isinstance(cand, GridDataset) and parent_grid is None:
                    parent_grid = cand
        self.map.show_dataset(ds, overlay, parent_grid)
        if isinstance(ds, SurveyDataset):
            self.table_model.set_frame(ds.data)
            self.profile.show_survey(ds)
        else:
            summary = {k: str(v) for k, v in ds.summary().items()}
            self.table_model.set_frame(pd.DataFrame({"property": list(summary), "value": list(summary.values())}))
            if isinstance(ds, VolumeDataset):
                self.profile.show_volume(ds)
            else:
                self.profile.show_grid_hint(ds)
        self.details.show_dataset(ds, self.project)
        self.view3d.show_dataset(ds, self.project)
        self.section.show_dataset(ds, self.project)
        self.ops.set_current_dataset(did)
        try:
            self.ops.set_suggestions(suggest_next_steps(self.project, did))
        except Exception as exc:  # noqa: BLE001 - guidance must never block the interface
            self.ops.set_suggestions([])
            self.message(f"Could not compute suggestions: {exc}", "warn")
        self._update_actions()

    def _stage_clicked(self, key: str) -> None:
        self.ops.show()
        self.act_ops.setChecked(True)
        self.ops.set_stage(key)

    def _dataset_action(self, action: str, did: str) -> None:
        self.datasets.tree.setCurrentItem(self.datasets.items.get(did))
        if action == "export":
            self.export_dataset()
        elif action == "declare":
            self._goto_op("io.declare_metadata")
        elif action == "remove":
            self.remove_dataset()
        elif action == "operations":
            self.ops.show_browse()

    def _show_warnings(self) -> None:
        if self.current_id is None:
            return
        ds = self.project.get(self.current_id)
        w = ds.meta.provenance.warnings if ds.meta.provenance else ()
        show_text(self, "Scientific warnings", f"Warnings recorded when '{ds.name}' was produced",
                  "\n\n".join(f"• {x}" for x in w))

    # ================================================================== running operations
    def run_operation(self, name: str, inputs: dict, params: dict):
        if self.project is None or self._busy:
            return
        spec = get_operation(name)
        try:
            resolved = {k: self.project.get(v) for k, v in inputs.items()}
        except ProjectError as exc:
            show_error(self, "Input missing", str(exc))
            return
        self._set_busy(True, spec.title)
        self._stop = threading.Event()
        self.stop_btn.setEnabled(True)
        self.stop_btn.setVisible(True)
        w = Worker(run_operation, name, resolved, params, base_dir=str(self.project.root), cancel=self._stop.is_set)
        # Keep a Python reference while the task runs: otherwise the QRunnable and
        # its signal object can be garbage-collected and the result silently lost.
        self._workers.add(w)
        w.signals.finished.connect(lambda res, w=w: (self._workers.discard(w), self._on_done(spec, res)))
        w.signals.failed.connect(lambda msg, tb, w=w: (self._workers.discard(w),
                                                       self._on_failed(spec, msg, "" if w.expected else tb)))
        w.signals.progress.connect(self._progress)
        w.setAutoDelete(False)
        self.pool.start(w)

    def stop_operation(self) -> None:
        """Ask the running operation to stop; it does so at its next step, and its result is not kept."""
        if self._stop is not None:
            self._stop.set()
            self.stop_btn.setEnabled(False)
            self.busy_label.setText(f"{self._busy_title}: stopping…")

    def _progress(self, f: float, msg: str) -> None:
        if self._stop is not None and self._stop.is_set():
            return
        self.progress.setRange(0, 100)
        self.progress.setValue(int(100 * f))
        if msg:
            self.busy_label.setText(f"{self._busy_title}: {msg}")

    def _set_busy(self, busy: bool, title: str = ""):
        self._busy = busy
        self._busy_title = title
        self.progress.setVisible(busy)
        self.progress.setRange(0, 0 if busy else 100)
        if not busy:
            self._stop = None
            self.stop_btn.setVisible(False)
        self.busy_label.setText(f"Running: {title}…" if busy else "")
        self.ops.set_busy(busy)
        if busy:
            self.message(f"Running: {title} …")

    def _on_done(self, spec, res):
        self._set_busy(False)
        try:
            ids = self.project.register_result(res, role="import" if spec.name.startswith("io.import") else "derived")
        except Exception as exc:  # noqa: BLE001
            self._on_failed(spec, str(exc), "")
            return
        outs = ", ".join(d.name.split(" | ")[-1] for d in res.outputs) or "report only"
        self.message(f"Finished: {spec.title} ({res.step.duration_s:.2f} s) → {outs}", "ok")
        for wmsg in res.warnings:
            self.message(wmsg, "warn")
        self.refresh(select=ids[0] if ids else self.current_id)
        then, self._after_run = self._after_run, None
        if then is not None and ids:
            then(ids[0])
        n = len(res.warnings)
        self.toast.show_message(
            f"{spec.title} finished in {res.step.duration_s:.2f} s → {outs}"
            + (f"\n{n} scientific warning{'s' if n > 1 else ''} — read before using the result." if n else ""),
            "warn" if n else "ok", action_text="Read" if n else "",
            action=(lambda: self.activity_btn.setChecked(True)) if n else None)
        if not res.outputs or spec.name in ("analysis.power_spectrum", "corrections.tie_line_levelling",
                                            "gridding.kriging", "gridding.equivalent_sources", "analysis.sample_grid",
                                            "modelling.invert_susceptibility"):
            self._show_report(spec, res)

    def _on_failed(self, spec, msg, tb):
        stopped = self._stop is not None and self._stop.is_set() and not tb
        self._set_busy(False)
        self._after_run = None
        if stopped:
            self.message(f"{spec.title}: {msg}")
            self.toast.show_message(f"{spec.title}: {msg}", "info")
            return
        self.message(f"{spec.title} failed: {msg}", "error", details=tb)
        show_error(self, f"{spec.title} was not run", msg, tb)

    def _show_report(self, spec, res):
        from magsurvey.gui.dialogs.results import ResultsDialog

        dlg = ResultsDialog(spec, res, self)
        dlg.show()
        self._results = dlg

    def _goto_op(self, name: str):
        self.ops.show()
        self.act_ops.setChecked(True)
        self.ops.select_operation(name)

    def _section_message(self, text: str, level: str) -> None:
        self.message(text, level)
        self.toast.show_message(text, level)

    def _save_section(self, did: str, params: dict) -> None:
        """Store the model drawn in the Section tab (runs modelling.profile_model on its data)."""
        self.run_operation("modelling.profile_model", {"survey": did}, params)

    def _model_profile(self, grid_id: str, x1: float, y1: float, x2: float, y2: float) -> None:
        """Extract the profile drawn across a grid as a dataset and open it in the Section tab."""
        if self.project is None or self._busy:
            return
        g = self.project.get(grid_id)
        step = 0.5 * min(g.dx, g.dy)
        n = int(min(max(np.hypot(x2 - x1, y2 - y1) / step + 1, 50), 1000))
        self._after_run = lambda _did: self.show_tab(TABS.index("Section"))
        self.run_operation("analysis.profile", {"grid": grid_id}, {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "n_points": n})

    def _on_profile(self, x1, y1, x2, y2):
        ds = self.project.get(self.current_id) if self.current_id else None
        if isinstance(ds, VolumeDataset):
            self.profile.show_volume(ds, (x1, y1, x2, y2))
            self.show_tab(2)
            return
        if isinstance(ds, GridDataset):
            self.profile.show_grid_profile(self.project, ds, x1, y1, x2, y2)
            self.show_tab(2)
            self.message(f"Profile A({x1:.1f}, {y1:.1f}) → B({x2:.1f}, {y2:.1f}). To save it as a dataset, run "
                         "'Extract profile from grid' with these coordinates.")
            self.ops.select_operation("analysis.profile", inputs={"grid": ds.id},
                                      params={"x1": round(x1, 2), "y1": round(y1, 2), "x2": round(x2, 2),
                                              "y2": round(y2, 2)},
                                      note="The coordinates of the profile you drew were entered.")

    def _on_window(self, x0, x1, y0, y1):
        """Fill in 'Cut out part of a grid' with the area on show; running it stays the user's step."""
        ds = self.project.get(self.current_id) if self.current_id else None
        if not isinstance(ds, GridDataset):
            return
        inside = [n[(n >= lo) & (n <= hi)] for n, lo, hi in ((ds.x, x0, x1), (ds.y, y0, y1))]
        if min(len(n) for n in inside) < 2:
            self.message("The area on show holds fewer than 2 × 2 grid nodes: zoom out a little first.")
            return
        if all(len(n) == full for n, full in zip(inside, (ds.nx, ds.ny))):
            self.message("The whole grid is on show. Zoom to the area you want first, then click again.")
            return
        (wx, wy) = inside
        edges = {"x_min": wx[0], "x_max": wx[-1], "y_min": wy[0], "y_max": wy[-1]}
        self.ops.select_operation("gridding.window", inputs={"grid": ds.id},
                                  params={k: float(f"{v:.10g}") for k, v in edges.items()},
                                  note=f"The edges of the area on show were entered ({len(wx)} × {len(wy)} nodes).")

    # ================================================================== drag & drop
    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        for url in e.mimeData().urls():
            if not url.isLocalFile():
                continue
            p = Path(url.toLocalFile())
            if p.is_dir() and (p / "project.json").is_file():
                self.open_project(str(p))
                return
            if self.project is None:
                self.toast.show_message("Create or open a project first, then drop the file again.", "info")
                return
            from magsurvey.io.iaga2002 import looks_like_iaga2002

            if p.is_file() and looks_like_iaga2002(p):
                self.import_iaga2002([str(p)])
            elif p.suffix.lower() in TABLE_EXT:
                self.import_table(str(p))
            elif p.suffix.lower() in GRID_EXT:
                self.import_grid(str(p))
            else:
                self.toast.show_message(f"'{p.name}': not a supported table or grid file.", "warn")
            return

    # ================================================================== import / export
    def import_table(self, path: str | None = None):
        if self.project is None:
            return
        dlg = ImportDialog(self, path)
        if dlg.exec() != QDialog.Accepted:
            return
        spec = dlg.spec()
        # Copying and hashing the raw file can take a minute for a file of several GB: not in the GUI thread.
        self._set_busy(True, "Copy the raw file into the project")
        w = Worker(lambda progress=None: self.project.store_import_file(spec.path, spec.format))
        self._workers.add(w)

        def stored(rel, w=w):
            self._workers.discard(w)
            self._set_busy(False)
            d = spec.to_dict()
            d["path"] = rel
            self.run_operation("io.import_table", {}, {"spec": json.dumps(d)})

        def failed(msg, _tb, w=w):
            self._workers.discard(w)
            self._set_busy(False)
            show_error(self, "Import failed", msg)

        w.signals.finished.connect(stored)
        w.signals.failed.connect(failed)
        w.setAutoDelete(False)
        self.pool.start(w)

    def import_grid(self, path: str | None = None):
        if self.project is None:
            return
        from magsurvey.gui.dialogs.grid_import import GridImportDialog

        dlg = GridImportDialog(self, path or "")
        if dlg.exec() != QDialog.Accepted:
            return
        p, kind, unit = dlg.values()
        try:
            rel = self.project.store_raw_file(p)
        except (OSError, ProjectError) as exc:
            show_error(self, "Import failed", str(exc))
            return
        self.run_operation("io.import_grid", {}, {"path": rel, "field_kind": kind, "unit": unit})

    def import_iaga2002(self, paths: list[str] | None = None):
        if self.project is None:
            return
        from magsurvey.gui.dialogs.iaga_import import IagaImportDialog

        dlg = IagaImportDialog(self, paths)
        if dlg.exec() != QDialog.Accepted:
            return
        v = dlg.values()
        try:
            rels = [self.project.store_raw_file(p) for p in v["paths"]]
        except (OSError, ProjectError) as exc:
            show_error(self, "Import failed", str(exc))
            return
        self.run_operation("io.import_iaga2002", {}, {"path": ";".join(rels), "time_zone": v["time_zone"],
                                                     "f_source": v["f_source"], "name": v["name"]})

    def generate_examples(self):
        d = QFileDialog.getExistingDirectory(self, "Folder for the synthetic example data files")
        if not d:
            return
        from magsurvey.modelling.examples import make_all_examples

        paths = make_all_examples(d)
        self.message("Example data written: " + ", ".join(str(p) for p in paths.values()))
        QMessageBox.information(self, "Example data", "SYNTHETIC example datasets written to:\n" + d +
                                "\n\nImport them with Import data. See docs/USER_GUIDE.md for a walkthrough.")

    def export_dataset(self):
        ds = self.project.get(self.current_id)
        from magsurvey.viz.maps import grid_figure, survey_figure

        if isinstance(ds, GridDataset):
            filt = ("GeoTIFF (*.tif);;ESRI ASCII grid (*.asc);;Surfer ASCII grid (*.grd);;PNG figure (*.png);;"
                    "SVG figure (*.svg);;PDF figure (*.pdf)")
        elif isinstance(ds, VolumeDataset):
            filt = ("UBC-GIF mesh and model (*.msh);;CSV of all cells (*.csv);;VTK grid (*.vtr);;PNG figure (*.png);;"
                    "SVG figure (*.svg);;PDF figure (*.pdf)")
        else:
            filt = ("CSV + metadata (*.csv);;Geosoft-style XYZ (*.xyz);;GeoPackage points (*.gpkg);;PNG figure (*.png);;"
                    "SVG figure (*.svg);;PDF figure (*.pdf)")
        default = self.project.root / "exports" / ds.name.replace(" | ", "_").replace(" ", "_")
        path, _ = QFileDialog.getSaveFileName(self, "Export dataset", str(default), filt)
        if not path:
            return
        ext = Path(path).suffix.lower()
        try:
            if ext in (".png", ".svg", ".pdf"):
                if isinstance(ds, GridDataset):
                    fig = grid_figure(ds, self.map.style())
                elif isinstance(ds, VolumeDataset):
                    from magsurvey.viz.volumes import volume_figure
                    fig = volume_figure(ds, layer=self.map.depth.value(), cmap=self.map.style().cmap)
                elif "section_model" in ds.meta.extra:
                    from magsurvey.viz.sections import section_figure
                    fig = section_figure(ds)
                else:
                    fig = survey_figure(ds)
                fig.savefig(path, dpi=300)
            elif isinstance(ds, GridDataset):
                from magsurvey.io.grids import write_raster
                write_raster(ds, path)
            elif isinstance(ds, VolumeDataset):
                from magsurvey.io.volumes import write_volume
                write_volume(ds, path)
            elif ext == ".csv":
                from magsurvey.io.export import write_csv
                write_csv(ds, path)
            elif ext == ".xyz":
                from magsurvey.io.export import write_xyz
                write_xyz(ds, path)
            elif ext == ".gpkg":
                from magsurvey.io.export import write_geopackage
                write_geopackage(ds, path)
            else:
                raise ValueError(f"Unsupported extension {ext}")
        except Exception as exc:  # noqa: BLE001
            show_error(self, "Export failed", str(exc))
            return
        self.message(f"Exported '{ds.name}' to {path}", "ok")
        self.toast.show_message(f"Exported to {Path(path).name}", "ok", action_text="Show folder",
                                action=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent))))

    def export_recipe(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save recipe", str(self.project.root / "recipe.json"), "JSON (*.json)")
        if path:
            ids = [self.current_id] if self.current_id else None
            self.project.save_recipe(path, ids)
            self.message(f"Recipe saved to {path}" + (" (lineage of the selected dataset)" if ids else ""), "ok")
            self.toast.show_message("Recipe saved" + (" (lineage of the selected dataset)" if ids else ""), "ok")

    def replay_recipe(self):
        path, _ = QFileDialog.getOpenFileName(self, "Recipe", "", "JSON (*.json)")
        if not path:
            return
        recipe = json.loads(Path(path).read_text())
        mapping = {}
        for rel in recipe.get("raw_files", {}):
            if not (self.project.root / rel).is_file():
                src, _ = QFileDialog.getOpenFileName(self, f"File to use for {rel}")
                if not src:
                    return
                mapping[rel] = src
        try:
            out = self.project.replay(recipe, raw_file_map=mapping)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "Replay failed", str(exc))
            return
        self.refresh()
        self.message("Replay finished: " + ("all outputs bit-identical to the recipe." if out["all_identical"]
                                            else "some outputs differ from the original run."),
                     "ok" if out["all_identical"] else "warn")
        for n in out["notes"]:
            self.message(n, "warn")

    def report(self, pdf: bool):
        from magsurvey.reporting import write_html_report, write_pdf_report

        self.setCursor(Qt.WaitCursor)
        try:
            p = write_pdf_report(self.project) if pdf else write_html_report(self.project)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "Report failed", str(exc))
            return
        finally:
            self.unsetCursor()
        self.message(f"Report written: {p}", "ok")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    # ================================================================== misc
    def remove_dataset(self):
        if self.current_id is None:
            return
        e = self.project.dataset_entries()[self.current_id]
        if QMessageBox.question(self, "Remove dataset", f"Remove derived dataset '{e['name']}'? Its history "
                                "record is kept; raw imports cannot be removed.") != QMessageBox.Yes:
            return
        try:
            self.project.remove_dataset(self.current_id)
        except ProjectError as exc:
            show_error(self, "Not removed", str(exc))
            return
        self.current_id = None
        self.refresh()

    def edit_survey_metadata(self):
        from magsurvey.gui.dialogs.survey_details import SurveyDetailsDialog

        dlg = SurveyDetailsDialog(self, self.project.survey)
        if dlg.exec() == QDialog.Accepted:
            self.project.update_metadata(survey=dlg.values())

    def edit_notes(self):
        new, ok = QInputDialog.getMultiLineText(
            self, "Interpretation notes",
            "Your own interpretation (reported separately from processing, as interpretation/hypotheses):",
            self.project.notes)
        if ok:
            self.project.notes = new

    def verify_raw(self):
        res = self.project.verify_raw_files()
        bad = [k for k, v in res.items() if not v]
        QMessageBox.information(self, "Raw files", "All raw files match their recorded SHA-256 hashes." if not bad
                                else f"Changed or missing: {bad}")

    def about(self):
        QMessageBox.about(self, "About", f"<h3>Magnetic Survey Toolkit {__version__}</h3>"
                          "<p>Open-source magnetic data processing with full provenance. BSD-3-Clause.</p>"
                          "<p>Results are mathematical processing; geological interpretation remains the "
                          "user's responsibility.</p>")
