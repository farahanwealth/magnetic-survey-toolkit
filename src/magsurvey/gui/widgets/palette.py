"""Command palette (Ctrl+K): type a few letters — 'rtp', 'igrf', 'grid',
'report' — and press Enter. Every operation and interface action is reachable
from the keyboard, and abbreviations geophysicists use are understood."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import (
    QDialog, QFrame, QLineEdit, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QVBoxLayout,
)

from magsurvey.gui import theme as th
from magsurvey.gui.icons import themed
from magsurvey.gui.widgets.common import label, paint_chip
from magsurvey.workflow import PaletteEntry, search_score

ENTRY = Qt.UserRole + 2


class _Delegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(option.rect.width(), 46)

    def paint(self, p: QPainter, option, index) -> None:
        t = th.current()
        e: PaletteEntry = index.data(ENTRY)
        r = QRectF(option.rect).adjusted(4, 2, -4, -2)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if option.state & QStyle.State_Selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t.accent_soft))
            p.drawRoundedRect(r, 6, 6)
        f1 = th.font("ui", th.BASE_PT + 0.5, QFont.DemiBold)
        p.setFont(f1)
        p.setPen(QColor(t.text))
        tag = e.tag or ("ACTION" if e.key.startswith("action:") else "OPERATION")
        chip_font = th.font("display", 7.5, QFont.DemiBold)
        cw = paint_chip(p, r.right() - 8, r.center().y(), tag.upper(), t.text_muted, t.surface_alt, chip_font,
                        align_right=True)
        w = r.width() - cw - 30
        p.drawText(QRectF(r.left() + 12, r.top() + 4, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetricsF(f1).elidedText(e.title, Qt.ElideRight, w))
        f2 = th.font("ui", th.BASE_PT - 1)
        p.setFont(f2)
        p.setPen(QColor(t.text_muted))
        p.drawText(QRectF(r.left() + 12, r.top() + 23, w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetricsF(f2).elidedText(e.subtitle, Qt.ElideRight, w))
        p.restore()


class CommandPalette(QDialog):
    chosen = Signal(str)

    def __init__(self, entries: list[PaletteEntry], parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.entries = entries
        frame = QFrame(self)
        frame.setObjectName("Panel")
        self.input = QLineEdit(placeholderText="Type an operation or action — e.g. rtp, igrf, grid, report")
        self.input.setProperty("variant", "search")
        self.input.addAction(themed("search", 16, "faint"), QLineEdit.LeadingPosition)
        self.input.textChanged.connect(self._filter)
        self.input.installEventFilter(self)
        self.list = QListWidget()
        self.list.setItemDelegate(_Delegate(self.list))
        self.list.itemActivated.connect(self._activate)
        self.list.itemClicked.connect(self._activate)
        self.hint = label("↑ ↓ to move · Enter to open · Esc to close", "faint")
        v = QVBoxLayout(frame)
        v.setContentsMargins(10, 10, 10, 8)
        v.setSpacing(6)
        v.addWidget(self.input)
        v.addWidget(self.list, 1)
        v.addWidget(self.hint)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        self._filter("")

    def popup(self, anchor) -> None:
        w = min(640, max(420, anchor.width() - 120))
        h = min(460, max(300, anchor.height() - 160))
        g = anchor.geometry()
        top_left = anchor.mapToGlobal(g.topLeft() - g.topLeft())
        self.setGeometry(top_left.x() + (anchor.width() - w) // 2, top_left.y() + 56, w, h)
        self.input.clear()
        self._filter("")
        self.show()
        self.input.setFocus()

    def _filter(self, text: str) -> None:
        self.list.clear()
        scored = []
        for e in self.entries:
            sc = search_score(text, e.title, e.words)
            if sc > 0:
                scored.append((sc, e))
        if text.strip():
            scored.sort(key=lambda s: -s[0])
        for _, e in scored[:60]:
            it = QListWidgetItem(e.title)
            it.setData(ENTRY, e)
            it.setToolTip(e.subtitle)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)

    def eventFilter(self, obj, ev):  # noqa: N802
        if obj is self.input and ev.type() == ev.Type.KeyPress:
            k = ev.key()
            if k in (Qt.Key_Down, Qt.Key_Up):
                row = self.list.currentRow() + (1 if k == Qt.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, row)))
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                it = self.list.currentItem()
                if it is not None:
                    self._activate(it)
                return True
            if k == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, ev)

    def _activate(self, item: QListWidgetItem) -> None:
        e: PaletteEntry = item.data(ENTRY)
        self.close()
        self.chosen.emit(e.key)
