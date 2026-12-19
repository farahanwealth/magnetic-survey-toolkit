"""Dataset list: the lineage tree, one two-line item per dataset with a field-kind
chip, so what each dataset *is* can be read without opening it."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLineEdit, QMenu, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from magsurvey.core.operations import REGISTRY
from magsurvey.gui import theme as th
from magsurvey.gui.icons import icon as make_icon
from magsurvey.gui.widgets.common import label, paint_chip, section

INFO = Qt.UserRole + 1


class DatasetDelegate(QStyledItemDelegate):
    ROW_H = 46

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(option.rect.width(), self.ROW_H)

    def paint(self, p: QPainter, option, index) -> None:
        t = th.current()
        info = index.data(INFO) or {}
        r = QRectF(option.rect).adjusted(2, 2, -4, -2)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if selected or hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t.accent_soft if selected else t.surface_alt))
            p.drawRoundedRect(r, 6, 6)
            if selected:
                p.setBrush(QColor(t.accent))
                p.drawRoundedRect(QRectF(r.left(), r.top() + 7, 3, r.height() - 14), 1.5, 1.5)
        kind = info.get("field_kind", "unknown")
        fg, bg = t.kind_colors(kind)
        # icon: survey points or grid, in the field-kind colour
        ic = make_icon({"grid": "grid", "volume": "model"}.get(info.get("kind"), "points"), fg, 16)
        ic.paint(p, QRectF(r.left() + 9, r.center().y() - 8, 16, 16).toRect())
        chip_font = th.font("display", 7.5, QFont.DemiBold)
        chip_txt = th.KIND_LABELS.get(kind, kind).upper()
        # the chip only when the name keeps enough room; the icon is drawn in the field-kind colour anyway
        cw = (paint_chip(p, r.right() - 6, r.top() + 14, chip_txt, fg, bg, chip_font, align_right=True)
              if r.width() > 250 else 0)
        x0 = r.left() + 33
        tw = r.right() - 12 - cw - x0
        title_font = th.font("ui", th.BASE_PT, QFont.DemiBold if selected else QFont.Medium)
        p.setFont(title_font)
        p.setPen(QColor(t.selection_text if selected else t.text))
        fm = QFontMetricsF(title_font)
        title = fm.elidedText(index.data(Qt.DisplayRole) or "", Qt.ElideRight, tw)
        p.drawText(QRectF(x0, r.top() + 4, tw, 20), Qt.AlignLeft | Qt.AlignVCenter, title)
        sub_font = th.font("ui", th.BASE_PT - 1)
        p.setFont(sub_font)
        p.setPen(QColor(t.text_muted))
        room = r.right() - 8 - x0
        if info.get("synthetic"):
            room -= 4 + paint_chip(p, r.right() - 6, r.top() + 31, "SYNTHETIC", t.danger, t.danger_soft,
                                   th.font("display", 7), align_right=True)
            p.setFont(sub_font)
            p.setPen(QColor(t.text_muted))
        sub = QFontMetricsF(sub_font).elidedText(info.get("subtitle", ""), Qt.ElideRight, room)
        p.drawText(QRectF(x0, r.top() + 22, room, 18), Qt.AlignLeft | Qt.AlignVCenter, sub)
        p.restore()


class DatasetPanel(QFrame):
    selected = Signal(str)
    #: (action, dataset id): "export", "declare", "remove", "operations"
    context_action = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        head = QHBoxLayout()
        head.setContentsMargins(12, 10, 10, 2)
        head.addWidget(section("Datasets"))
        head.addStretch(1)
        self.count = label("", "faint")
        head.addWidget(self.count)
        self.filter = QLineEdit(placeholderText="Filter datasets…")
        self.filter.setProperty("variant", "search")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setIndentation(11)
        self.tree.setRootIsDecorated(True)
        self.tree.setMouseTracking(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setItemDelegate(DatasetDelegate(self.tree))
        # the delegate draws selection and hover; keep the style from painting them too
        self.tree.setStyleSheet("QTreeView { selection-background-color: transparent; }"
                                "QTreeView::item:selected, QTreeView::item:hover { background: transparent; }")
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.currentItemChanged.connect(self._changed)
        self.empty = label("No datasets yet. Import a survey table or a grid to begin.", "muted", wrap=True)
        self.empty.setContentsMargins(14, 8, 14, 8)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 6)
        lay.setSpacing(6)
        lay.addLayout(head)
        fl = QHBoxLayout()
        fl.setContentsMargins(8, 0, 8, 0)
        fl.addWidget(self.filter)
        lay.addLayout(fl)
        lay.addWidget(self.empty)
        lay.addWidget(self.tree, 1)
        self.items: dict[str, QTreeWidgetItem] = {}

    # ------------------------------------------------------------------ population
    def populate(self, project, select: str | None = None) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        self.items = {}
        entries = project.dataset_entries() if project else {}
        steps = {s.step_id: s.operation for s in project.history} if project else {}
        for did, e in entries.items():  # insertion order: parents before children
            parent_id = next((p for p in e.get("parents", []) if p in self.items), None)
            label_txt = e["name"].split(" | ")[-1] if parent_id else e["name"]
            op = steps.get(e.get("step_id"))
            if e.get("role") == "import":
                origin = "imported"
            elif op in REGISTRY:
                origin = REGISTRY[op].title
            else:
                origin = "derived"
            noun = {"grid": "grid", "volume": "3-D model"}.get(e["kind"], "points")
            it = QTreeWidgetItem([label_txt])
            it.setData(0, Qt.UserRole, did)
            it.setData(0, INFO, {"kind": e["kind"], "field_kind": e["field_kind"], "synthetic": e.get("synthetic"),
                                 "subtitle": f"{noun} · {origin}"})
            it.setToolTip(0, f"{e['name']}\n{th.KIND_LABELS.get(e['field_kind'], e['field_kind'])} {noun}, {origin}")
            (self.items[parent_id].addChild(it) if parent_id else self.tree.addTopLevelItem(it))
            self.items[did] = it
        self.tree.expandAll()
        n = len(entries)
        self.count.setText(f"{n}" if n else "")
        self.empty.setVisible(project is not None and n == 0)
        self.tree.setVisible(n > 0)
        self.tree.blockSignals(False)
        if select and select in self.items:
            self.tree.setCurrentItem(self.items[select])
        self._apply_filter(self.filter.text())

    def current_id(self) -> str | None:
        it = self.tree.currentItem()
        return it.data(0, Qt.UserRole) if it else None

    def _changed(self, item, _prev=None) -> None:
        if item is not None:
            self.selected.emit(item.data(0, Qt.UserRole))

    def _apply_filter(self, text: str) -> None:
        t = text.strip().lower()
        for did, it in self.items.items():
            it.setHidden(False)
        if not t:
            return

        def visit(it: QTreeWidgetItem) -> bool:
            child_vis = False
            for k in range(it.childCount()):
                child_vis |= visit(it.child(k))
            vis = t in (it.toolTip(0) or "").lower() or child_vis
            it.setHidden(not vis)
            return vis

        for k in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(k))

    def _menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if it is None:
            return
        did = it.data(0, Qt.UserRole)
        m = QMenu(self)
        for key, text in (("operations", "Suggested next steps"), ("declare", "Declare / correct metadata…"),
                          ("export", "Export…"), (None, None), ("remove", "Remove derived dataset…")):
            if key is None:
                m.addSeparator()
                continue
            a = QAction(text, m)
            a.triggered.connect(lambda _=False, k=key: self.context_action.emit(k, did))
            m.addAction(a)
        m.exec(self.tree.viewport().mapToGlobal(pos))
