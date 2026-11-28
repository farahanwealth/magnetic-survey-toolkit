"""Start page: create or open a project, try the example project, reopen a
recent one — and see the processing chain the toolkit guides you through."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QRectF, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from magsurvey._version import __version__
from magsurvey.gui import theme as th
from magsurvey.gui.icons import paint_brand
from magsurvey.gui.widgets.common import label, section
from magsurvey.gui.widgets.operation_panel import Card
from magsurvey.workflow import STAGES

MAX_RECENT = 8
STAGE_BLURBS = {
    "import": "Read the file; declare coordinates, units and what the values are.",
    "qc": "Flag spikes, gaps and bad positions — flags, not deletions.",
    "correct": "Diurnal and main-field (IGRF) corrections; line levelling.",
    "grid": "Interpolate the readings onto a regular grid.",
    "enhance": "Reduce to pole or equator, derivatives, filters.",
    "interpret": "Euler depths, edges, spectra and profiles.",
}


def recent_projects() -> list[str]:
    v = th.settings().value("recent_projects", [])
    if isinstance(v, str):
        v = [v]
    return [str(p) for p in (v or [])][:MAX_RECENT]


def remember_project(path: str) -> None:
    path = str(Path(path).resolve())
    items = [p for p in recent_projects() if Path(p).resolve() != Path(path)]
    th.settings().setValue("recent_projects", [path] + items[: MAX_RECENT - 1])


def forget_project(path: str) -> None:
    th.settings().setValue("recent_projects", [p for p in recent_projects() if p != path])


class HeroArt(QWidget):
    """Field lines of a dipole, drawn large and faint behind the title."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _e):  # noqa: N802
        t = th.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_brand(p, QRectF(self.rect()).adjusted(4, 2, -4, -2), t.accent, t.text, lines=t.accent, n_lines=4,
                    width=1.6)
        p.end()


class StagePill(QFrame):
    def __init__(self, number: int, title: str, purpose: str, parent=None):
        super().__init__(parent)
        self.setObjectName("Sunken")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 9)
        v.setSpacing(2)
        n = QLabel(f"{number}")
        n.setFont(th.font("display", 15, QFont.DemiBold))
        n.setStyleSheet(f"color: {th.current().accent}; background: transparent;")
        v.addWidget(n)
        v.addWidget(label(title, "cardtitle", wrap=True))
        v.addWidget(label(purpose, "faint", wrap=True))
        v.addStretch(1)


class WelcomePage(QWidget):
    new_project = Signal()
    open_project = Signal()
    example_project = Signal()
    open_recent = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.body = QWidget()
        self.body.setObjectName("Transparent")
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setWidget(self.body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(sc)
        self.build()

    def build(self) -> None:
        old = self.body.layout()
        if old is not None:
            from magsurvey.gui.widgets.common import clear_layout

            clear_layout(old)
            QWidget().setLayout(old)  # detach the old layout
        col = QVBoxLayout(self.body)
        col.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addStretch(1)
        inner = QWidget()
        inner.setObjectName("Transparent")
        inner.setMaximumWidth(1040)
        inner.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        row.addWidget(inner, 12)
        row.addStretch(1)
        col.addLayout(row)
        col.addStretch(1)
        v = QVBoxLayout(inner)
        v.setContentsMargins(28, 26, 28, 26)
        v.setSpacing(14)

        hero = QFrame()
        hero.setObjectName("Panel")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(28, 22, 20, 18)
        text = QVBoxLayout()
        text.setSpacing(8)
        text.addWidget(label("Magnetic Survey Toolkit", "display"))
        sub = label("From raw magnetometer readings to interpretable maps — every step explained, every step "
                    "recorded, nothing assumed silently.", "subtitle", wrap=True)
        sub.setMinimumWidth(380)
        text.addWidget(sub)
        text.addStretch(1)
        text.addWidget(label(f"Version {__version__} · open source (BSD-3-Clause) · works offline", "faint"))
        hl.addLayout(text, 3)
        art = HeroArt()
        art.setMinimumWidth(240)
        hl.addWidget(art, 2)
        v.addWidget(hero)

        actions = QHBoxLayout()
        actions.setSpacing(12)
        for title, text, icon, sig in (
                ("New project", "An empty project folder. Raw files are copied in and never modified.", "plus",
                 self.new_project),
                ("Open project", "Continue where you left off: datasets, history and notes.", "folder",
                 self.open_project),
                ("Example project", "Synthetic ground and airborne surveys with a known answer — the safest way "
                                    "to learn the workflow.", "flask", self.example_project)):
            c = Card(title, text, icon=icon)
            c.setMinimumHeight(92)
            c.clicked.connect(sig.emit)
            actions.addWidget(c, 1)
        v.addLayout(actions)

        lower = QHBoxLayout()
        lower.setSpacing(14)
        rec = QFrame()
        rec.setObjectName("Panel")
        rl = QVBoxLayout(rec)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(6)
        rl.addWidget(section("Recent projects"))
        items = recent_projects()
        if not items:
            rl.addWidget(label("Projects you open appear here.", "muted"))
        for path in items:
            rl.addWidget(self._recent_card(path))
        rl.addStretch(1)
        lower.addWidget(rec, 5)

        chain = QFrame()
        chain.setObjectName("Panel")
        cl = QVBoxLayout(chain)
        cl.setContentsMargins(14, 12, 14, 14)
        cl.setSpacing(8)
        cl.addWidget(section("The processing chain"))
        cl.addWidget(label("The rail on the left of a project follows these stages. Each operation explains "
                           "when to use it, what goes wrong, and how to check the result.", "muted", wrap=True))
        grid = QGridLayout()
        grid.setSpacing(8)
        main = [s for s in STAGES if s.key not in ("model", "report")]
        for i, s in enumerate(main):
            grid.addWidget(StagePill(s.number, s.title, STAGE_BLURBS.get(s.key, s.purpose)), i // 3, i % 3)
        cl.addLayout(grid)
        lower.addWidget(chain, 7)
        v.addLayout(lower)

    def _recent_card(self, path: str) -> QWidget:
        from magsurvey.project.project import PROJECT_FILE

        p = Path(path)
        name = p.name
        f = p / PROJECT_FILE
        exists = f.is_file()
        if exists:
            try:
                name = json.loads(f.read_text(encoding="utf-8")).get("name", name)
            except (OSError, ValueError):
                pass
        parts = p.parts
        short = str(p) if len(parts) <= 4 else str(Path(parts[0], "…", *parts[-3:]))
        c = Card(name, short if exists else f"{short} — not found", icon="folder")
        c.setToolTip(str(p))
        if exists:
            c.clicked.connect(lambda path=path: self.open_recent.emit(path))
        else:
            c.setEnabled(False)
        return c
