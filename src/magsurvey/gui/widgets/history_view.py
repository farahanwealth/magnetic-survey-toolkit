"""Processing history: every step, readable (operation, inputs → outputs,
parameters, warnings, results), with the raw JSON record one click away."""

from __future__ import annotations

import html
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QSplitter, QStackedWidget, QTextBrowser, QToolButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget, QPlainTextEdit,
)

from magsurvey.core.operations import REGISTRY
from magsurvey.gui import theme as th
from magsurvey.gui.icons import themed
from magsurvey.gui.widgets.common import label, section


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, (list, tuple)) and len(v) > 8:
        return f"[{', '.join(_fmt(x) for x in v[:6])}, … ({len(v)} values)]"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_fmt(x) for x in v) + "]"
    if isinstance(v, dict):
        return ", ".join(f"{k}: {_fmt(x)}" for k, x in list(v.items())[:12])
    s = str(v)
    return s if len(s) < 400 else s[:400] + " …"


class HistoryView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["#", "Operation", "Outputs", "Warnings", "Duration", "Time (UTC)"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.currentItemChanged.connect(self._show)
        self.detail = QTextBrowser()
        self.detail.setOpenExternalLinks(False)
        self.raw = QPlainTextEdit(readOnly=True)
        self.raw.setProperty("role", "code")
        self.pages = QStackedWidget()
        self.pages.addWidget(self.detail)
        self.pages.addWidget(self.raw)
        self.raw_btn = QToolButton()
        self.raw_btn.setText("Raw JSON")
        self.raw_btn.setCheckable(True)
        self.raw_btn.toggled.connect(lambda on: self.pages.setCurrentIndex(1 if on else 0))
        dbox = QFrame()
        dbox.setObjectName("Panel")
        dl = QVBoxLayout(dbox)
        dl.setContentsMargins(10, 8, 10, 8)
        h = QHBoxLayout()
        h.addWidget(section("Step details"))
        h.addStretch(1)
        h.addWidget(self.raw_btn)
        dl.addLayout(h)
        dl.addWidget(self.pages, 1)
        tbox = QFrame()
        tbox.setObjectName("Panel")
        tl = QVBoxLayout(tbox)
        tl.setContentsMargins(6, 8, 6, 6)
        th_ = QHBoxLayout()
        th_.setContentsMargins(6, 0, 6, 0)
        th_.addWidget(section("Processing history"))
        th_.addStretch(1)
        self.count = label("", "faint")
        th_.addWidget(self.count)
        tl.addLayout(th_)
        tl.addWidget(self.tree, 1)
        split = QSplitter(Qt.Vertical)
        split.addWidget(tbox)
        split.addWidget(dbox)
        split.setSizes([300, 300])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)
        self._steps = []
        self._names: dict[str, str] = {}

    def set_project(self, project) -> None:
        self.tree.clear()
        self.detail.clear()
        self.raw.clear()
        self._steps = []
        if project is None:
            self.count.setText("")
            return
        self._names = {i: e["name"] for i, e in project.dataset_entries().items()}
        self._steps = project.history
        self.count.setText(f"{len(self._steps)} step{'s' if len(self._steps) != 1 else ''}")
        for n, s in enumerate(self._steps, 1):
            title = REGISTRY[s.operation].title if s.operation in REGISTRY else s.operation
            outs = ", ".join(self._names.get(o, o[:8]).split(" | ")[-1] for o in s.outputs) or "report only"
            it = QTreeWidgetItem([str(n), title, outs, str(len(s.warnings)) if s.warnings else "",
                                  f"{s.duration_s:.2f} s", s.timestamp_utc.replace("T", " ")[:19]])
            it.setData(0, Qt.UserRole, n - 1)
            it.setToolTip(1, s.operation)
            if s.warnings:
                it.setIcon(3, themed("warn", 14, "warn"))
            self.tree.addTopLevelItem(it)
        for c in range(6):
            self.tree.resizeColumnToContents(c)
        self.tree.setColumnWidth(1, min(self.tree.columnWidth(1), 280))
        self.tree.setColumnWidth(2, min(self.tree.columnWidth(2), 260))
        if self._steps:
            self.tree.setCurrentItem(self.tree.topLevelItem(len(self._steps) - 1))

    def _show(self, item, _prev=None) -> None:
        if item is None:
            return
        st = self._steps[item.data(0, Qt.UserRole)]
        d = st.to_dict()
        if d["operation"] == "io.import_table" and isinstance(d["parameters"].get("spec"), str):
            try:
                d["parameters"]["spec"] = json.loads(d["parameters"]["spec"])
            except ValueError:
                pass
        self.raw.setPlainText(json.dumps(d, indent=2, default=str))
        t = th.current()
        e = html.escape
        title = REGISTRY[st.operation].title if st.operation in REGISTRY else st.operation
        rows = lambda items: "".join(  # noqa: E731
            f"<tr><td style='color:{t.text_muted}; padding:2px 14px 2px 0; white-space:nowrap'>{e(str(k))}</td>"
            f"<td style='padding:2px 0'>{e(_fmt(v))}</td></tr>" for k, v in items)
        params = d["parameters"]
        if st.operation == "io.import_table" and isinstance(params.get("spec"), dict):
            params = {k: v for k, v in params["spec"].items() if v not in (None, "", [], {})}
        ins = [(k, self._names.get(v, v)) for k, v in st.inputs.items()]
        outs = [(f"output {i + 1}", self._names.get(o, o)) for i, o in enumerate(st.outputs)]
        rep = [(k, v) for k, v in st.report.items() if k not in ("k", "wavelength", "power", "log_power", "counts")]
        warn = "".join(f"<p style='margin:2px 0; color:{t.warn}'>⚠ {e(w)}</p>" for w in st.warnings)
        self.detail.setHtml(
            f"<div style='font-family:{th.Fonts.ui()}'>"
            f"<p style='margin:0'><b style='font-size:12pt'>{e(title)}</b></p>"
            f"<p style='margin:2px 0 8px 0; color:{t.text_faint}'>{e(st.operation)} v{e(st.operation_version)} · "
            f"{e(st.timestamp_utc)} · {st.duration_s:.2f} s · magsurvey {e(st.software_version)}</p>"
            + (f"<p style='margin:6px 0 2px 0'><b>Warnings</b></p>{warn}" if warn else "")
            + f"<p style='margin:8px 0 2px 0'><b>Inputs → outputs</b></p><table>{rows(ins + outs) or ''}</table>"
            + f"<p style='margin:8px 0 2px 0'><b>Parameters</b></p><table>{rows(params.items())}</table>"
            + (f"<p style='margin:8px 0 2px 0'><b>Results</b></p><table>{rows(rep)}</table>" if rep else "")
            + "</div>")
