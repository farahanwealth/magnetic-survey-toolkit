"""Activity log (what ran, warnings, errors) and transient toast notifications."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPlainTextEdit, QVBoxLayout, QWidget,
)

from magsurvey.gui import theme as th
from magsurvey.gui.icons import themed
from magsurvey.gui.widgets.common import button, label, section

LEVEL_ICON = {"info": ("info", "muted"), "ok": ("ok", "ok"), "warn": ("warn", "warn"), "error": ("error", "danger")}
LEVEL_PREFIX = {"info": "", "ok": "", "warn": "WARNING: ", "error": "ERROR: "}


class ActivityPanel(QFrame):
    """Chronological log. ``toPlainText()`` returns the log as text."""

    counts_changed = Signal(int, int)  # warnings, errors since last cleared view

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setAlternatingRowColors(False)
        self.list.itemDoubleClicked.connect(self._details)
        self._lines: list[str] = []
        self.unseen_warn = 0
        self.unseen_err = 0
        head = QHBoxLayout()
        head.setContentsMargins(12, 8, 8, 0)
        head.addWidget(section("Activity"))
        head.addWidget(label("double-click an entry for details", "faint"))
        head.addStretch(1)
        copy = button("Copy all", "ghost")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.toPlainText()))
        clear = button("Clear", "ghost")
        clear.clicked.connect(self.clear)
        head.addWidget(copy)
        head.addWidget(clear)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        lay.addLayout(head)
        lay.addWidget(self.list, 1)

    def add(self, text: str, level: str = "info", details: str = "") -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self._lines.append(f"[{ts}] {LEVEL_PREFIX.get(level, '')}{text}" + (f"\n{details}" if details else ""))
        name, role = LEVEL_ICON.get(level, LEVEL_ICON["info"])
        it = QListWidgetItem(themed(name, 16, role), f"{ts}   {text}")
        it.setData(Qt.UserRole, details)
        it.setData(Qt.UserRole + 1, level)
        if details:
            it.setToolTip("Double-click for technical details")
        self.list.addItem(it)
        self.list.scrollToBottom()
        if level == "warn":
            self.unseen_warn += 1
        elif level == "error":
            self.unseen_err += 1
        self.counts_changed.emit(self.unseen_warn, self.unseen_err)

    def mark_seen(self) -> None:
        self.unseen_warn = self.unseen_err = 0
        self.counts_changed.emit(0, 0)

    def clear(self) -> None:
        self.list.clear()
        self.mark_seen()

    def toPlainText(self) -> str:  # noqa: N802 - mirrors QPlainTextEdit
        return "\n".join(self._lines)

    def appendPlainText(self, text: str) -> None:  # noqa: N802 - compatibility
        self.add(text)

    def _details(self, item: QListWidgetItem) -> None:
        details = item.data(Qt.UserRole)
        show_text(self, "Details", item.text(), details or item.text())


def show_text(parent, title: str, heading: str, text: str) -> None:
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(760, 480)
    v = QVBoxLayout(dlg)
    v.addWidget(label(heading, "cardtitle", wrap=True, selectable=True))
    te = QPlainTextEdit(readOnly=True)
    te.setProperty("role", "code")
    te.setPlainText(text)
    v.addWidget(te, 1)
    bb = QDialogButtonBox(QDialogButtonBox.Close)
    bb.rejected.connect(dlg.reject)
    copy = bb.addButton("Copy", QDialogButtonBox.ActionRole)
    copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(text))
    v.addWidget(bb)
    dlg.show()


class Toast(QFrame):
    """A short notification in the top-right corner of its parent widget."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setMaximumWidth(380)
        self.action = button("", "link")
        self.action.hide()
        self._cb = None
        self.action.clicked.connect(self._do_action)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(9)
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.action, 0, Qt.AlignTop)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str, level: str = "ok", action_text: str = "", action=None,
                     timeout_ms: int = 6000) -> None:
        t = th.current()
        name, _role = LEVEL_ICON.get(level, LEVEL_ICON["info"])
        # the toast is drawn in inverted colours: light tints on the dark light-theme toast and vice versa
        tints = ({"ok": "#7EE2A8", "warn": "#F5C26B", "error": "#FF9B91", "info": "#7FD6D9"} if not t.dark else
                 {"ok": th.LIGHT.ok, "warn": th.LIGHT.warn, "error": th.LIGHT.danger, "info": th.LIGHT.accent})
        from magsurvey.gui.icons import icon as mk

        self.icon.setPixmap(mk(name, tints.get(level, tints["info"]), 16).pixmap(16, 16))
        self.text.setText(text)
        self._cb = action
        self.action.setVisible(bool(action_text and action))
        self.action.setText(action_text)
        self.action.setStyleSheet(f"color: {tints['info']}; font-weight: 600; background: transparent;")
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self.timer.start(timeout_ms)

    def reposition(self) -> None:
        p = self.parentWidget()
        if p is not None:
            self.adjustSize()
            self.move(QPoint(p.width() - self.width() - 16, 12))

    def _do_action(self) -> None:
        self.hide()
        if self._cb:
            self._cb()


def show_error(parent, title: str, message: str, details: str = "") -> None:
    """A non-blocking error report: what failed, why, and technical details on request."""
    from PySide6.QtWidgets import QMessageBox

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle(title)
    box.setText(f"<b>{title}</b>")
    box.setInformativeText(message)
    if details:
        box.setDetailedText(details)
    box.setStandardButtons(QMessageBox.Ok)
    box.setWindowModality(Qt.WindowModal)
    box.open()
    app = QApplication.instance()
    if app is not None:
        app.setProperty("last_error", f"{title}\n{message}")
