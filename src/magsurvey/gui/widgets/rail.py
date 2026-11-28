"""The workflow rail: the processing chain drawn as stations on a line.

Each station is a stage (Import → QC → Corrections → Grid → Enhance → Interpret
→ Model → Report). A station shows whether operations of that stage have been
run in this project (a check mark) and dims when the project has no dataset the
stage can work on (the tooltip says why). Clicking a station lists its
operations in the operation panel.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QFrame, QVBoxLayout

from magsurvey.gui import theme as th
from magsurvey.gui.icons import icon as make_icon
from magsurvey.workflow import STAGES

STAGE_ICONS = {"import": "import", "qc": "qc", "correct": "correct", "grid": "grid", "enhance": "enhance",
               "interpret": "interpret", "model": "model", "report": "report"}

RAIL_WIDTH = 76
STATION_D = 34


class RailButton(QAbstractButton):
    def __init__(self, stage, parent=None):
        super().__init__(parent)
        self.stage = stage
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.steps_run = 0
        self.available = True
        self.note = ""
        self._hover = False
        self.setAccessibleName(f"Stage {stage.number}: {stage.title}")
        self._update_tip()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(RAIL_WIDTH, 63)

    def set_state(self, steps_run: int, available: bool, note: str) -> None:
        self.steps_run, self.available, self.note = steps_run, available, note
        self._update_tip()
        self.update()

    def _update_tip(self) -> None:
        s = self.stage
        tip = f"<b>{s.number}. {s.title}</b><br>{s.purpose}"
        if self.steps_run:
            tip += f"<br><i>{self.steps_run} step(s) run in this project</i>"
        if self.note:
            tip += f"<br><i>Not available yet: {self.note}</i>"
        self.setToolTip(tip)

    def enterEvent(self, e):  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, e):  # noqa: N802
        self._hover = False
        self.update()

    def station_center(self) -> QPointF:
        return QPointF(self.width() / 2, 4 + STATION_D / 2)

    def paintEvent(self, _e):  # noqa: N802
        t = th.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = self.station_center()
        r = QRectF(c.x() - STATION_D / 2, c.y() - STATION_D / 2, STATION_D, STATION_D)
        checked = self.isChecked()
        dim = not self.available
        # station disc (cuts the connecting line)
        if checked:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t.accent))
        else:
            p.setBrush(QColor(t.surface_alt if self._hover else t.surface))
            p.setPen(QPen(QColor(t.ok if self.steps_run else (t.border if dim else t.border_strong)),
                          1.6 if self.steps_run else 1.2))
        p.drawEllipse(r)
        col = t.accent_text if checked else (t.text_faint if dim else (t.text if self._hover else t.text_muted))
        ic = make_icon(STAGE_ICONS[self.stage.key], col, 18)
        ic.paint(p, QRectF(c.x() - 9, c.y() - 9, 18, 18).toRect())
        if self.steps_run:  # done badge
            b = QRectF(r.right() - 11, r.top() - 1, 13, 13)
            p.setPen(QPen(QColor(t.surface), 1.5))
            p.setBrush(QColor(t.ok))
            p.drawEllipse(b)
            p.setPen(QPen(QColor("#FFFFFF"), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline([QPointF(b.left() + 3.4, b.center().y() + 0.2), QPointF(b.left() + 5.6, b.bottom() - 3.6),
                            QPointF(b.right() - 3.2, b.top() + 3.8)])
        f = th.font("display", 8, QFont.DemiBold if checked else QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(t.text if checked else (t.text_faint if dim else t.text_muted)))
        p.drawText(QRectF(0, r.bottom() + 2, self.width(), 16), Qt.AlignHCenter | Qt.AlignTop, self.stage.short)
        if self.hasFocus():
            p.setPen(QPen(QColor(t.accent), 1, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(3, 1, self.width() - 6, self.height() - 2), 6, 6)
        p.end()


class WorkflowRail(QFrame):
    stage_selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Rail")
        self.setFixedWidth(RAIL_WIDTH)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, RailButton] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 10)
        lay.setSpacing(2)
        for s in STAGES:
            b = RailButton(s)
            b.clicked.connect(lambda _=False, k=s.key: self.stage_selected.emit(k))
            self.group.addButton(b)
            self.buttons[s.key] = b
            lay.addWidget(b)
            if s.key == "interpret":
                lay.addSpacing(10)  # the processing chain ends here; Model and Report are side tracks
        lay.addStretch(1)

    def set_states(self, states: dict) -> None:
        for k, b in self.buttons.items():
            st = states.get(k)
            if st is not None:
                b.set_state(st.steps_run, st.available, st.note)

    def set_current(self, key: str | None) -> None:
        if key in self.buttons:
            self.buttons[key].setChecked(True)

    def paintEvent(self, e):  # noqa: N802
        t = th.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(t.surface))
        p.setPen(QPen(QColor(t.border), 1))
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
        # connectors between consecutive stations of the processing chain (label bottom → next disc)
        chain = [b for k, b in self.buttons.items() if k not in ("model", "report")]
        p.setPen(QPen(QColor(t.border_strong), 2, Qt.SolidLine, Qt.RoundCap))
        for a, b in zip(chain, chain[1:]):
            x = a.geometry().center().x()
            y1 = a.geometry().top() + 4 + STATION_D + 19
            y2 = b.geometry().top() + 3
            if y2 > y1:
                p.drawLine(x, y1, x, y2)
        p.end()
