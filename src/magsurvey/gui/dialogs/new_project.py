"""New project: a name and a location; the project folder is created for you."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QVBoxLayout

from magsurvey.gui import theme as th
from magsurvey.gui.widgets.common import Note, button, label

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def default_location() -> str:
    saved = th.settings().value("project_location", "")
    if saved and Path(str(saved)).is_dir():
        return str(saved)
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    return docs or str(Path.home())


class NewProjectDialog(QDialog):
    def __init__(self, parent=None, title: str = "New project", name: str = "", description: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self.name = QLineEdit(name)
        self.name.setPlaceholderText("e.g. Ilorin ground survey 2026")
        self.location = QLineEdit(default_location())
        browse = button("Browse…", icon="folder")
        browse.clicked.connect(self._browse)
        self.description = QLineEdit(description)
        self.description.setPlaceholderText("optional")
        self.preview = Note("", "info")
        self.create_btn = button("Create project", "primary", icon="plus")
        self.create_btn.clicked.connect(self._create)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(8)
        g.addWidget(label("Name", "muted"), 0, 0)
        g.addWidget(self.name, 0, 1, 1, 2)
        g.addWidget(label("Location", "muted"), 1, 0)
        g.addWidget(self.location, 1, 1)
        g.addWidget(browse, 1, 2)
        g.addWidget(label("Description", "muted"), 2, 0)
        g.addWidget(self.description, 2, 1, 1, 2)
        g.setColumnStretch(1, 1)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(12)
        v.addWidget(label(title, "title"))
        v.addWidget(label("A project is a folder holding copies of your raw files (never modified), the processed "
                          "datasets and the complete processing history.", "muted", wrap=True))
        v.addLayout(g)
        v.addWidget(self.preview)
        b = QHBoxLayout()
        b.addStretch(1)
        b.addWidget(cancel)
        b.addWidget(self.create_btn)
        v.addLayout(b)
        for w in (self.name, self.location):
            w.textChanged.connect(self._validate)
        self._validate()
        self.name.setFocus()

    def target(self) -> Path:
        return Path(self.location.text().strip()) / self.name.text().strip()

    def problem(self) -> str:
        n = self.name.text().strip()
        loc = self.location.text().strip()
        if not n:
            return "Enter a project name."
        if _BAD.search(n) or n in (".", ".."):
            return 'The name cannot contain < > : " / \\ | ? *'
        if not loc or not Path(loc).is_dir():
            return "Choose an existing location folder."
        t = self.target()
        if t.exists() and any(t.iterdir()):
            return f"A non-empty folder named '{n}' already exists there; choose another name."
        return ""

    def _validate(self, *_):
        msg = self.problem()
        self.create_btn.setEnabled(not msg)
        self.preview.set_level("warn" if msg else "info")
        self.preview.set_text(msg or f"The project will be created in:\n{self.target()}")

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Where should the project folder be created?",
                                             self.location.text())
        if d:
            self.location.setText(d)

    def _create(self) -> None:
        if not self.problem():
            th.settings().setValue("project_location", self.location.text().strip())
            self.accept()
