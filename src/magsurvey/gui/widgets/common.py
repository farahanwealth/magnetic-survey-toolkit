"""Small building blocks of the design system: text roles, chips, notes, buttons."""

from __future__ import annotations

import html

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from magsurvey.gui import theme as th
from magsurvey.gui.icons import themed

CORRECTION_LABELS = {
    "diurnal": "Diurnal",
    "loop_drift": "Loop drift",
    "lag": "Lag",
    "main_field": "Main field (IGRF)",
    "tie_line_levelling": "Tie-line levelled",
    "microlevelling": "Microlevelled",
    "qc_edit": "QC edited",
    "unit_conversion": "Unit converted",
}


def label(text: str = "", role: str | None = None, wrap: bool = False, selectable: bool = False,
          rich: bool = False) -> QLabel:
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(wrap)
    lab.setTextFormat(Qt.RichText if rich else Qt.PlainText)
    if rich:
        lab.setOpenExternalLinks(True)
    if selectable:
        lab.setTextInteractionFlags(Qt.TextSelectableByMouse | (Qt.LinksAccessibleByMouse if rich else Qt.NoTextInteraction))
    return lab


class ElidedLabel(QLabel):
    """A one-line label that shortens its text with '…' instead of overflowing;
    the full text is in the tooltip."""

    def __init__(self, text: str = "", role: str | None = None, parent: QWidget | None = None):
        super().__init__(text, parent)
        if role:
            self.setProperty("role", role)
        # natural width when there is room; may shrink (with '…') down to the minimum size hint
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self.setToolTip(text)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, super().minimumSizeHint().height())

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.setFont(self.font())
        fm = p.fontMetrics()
        r = self.contentsRect()
        p.drawText(r, int(self.alignment() | Qt.AlignVCenter), fm.elidedText(self.text(), Qt.ElideRight, r.width()))
        p.end()


class ElidingButton(QPushButton):
    """A push button whose text is shortened with '…' to fit, keeping its icon visible."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self._full = text

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._fit()

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self._fit()

    def _fit(self) -> None:
        room = self.width() - (self.iconSize().width() + 40 if not self.icon().isNull() else 28)
        super().setText(self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(room, 30)))


def section(text: str) -> QLabel:
    """Small upper-case section heading with letter spacing."""
    lab = ElidedLabel(text.upper(), "section")
    f = th.font("display", 8.5, QFont.DemiBold)
    f.setLetterSpacing(QFont.AbsoluteSpacing, 0.8)
    lab.setFont(f)
    return lab


def divider() -> QFrame:
    d = QFrame()
    d.setObjectName("Divider")
    d.setFrameShape(QFrame.NoFrame)
    return d


def button(text: str, variant: str | None = None, icon: str | None = None, icon_role: str = "muted",
           tooltip: str = "") -> QPushButton:
    b = QPushButton(text)
    if variant:
        b.setProperty("variant", variant)
    if icon:
        b.setIcon(themed(icon, 16, "on_accent" if variant == "primary" else icon_role))
        b.setProperty("icon_name", icon)
        b.setProperty("icon_role", "on_accent" if variant == "primary" else icon_role)
    if tooltip:
        b.setToolTip(tooltip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def tool(icon: str, tooltip: str, checkable: bool = False, size: int = 18, text: str = "") -> QToolButton:
    b = QToolButton()
    b.setIcon(themed(icon, size))
    b.setProperty("icon_name", icon)
    b.setIconSize(QSize(size, size))
    b.setToolTip(tooltip)
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoRaise(True)
    if text:
        b.setText(text)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    return b


def refresh_icons(root: QWidget) -> None:
    """Re-colour the icons of buttons created with :func:`button`/:func:`tool`
    after a theme change."""
    for w in [root, *root.findChildren(QWidget)]:
        name = w.property("icon_name")
        if name and hasattr(w, "setIcon"):
            size = w.iconSize().width() if hasattr(w, "iconSize") else 16
            w.setIcon(themed(name, size or 16, w.property("icon_role") or "muted"))


def clear_layout(lay: QLayout) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())


class Chip(QLabel):
    """A rounded pill: field kinds, corrections, flags."""

    def __init__(self, text: str, fg: str, bg: str, parent: QWidget | None = None, tooltip: str = ""):
        super().__init__(text, parent)
        f = th.font("display", 8.5, QFont.DemiBold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 0.3)
        self.setFont(f)
        self.set_colors(fg, bg)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        if tooltip:
            self.setToolTip(tooltip)

    def set_colors(self, fg: str, bg: str) -> None:
        self.setStyleSheet(f"QLabel {{ color: {fg}; background: {bg}; border-radius: 9px; padding: 1px 8px; }}")


def kind_chip(kind: str, tooltip: str = "") -> Chip:
    fg, bg = th.current().kind_colors(kind)
    return Chip(th.KIND_LABELS.get(kind, kind), fg, bg, tooltip=tooltip)


def status_chip(text: str, level: str = "ok", tooltip: str = "") -> Chip:
    t = th.current()
    fg, bg = {"ok": (t.ok, t.ok_soft), "warn": (t.warn, t.warn_soft), "danger": (t.danger, t.danger_soft),
              "info": (t.accent, t.accent_soft), "plain": (t.text_muted, t.surface_alt)}[level]
    return Chip(text, fg, bg, tooltip=tooltip)


def paint_chip(p: QPainter, x: float, cy: float, text: str, fg: str, bg: str, font: QFont,
               align_right: bool = False) -> float:
    """Draw a chip at (x, centre y); returns its width. ``align_right``: x is the right edge."""
    fm = QFontMetricsF(font)
    w = fm.horizontalAdvance(text) + 14
    h = fm.height() + 3
    left = x - w if align_right else x
    r = QRectF(left, cy - h / 2, w, h)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(bg))
    p.drawRoundedRect(r, h / 2, h / 2)
    p.setPen(QColor(fg))
    p.setFont(font)
    p.drawText(r, Qt.AlignCenter, text)
    p.restore()
    return w


class Note(QFrame):
    """A tinted note with an icon: info, warn, danger, ok. Text may be rich."""

    STYLES = {"info": ("Note", "info", "accent"), "warn": ("NoteWarn", "warn", "warn"),
              "danger": ("NoteDanger", "error", "danger"), "ok": ("NoteOk", "ok", "ok")}

    def __init__(self, text: str = "", level: str = "info", rich: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self._icon = QLabel()
        self._icon.setFixedSize(18, 18)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.RichText if rich else Qt.PlainText)
        self.text.setOpenExternalLinks(True)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 7, 10, 7)
        lay.setSpacing(8)
        lay.addWidget(self._icon, 0, Qt.AlignTop)
        lay.addWidget(self.text, 1)
        self.set_level(level)
        self.set_text(text)

    def set_level(self, level: str) -> None:
        obj, icon, role = self.STYLES.get(level, self.STYLES["info"])
        self.level = level
        self.setObjectName(obj)
        self._icon.setPixmap(themed(icon, 16, role).pixmap(16, 16))
        th.repolish(self)

    def set_text(self, text: str) -> None:
        self.text.setText(text)


def rich_list(items, bullet: str = "•") -> str:
    return "<br>".join(f"{bullet} {html.escape(i)}" for i in items)


class EmptyState(QWidget):
    """Centred illustration-free empty state: title, explanation and actions."""

    def __init__(self, title: str, text: str, actions: list[QPushButton] | None = None, icon: str = "info",
                 parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.addStretch(1)
        ic = QLabel()
        ic.setPixmap(themed(icon, 40, "faint").pixmap(40, 40))
        ic.setAlignment(Qt.AlignCenter)
        lay.addWidget(ic)
        t = label(title, "title")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        s = label(text, "muted", wrap=True)
        s.setAlignment(Qt.AlignCenter)
        s.setMaximumWidth(460)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(s)
        row.addStretch(1)
        lay.addLayout(row)
        if actions:
            br = QHBoxLayout()
            br.addStretch(1)
            for b in actions:
                br.addWidget(b)
            br.addStretch(1)
            lay.addSpacing(6)
            lay.addLayout(br)
        lay.addStretch(2)
