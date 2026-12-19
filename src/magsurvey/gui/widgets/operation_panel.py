"""Operation panel: browse the operations of a workflow stage, see what is
suggested next for the selected dataset, and run an operation from a form that
explains itself (purpose, when to use it, pitfalls, how to check the result).
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QSizePolicy, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from magsurvey.core.errors import ParameterError
from magsurvey.core.operations import REGISTRY, get_operation
from magsurvey.gui import theme as th
from magsurvey.gui.icons import dot_icon, themed
from magsurvey.gui.widgets.common import ElidingButton, Note, button, clear_layout, label, section, status_chip
from magsurvey.gui.widgets.param_form import ParamForm
from magsurvey.references import cite
from magsurvey.workflow import (
    ACTIONS, DIALOG_OPERATIONS, EDITOR_OPERATIONS, KEYWORDS, LEARN, STAGE_BY_KEY, STAGES, search_score, stage_of,
)

DOCS = Path(__file__).resolve().parents[4] / "docs"

#: Operations reached through dialogs (not shown as cards).
HIDDEN = set(DIALOG_OPERATIONS)

PRIORITY_LABELS = {"first": ("Do first", "danger"), "recommended": ("Recommended", "info"),
                   "optional": ("Optional", "plain")}


_SENTENCE_END = re.compile(r"(?<!\be\.g)(?<!\bi\.e)(?<!\betc)(?<!\bapprox)\.\s")


def summary(spec, limit: int = 170) -> str:
    """First sentence of an operation description (abbreviations such as 'e.g.' do not end it)."""
    d = " ".join(spec.description.split())
    m = _SENTENCE_END.search(d)
    if m and 0 < m.start() < limit:
        return d[: m.start() + 1]
    return d[:limit].rsplit(" ", 1)[0] + "…" if len(d) > limit else d


def input_tag(spec) -> str:
    kinds = [s.kind for s in spec.inputs]
    if not kinds:
        return "creates data"
    names = {"grid": "grid", "survey": "points", "any": "any data", "volume": "3-D model"}
    if len(kinds) == 2 and kinds == ["survey", "survey"]:
        return "points + base"
    return " + ".join(names.get(k, k) for k in kinds)


class Card(QFrame):
    """A clickable card (keyboard: Enter / Space)."""

    clicked = Signal()

    def __init__(self, title: str, text: str = "", tag: str = "", badge: tuple[str, str] | None = None,
                 icon: str | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 10)
        lay.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(6)
        if icon:
            ic = QLabel()
            ic.setPixmap(themed(icon, 16, "accent").pixmap(16, 16))
            top.addWidget(ic)
        t = label(title, "cardtitle", wrap=True)
        top.addWidget(t, 1)
        if badge:
            top.addWidget(status_chip(*badge), 0, Qt.AlignTop)
        elif tag:
            top.addWidget(label(tag, "faint"), 0, Qt.AlignTop)
        lay.addLayout(top)
        if text:
            lay.addWidget(label(text, "muted", wrap=True))
        lay.addStretch(1)
        self.setAccessibleName(title)

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(e)


class OperationPanel(QFrame):
    run_requested = Signal(str, dict, dict)
    action_requested = Signal(str)
    stage_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.project = None
        self.current_id: str | None = None
        self.stage_key = "import"
        self.spec = None
        self.form: ParamForm | None = None
        self.suggestions: list = []
        self._input_combos: dict[str, QComboBox] = {}
        self._last_params: dict[str, dict] = {}
        self._busy = False
        self._learn_open = str(th.settings().value("learn_open", "false")) == "true"

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_browse())
        self.stack.addWidget(self._build_op_page())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)
        self.set_stage("import")

    # ================================================================== browse page
    def _build_browse(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(14, 12, 10, 8)
        v.setSpacing(6)
        self.stage_label = section("")
        self.stage_title = label("", "title", wrap=True)
        self.stage_purpose = label("", "muted", wrap=True)
        self.search = QLineEdit(placeholderText="Search all operations — e.g. rtp, tilt, euler…")
        self.search.setProperty("variant", "search")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(themed("search", 16, "faint"), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(lambda _t: self._rebuild_browse())
        v.addWidget(self.stage_label)
        v.addWidget(self.stage_title)
        v.addWidget(self.stage_purpose)
        v.addSpacing(4)
        v.addWidget(self.search)
        self.browse_body = QWidget()
        self.browse_layout = QVBoxLayout(self.browse_body)
        self.browse_layout.setContentsMargins(0, 4, 6, 8)
        self.browse_layout.setSpacing(7)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setWidget(self.browse_body)
        v.addWidget(sc, 1)
        return page

    def set_stage(self, key: str) -> None:
        self.stage_key = key if key in STAGE_BY_KEY else "import"
        st = STAGE_BY_KEY[self.stage_key]
        self.stage_label.setText(f"STAGE {st.number} OF {len(STAGES)}")
        self.stage_title.setText(st.title)
        self.stage_purpose.setText(st.purpose)
        self.show_browse()
        self.stage_changed.emit(self.stage_key)

    def show_browse(self) -> None:
        self._rebuild_browse()
        self.stack.setCurrentIndex(0)

    def set_suggestions(self, suggestions: list) -> None:
        self.suggestions = list(suggestions)
        if self.stack.currentIndex() == 0:
            self._rebuild_browse()

    def _rebuild_browse(self) -> None:
        lay = self.browse_layout
        clear_layout(lay)
        q = self.search.text().strip()
        if q:
            hits = []
            for name, spec in REGISTRY.items():
                if name in HIDDEN:
                    continue
                st = stage_of(name)
                sc = search_score(q, spec.title, f"{KEYWORDS.get(name, '')} {name} {st.title if st else ''}")
                if sc > 0:
                    hits.append((sc, "op", name))
            for key, (title, text) in ACTIONS.items():
                sc = search_score(q, title, text)
                if sc > 0:
                    hits.append((sc, "action", key))
            hits.sort(key=lambda h: -h[0])
            lay.addWidget(section(f"{len(hits)} result{'s' if len(hits) != 1 else ''}"))
            for _, kind, key in hits[:40]:
                lay.addWidget(self._op_card(key) if kind == "op" else self._action_card(key))
            if not hits:
                lay.addWidget(label("Nothing matches. Try another word, e.g. 'derivative', 'igrf' or 'grid'.",
                                    "muted", wrap=True))
            lay.addStretch(1)
            return
        st = STAGE_BY_KEY[self.stage_key]
        if self.suggestions:
            name = ""
            if self.project is not None and self.current_id in self.project.dataset_entries():
                name = self.project.dataset_entries()[self.current_id]["name"].split(" | ")[-1]
            lay.addWidget(section("Suggested next" + (f" · {name}" if name else "")))
            for s in self.suggestions[:5]:
                lay.addWidget(self._suggestion_card(s))
            lay.addSpacing(6)
        if st.actions and st.key == "import":
            lay.addWidget(section("Bring data in"))
            for a in st.actions:
                lay.addWidget(self._action_card(a))
        for gtitle, ops in st.groups:
            lay.addWidget(section(gtitle))
            for op in ops:
                if op in REGISTRY and op not in HIDDEN:
                    lay.addWidget(self._op_card(op))
        if st.actions and st.key != "import":
            lay.addWidget(section("Outputs"))
            for a in st.actions:
                lay.addWidget(self._action_card(a))
        lay.addStretch(1)

    def _op_card(self, name: str) -> Card:
        spec = REGISTRY[name]
        c = Card(spec.title, summary(spec), tag=input_tag(spec))
        c.setToolTip(f"{spec.name} — {' '.join(spec.description.split())}")
        c.clicked.connect(lambda n=name: self.select_operation(n))
        return c

    def _action_card(self, key: str) -> Card:
        title, text = ACTIONS[key]
        icon = {"import_table": "import", "import_grid": "grid", "export_dataset": "save", "report_html": "report",
                "report_pdf": "report", "export_recipe": "history"}.get(key)
        c = Card(title, text, icon=icon)
        c.clicked.connect(lambda k=key: self.action_requested.emit(k))
        return c

    def _suggestion_card(self, s) -> Card:
        badge = PRIORITY_LABELS.get(s.priority, ("Optional", "plain"))
        c = Card(s.title, s.reason, badge=badge)
        if s.op and s.op in REGISTRY:
            c.setToolTip(f"Opens: {REGISTRY[s.op].title}")
            c.clicked.connect(lambda s=s: self.select_operation(s.op, inputs=s.inputs, params=s.params, note=s.note))
        elif s.action:
            c.clicked.connect(lambda a=s.action: self.action_requested.emit(a))
        else:
            c.setCursor(Qt.ArrowCursor)
        return c

    # ================================================================== operation page
    def _build_op_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        nav = QHBoxLayout()
        nav.setContentsMargins(8, 8, 10, 0)
        self.back_btn = QToolButton()
        self.back_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.back_btn.setIcon(themed("back", 14))
        self.back_btn.setProperty("icon_name", "back")
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.clicked.connect(self.show_browse)
        nav.addWidget(self.back_btn)
        nav.addStretch(1)
        outer.addLayout(nav)

        body = QWidget()
        b = QVBoxLayout(body)
        b.setContentsMargins(14, 4, 12, 12)
        b.setSpacing(8)
        self.op_title = label("", "title", wrap=True)
        self.op_id = label("", "mono", selectable=True)
        self.op_desc = label("", "muted", wrap=True, selectable=True)
        b.addWidget(self.op_title)
        b.addWidget(self.op_id)
        b.addWidget(self.op_desc)
        # teaching section
        self.learn_btn = QToolButton()
        self.learn_btn.setCheckable(True)
        self.learn_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.learn_btn.setText("Learn: when to use · pitfalls · checks")
        self.learn_btn.setIcon(themed("book", 16, "accent"))
        self.learn_btn.setProperty("icon_name", "book")
        self.learn_btn.setProperty("icon_role", "accent")
        self.learn_btn.setCursor(Qt.PointingHandCursor)
        self.learn_btn.setChecked(self._learn_open)
        self.learn_btn.toggled.connect(self._toggle_learn)
        self.learn = QFrame()
        self.learn.setObjectName("Sunken")
        ll = QVBoxLayout(self.learn)
        ll.setContentsMargins(12, 10, 12, 10)
        self.learn_text = label("", None, wrap=True, selectable=True, rich=True)
        self.learn_text.linkActivated.connect(self._open_link)
        self.learn_text.setOpenExternalLinks(False)
        ll.addWidget(self.learn_text)
        self.learn.setVisible(self._learn_open)
        self.notes = QVBoxLayout()
        self.notes.setSpacing(6)
        b.addLayout(self.notes)
        b.addWidget(self.learn_btn, 0, Qt.AlignLeft)
        b.addWidget(self.learn)
        b.addSpacing(2)
        b.addWidget(section("Inputs"))
        self.inputs_box = QWidget()
        self.inputs_layout = QVBoxLayout(self.inputs_box)
        self.inputs_layout.setContentsMargins(0, 0, 0, 0)
        self.inputs_layout.setSpacing(4)
        b.addWidget(self.inputs_box)
        b.addSpacing(4)
        b.addWidget(section("Parameters"))
        self.form_holder = QVBoxLayout()
        b.addLayout(self.form_holder)
        b.addStretch(1)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setWidget(body)
        self.op_scroll = sc
        outer.addWidget(sc, 1)

        foot = QFrame()
        foot.setObjectName("Header")
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(12, 9, 12, 10)
        fl.setSpacing(5)
        self.form_error = label("", "error", wrap=True)
        self.form_error.hide()
        row = QHBoxLayout()
        self.reset_btn = button("Reset", "ghost", icon="reset", tooltip="Restore the default parameter values")
        self.reset_btn.clicked.connect(lambda: self.form and self.form.reset())
        self.run_btn = ElidingButton("Run")
        self.run_btn.setProperty("variant", "primary")
        self.run_btn.setIcon(themed("play", 16, "on_accent"))
        self.run_btn.setProperty("icon_name", "play")
        self.run_btn.setProperty("icon_role", "on_accent")
        self.run_btn.setCursor(Qt.PointingHandCursor)
        self.run_btn.setMinimumHeight(34)
        self.run_btn.clicked.connect(self._run)
        self.run_btn.setEnabled(False)
        row.addWidget(self.reset_btn)
        row.addWidget(self.run_btn, 1)
        fl.addWidget(self.form_error)
        fl.addLayout(row)
        outer.addWidget(foot)
        sc_run = QShortcut(QKeySequence("Ctrl+Return"), page)
        sc_run.activated.connect(lambda: self.run_btn.isEnabled() and self._run())
        return page

    def _toggle_learn(self, on: bool) -> None:
        self._learn_open = on
        self.learn.setVisible(on)
        th.settings().setValue("learn_open", "true" if on else "false")

    def _open_link(self, href: str) -> None:
        if href.startswith("op:"):
            self.select_operation(href[3:])
        else:
            QDesktopServices.openUrl(QUrl(href))

    def _learn_html(self, spec) -> str:
        t = th.current()
        e = html.escape
        L = LEARN.get(spec.name)
        parts = []

        def block(title, items, color):
            if items:
                parts.append(f"<p style='margin:0 0 2px 0'><b style='color:{color}'>{e(title)}</b></p>"
                             + "".join(f"<p style='margin:0 0 4px 10px'>• {e(i)}</p>" for i in items))

        if L:
            block("Use it when", L.use_when, t.accent)
            block("Watch out", L.watch_out, t.warn)
            block("Check the result", L.check, t.ok)
        refs = [cite(r) for r in spec.references]
        if refs:
            parts.append(f"<p style='margin:6px 0 2px 0'><b style='color:{t.text_muted}'>References</b></p>"
                         + "".join(f"<p style='margin:0 0 3px 10px; color:{t.text_muted}'>{e(r)}</p>" for r in refs))
        if L and L.theory and (DOCS / "theory" / L.theory).is_file():
            url = QUrl.fromLocalFile(str(DOCS / "theory" / L.theory)).toString()
            parts.append(f"<p style='margin:6px 0 0 0'><a href='{url}' style='color:{t.accent}'>Open the theory "
                         f"note ({e(L.theory)})</a></p>")
        return "".join(parts) or f"<p style='color:{t.text_muted}'>No teaching notes for this operation.</p>"

    # ------------------------------------------------------------------ public API
    def set_project(self, project) -> None:
        self.project = project
        self.spec = None
        self.current_id = None
        self.suggestions = []
        self.stack.setCurrentIndex(0)
        self._rebuild_browse()

    def set_current_dataset(self, dataset_id: str | None) -> None:
        self.current_id = dataset_id
        if self.spec is not None:
            self.refresh_inputs(prefer=dataset_id)

    def select_operation(self, name: str, inputs: dict | None = None, params: dict | None = None,
                         note: str = "") -> None:
        if name in DIALOG_OPERATIONS:
            self.action_requested.emit(DIALOG_OPERATIONS[name])
            return
        if name in EDITOR_OPERATIONS:  # drawn in its own view instead of typed into a form
            self.action_requested.emit(EDITOR_OPERATIONS[name])
            return
        spec = get_operation(name)
        same = self.spec is not None and self.spec.name == spec.name
        self.spec = spec
        st = stage_of(name)
        if st is not None and st.key != self.stage_key:
            self.stage_key = st.key
            self.stage_label.setText(f"STAGE {st.number} OF {len(STAGES)}")
            self.stage_title.setText(st.title)
            self.stage_purpose.setText(st.purpose)
            self.stage_changed.emit(st.key)
        self.back_btn.setText(f"{st.title if st else 'Operations'}")
        self.op_title.setText(spec.title)
        self.op_id.setText(f"{spec.name} · version {spec.version}")
        self.op_desc.setText(" ".join(spec.description.split()))
        self.learn_text.setText(self._learn_html(spec))
        self._pending_note = note
        if not same:
            self.form = None
        self.refresh_inputs(prefer=self.current_id, inputs=inputs or {})
        if params:
            self.form.set_values(params)
        self.stack.setCurrentIndex(1)
        self.op_scroll.verticalScrollBar().setValue(0)

    def refresh_inputs(self, prefer: str | None = None, inputs: dict | None = None) -> None:
        """Rebuild the input selectors (keeping choices) and the parameter form
        (keeping typed values)."""
        spec = self.spec
        if spec is None:
            return
        previous = {k: cb.currentData() for k, cb in self._input_combos.items()}
        clear_layout(self.inputs_layout)
        self._input_combos = {}
        entries = self.project.dataset_entries() if self.project else {}
        t = th.current()
        columns: list[str] = []
        for slot in spec.inputs:
            cb = QComboBox()
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(16)
            for did, e in entries.items():
                if slot.kind == e["kind"] or (slot.kind == "any" and e["kind"] in ("survey", "grid")):
                    cb.addItem(dot_icon(t.kind_colors(e["field_kind"])[0]), e["name"], did)
                    cb.setItemData(cb.count() - 1, f"{e['name']}\n{th.KIND_LABELS.get(e['field_kind'])} "
                                   f"{ {'grid': 'grid', 'volume': '3-D model'}.get(e['kind'], 'points') }", Qt.ToolTipRole)
            primary = slot is spec.inputs[0]
            want = (inputs or {}).get(slot.name)
            if not want:
                # the selected dataset goes into the first input; the others keep their choice
                want = prefer if (primary and prefer and cb.findData(prefer) >= 0) else previous.get(slot.name)
            k = cb.findData(want) if want else -1
            if k >= 0:
                cb.setCurrentIndex(k)
            elif not primary and cb.count() > 1:
                # never silently use the first input again (e.g. a survey as its own base station)
                first = next(iter(self._input_combos.values())).currentData() if self._input_combos else None
                cb.setCurrentIndex(next((i for i in range(cb.count()) if cb.itemData(i) != first), 0))
            cb.currentIndexChanged.connect(self._inputs_changed)
            self._input_combos[slot.name] = cb
            self.inputs_layout.addWidget(label(slot.label or slot.name.capitalize(), "cardtitle"))
            self.inputs_layout.addWidget(cb)
            if cb.count() == 0:
                need = {"grid": "a grid", "survey": "a point (survey) dataset",
                        "volume": "a 3-D model (run the 3-D susceptibility inversion first)"}.get(slot.kind, "a dataset")
                self.inputs_layout.addWidget(label(f"No suitable dataset: this needs {need}.", "error", wrap=True))
            if cb.currentData() and not columns:
                try:
                    ds = self.project.get(cb.currentData())
                    columns = list(ds.data.columns) if hasattr(ds, "data") else []
                except Exception:  # noqa: BLE001
                    columns = []
        if not spec.inputs:
            self.inputs_layout.addWidget(label("None — this operation creates a new dataset.", "muted"))
        # parameter form, keeping what the user typed
        kept = None
        if self.form is not None and self.form.spec is spec:
            kept = {p.name: self.form._raw(p) for p in spec.params}
        clear_layout(self.form_holder)
        self.form = ParamForm(spec, columns)
        if kept is not None:
            self.form.set_values(kept)
        elif spec.name in self._last_params:  # remember what the user entered last time
            self.form.set_values(self._last_params[spec.name])
        self.form.validity_changed.connect(lambda _ok: self._update_run_state())
        self.form_holder.addWidget(self.form)
        self._refresh_notes()
        self._update_run_state()

    def _inputs_changed(self, *_):
        self._refresh_notes()
        self._update_run_state()

    def _refresh_notes(self) -> None:
        from magsurvey.guidance import LOW_LATITUDE_DEG, field_direction, input_notes

        clear_layout(self.notes)
        spec = self.spec
        if spec is None:
            return
        if getattr(self, "_pending_note", ""):
            self.notes.addWidget(Note(self._pending_note + " Check the pre-filled values before running.", "info"))
        main = next(iter(self._input_combos.values()), None)
        ds = None
        if main is not None and main.currentData() and self.project is not None:
            try:
                ds = self.project.get(main.currentData())
            except Exception:  # noqa: BLE001
                ds = None
        if ds is not None:
            for n in input_notes(spec.name, ds):
                self.notes.addWidget(Note(n, "warn"))
        if spec.name in ("transforms.reduce_to_pole", "transforms.reduce_to_equator") and ds is not None:
            fd = field_direction(self.project, ds.id)
            if fd is None:
                n = Note("I and D: run <a href='op:corrections.igrf_parameters'>IGRF field parameters</a> on the "
                         "survey to obtain them, then enter them here.", "info", rich=True)
                n.text.setOpenExternalLinks(False)
                n.text.linkActivated.connect(self._open_link)
                self.notes.addWidget(n)
            else:
                low = abs(fd["inclination"]) < LOW_LATITUDE_DEG
                txt = (f"Main field from {fd['source']}: I = {fd['inclination']:.2f}°, D = {fd['declination']:.2f}°."
                       + (" Low inclination: RTP is unstable here — reduction to the equator or the analytic signal "
                          "is safer." if low and spec.name.endswith("pole") else ""))
                n = Note(txt + " <a href='fill'>Use these values</a>", "warn" if low and spec.name.endswith("pole")
                         else "info", rich=True)
                n.text.setOpenExternalLinks(False)
                n.text.linkActivated.connect(lambda _h, fd=fd: self.form.set_values(
                    {"inclination": round(fd["inclination"], 2), "declination": round(fd["declination"], 2)}))
                self.notes.addWidget(n)

    def _update_run_state(self) -> None:
        ok = (self.project is not None and self.spec is not None and not self._busy
              and all(c.count() for c in self._input_combos.values()))
        err = self.form.validate() if self.form is not None else None
        missing = err is not None and err.endswith("is required")
        self.run_btn.setEnabled(ok and err is None)
        self.run_btn.set_full_text("Running…" if self._busy else f"Run  {self.spec.title}" if self.spec else "Run")
        self.run_btn.setToolTip("Run the operation (Ctrl+Enter)")
        if err and not missing:
            self.form_error.setText(err)
        elif missing:
            self.form_error.setText("Fill in the required parameters: " + err.split("'")[1].replace("_", " ")
                                    if "'" in err else err)
        self.form_error.setVisible(bool(err))

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._update_run_state()

    def _run(self) -> None:
        if self.spec is None or self.form is None:
            return
        try:
            params = self.form.values()
        except ParameterError as exc:
            self.form_error.setText(str(exc))
            self.form_error.show()
            return
        inputs = {k: cb.currentData() for k, cb in self._input_combos.items() if cb.currentData()}
        self._last_params[self.spec.name] = dict(params)
        self._pending_note = ""
        self.run_requested.emit(self.spec.name, inputs, params)
