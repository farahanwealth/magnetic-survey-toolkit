"""Details of the selected dataset: statistics, metadata, how it was produced."""

from __future__ import annotations

import html
import json

from PySide6.QtWidgets import QTextBrowser

from magsurvey.core.dataset import GridDataset, VolumeDataset
from magsurvey.core.operations import REGISTRY
from magsurvey.gui import theme as th
from magsurvey.gui.widgets.common import CORRECTION_LABELS
from magsurvey.io.crs import crs_name


def _v(x) -> str:
    if isinstance(x, float):
        return f"{x:.6g}"
    if isinstance(x, (list, tuple)):
        return ", ".join(_v(i) for i in x)
    return str(x)


class DetailsView(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.show_nothing()

    def show_nothing(self) -> None:
        t = th.current()
        self.setHtml(f"<p style='color:{t.text_faint}'>Select a dataset to see its statistics, metadata and "
                     "processing record.</p>")

    def show_dataset(self, ds, project) -> None:
        t = th.current()
        e = html.escape
        m = ds.meta

        def table(rows):
            return "<table cellspacing='0'>" + "".join(
                f"<tr><td style='color:{t.text_muted}; padding:2px 18px 2px 0; white-space:nowrap'>{e(k)}</td>"
                f"<td style='padding:2px 0'>{e(_v(v))}</td></tr>" for k, v in rows) + "</table>"

        def head(text):
            return (f"<p style='margin:14px 0 4px 0; font-family:{th.Fonts.display()}; font-size:9pt; "
                    f"font-weight:600; color:{t.text_faint}; letter-spacing:1px'>{e(text.upper())}</p>")

        stats = ds.stats() if isinstance(ds, (GridDataset, VolumeDataset)) else None
        if stats is None:
            f = ds.field_values() if ds.has("field") else None
            import numpy as np

            if f is not None and np.isfinite(f).any():
                stats = {"min": float(np.nanmin(f)), "max": float(np.nanmax(f)), "mean": float(np.nanmean(f)),
                         "std": float(np.nanstd(f)), "valid values": int(np.isfinite(f).sum())}
        meta_rows = [("What the values are", m.field_kind.description), ("Quantity", m.quantity or "—"),
                     ("Unit", m.field_unit or "—"), ("Coordinate system", crs_name(m.crs)),
                     ("Coordinate unit", m.xy_unit)]
        if isinstance(ds, GridDataset):
            meta_rows += [("Nodes", f"{ds.nx} × {ds.ny}"), ("Cell size", f"{ds.dx:g} × {ds.dy:g}"),
                          ("Extent (W, E, S, N)", ", ".join(f"{v:.10g}" for v in ds.extent))]
        elif isinstance(ds, VolumeDataset):
            meta_rows += [("Cells (east × north × layers)", f"{ds.nx} × {ds.ny} × {ds.nz}"),
                          ("Cell size", f"{ds.dx:g} × {ds.dy:g}"),
                          ("Layer boundaries (depth)", ", ".join(f"{v:.4g}" for v in ds.depth_edges)),
                          ("Extent (W, E, S, N)", ", ".join(f"{v:.10g}" for v in ds.extent))]
        else:
            meta_rows += [("Records", f"{ds.n_records:,}"),
                          ("Column roles", ", ".join(f"{k} = {v}" for k, v in ds.roles.mapped().items())),
                          ("Time zone of the clock", m.time_zone or "not declared")]
        meta_rows += [("Corrections applied", ", ".join(CORRECTION_LABELS.get(c, c) for c in m.corrections) or "none"),
                      ("Synthetic", "yes — computed, not observed" if m.is_synthetic else "no")]
        parts = [f"<div style='font-family:{th.Fonts.ui()}'>",
                 f"<p style='margin:0; font-size:12pt'><b>{e(ds.name.split(' | ')[-1])}</b></p>",
                 f"<p style='margin:2px 0 0 0; color:{t.text_faint}'>{e(ds.name)}</p>"]
        if stats:
            parts += [head("Statistics"), table([(k, v) for k, v in stats.items()])]
        parts += [head("Metadata"), table(meta_rows)]
        prov = m.provenance
        if prov:
            title = REGISTRY[prov.operation].title if prov.operation in REGISTRY else prov.operation
            params = dict(prov.parameters)
            if prov.operation == "io.import_table" and isinstance(params.get("spec"), str):
                try:
                    params = {k: v for k, v in json.loads(params["spec"]).items() if v not in (None, "", [], {})}
                except ValueError:
                    pass
            parts += [head("Produced by"),
                      f"<p style='margin:0'><b>{e(title)}</b> <span style='color:{t.text_faint}'>"
                      f"({e(prov.operation)} v{e(prov.operation_version)}, {e(prov.timestamp_utc)}, magsurvey "
                      f"{e(prov.software_version)})</span></p>", table(params.items())]
            if prov.warnings:
                parts += [head("Warnings"), "".join(f"<p style='margin:2px 0; color:{t.warn}'>⚠ {e(w)}</p>"
                                                    for w in prov.warnings)]
        if project is not None:
            chain = [REGISTRY[s.operation].title if s.operation in REGISTRY else s.operation
                     for s in project.lineage(ds.id)]
            parts += [head("Lineage"), f"<p style='margin:0'>{' → '.join(e(c) for c in chain) or 'external'}</p>"]
        parts.append("</div>")
        self.setHtml("".join(parts))
