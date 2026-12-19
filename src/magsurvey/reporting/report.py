"""Processing reports (self-contained HTML and PDF).

The report is assembled from the project record — it never re-computes or
re-interprets anything. It distinguishes three levels explicitly:

1. **Mathematical processing** (recorded operations and parameters);
2. **Geophysical interpretation aids** (outputs of interpretation operations,
   which are estimates under stated assumptions);
3. **Geological hypotheses** — only the interpreter's own notes, labelled as such.
"""

from __future__ import annotations

import base64
import html
import io
import json
import textwrap
from pathlib import Path

from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

from magsurvey._version import __version__
from magsurvey.core.dataset import GridDataset, VolumeDataset, utc_now_iso
from magsurvey.core.operations import get_operation
from magsurvey.project.survey import survey_rows
from magsurvey.io.crs import crs_name
from magsurvey.references import cite

STANDARD_LIMITATIONS = [
    "Potential-field interpretation is non-unique: infinitely many source distributions can produce the same "
    "anomaly. Depths, edges and source types derived here are estimates under stated assumptions, not "
    "observations.",
    "Magnetic anomalies reflect contrasts in magnetisation; they do not by themselves identify lithology, "
    "mineralisation, faults or structures. Geological attribution requires independent evidence.",
    "IGRF models only the large-scale core field; residual external fields and model errors remain in anomalies.",
    "Grid values far from observations are blanked; values near grid edges and data gaps are less reliable for "
    "FFT-based transforms.",
]


def _fig_to_png_b64(fig: Figure) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110)
    return base64.b64encode(buf.getvalue()).decode()


def _figures_for(project, dataset_ids):
    from magsurvey.viz.maps import DEFAULT_CMAP, DEFAULT_SIGNED_CMAP, MapStyle, grid_figure, survey_figure

    out = []
    for did in dataset_ids:
        ds = project.get(did)
        if isinstance(ds, GridDataset):
            sym = ds.meta.field_kind.value in ("derived", "residual")
            style = MapStyle(cmap=DEFAULT_SIGNED_CMAP if sym else DEFAULT_CMAP, stretch="histeq", shade=not sym, graticule=bool(ds.meta.crs))
            fig = grid_figure(ds, style, figsize=(6.5, 5.5))
        elif isinstance(ds, VolumeDataset):
            from magsurvey.viz.volumes import volume_figure

            fig = volume_figure(ds, figsize=(6.5, 7.0))
        elif "section_model" in ds.meta.extra:
            from magsurvey.viz.sections import section_figure

            fig = section_figure(ds, figsize=(6.5, 5.5))
        else:
            if not (ds.has("x") and ds.has("y")):
                continue
            fig = survey_figure(ds, figsize=(6.5, 5.5),
                                flag_column="qc_any" if "qc_any" in ds.data.columns else None)
        out.append((ds, fig))
    return out


def collect(project, dataset_ids: list[str] | None = None, max_figures: int = 12) -> dict:
    entries = project.dataset_entries()
    history = project.history
    names = {i: e["name"] for i, e in entries.items()}
    if dataset_ids is None:
        imports = [i for i, e in entries.items() if e["role"] == "import"]
        made = [i for i, e in entries.items() if i not in imports and (
            e["kind"] in ("grid", "volume") or "section_model" in project.get(i).meta.extra)]
        dataset_ids = (imports + made)[:max_figures]
    refs, warnings, qc = set(), [], []
    steps = []
    for n, s in enumerate(history, 1):
        try:
            spec = get_operation(s.operation)
            title, refs_ = spec.title, spec.references
        except Exception:
            title, refs_ = s.operation, ()
        refs.update(refs_)
        warnings.extend(w for w in s.warnings if w not in warnings)
        params = dict(s.parameters)
        if s.operation == "io.import_table" and isinstance(params.get("spec"), str):
            try:
                params = json.loads(params["spec"])
            except json.JSONDecodeError:
                pass
        steps.append({"n": n, "title": title, "operation": s.operation, "time": s.timestamp_utc,
                      "inputs": [names.get(v, v) for v in s.inputs.values()],
                      "outputs": [names.get(v, v) for v in s.outputs], "params": params,
                      "warnings": s.warnings, "duration": s.duration_s, "report": s.report})
        if s.operation == "qc.run_checks":
            qc.append({"dataset": names.get(next(iter(s.inputs.values()), ""), ""),
                       "flags": s.report.get("flag_counts", {}),
                       "noise": s.report.get("fourth_difference_noise_sigma", {})})
        if s.operation == "io.import_table":
            r = s.report
            qc.append({"dataset": ", ".join(names.get(o, o) for o in s.outputs),
                       "import": {k: r.get(k) for k in ("n_records", "n_malformed", "duplicate_rows",
                                                        "duplicate_coordinates", "missing_by_column",
                                                        "possible_sentinels")}})
    datasets = []
    for i, e in entries.items():
        ds = project.get(i)
        datasets.append({"name": e["name"], "kind": e["kind"], "field_kind": ds.meta.field_kind.value,
                         "quantity": ds.meta.quantity, "unit": ds.meta.field_unit, "crs": crs_name(ds.meta.crs),
                         "size": (f"{ds.ny} x {ds.nx} nodes, cell {ds.dx:g}" if e["kind"] == "grid"
                                  else f"{ds.nz} x {ds.ny} x {ds.nx} cells, cell {ds.dx:g}" if e["kind"] == "volume"
                                  else f"{ds.n_records} records"),
                         "corrections": ", ".join(ds.meta.corrections) or "none",
                         "synthetic": ds.meta.is_synthetic, "role": e["role"]})
    return {"project": project.name, "description": project.description, "survey": project.survey,
            "notes": project.notes, "generated": utc_now_iso(), "version": __version__, "steps": steps,
            "datasets": datasets, "qc": qc, "warnings": warnings, "references": sorted(refs),
            "figure_ids": dataset_ids, "any_synthetic": any(d["synthetic"] for d in datasets),
            "raw_files": project._data.get("raw_files", {})}


CSS = """
body{font-family:Segoe UI,Helvetica,Arial,sans-serif;max-width:1000px;margin:2em auto;color:#222;line-height:1.45}
h1{border-bottom:3px solid #1f4e79;padding-bottom:.2em;color:#1f4e79} h2{color:#1f4e79;margin-top:1.6em}
table{border-collapse:collapse;width:100%;font-size:.88em;margin:.6em 0} th,td{border:1px solid #ccc;padding:4px 6px;
text-align:left;vertical-align:top} th{background:#eef3f8} .warn{background:#fff6e0;border-left:4px solid #e0a000;
padding:.4em .8em;margin:.3em 0} .synth{background:#fde8e8;border:2px solid #c00;padding:.6em;font-weight:bold}
.note{background:#eef7ee;border-left:4px solid #3a3;padding:.6em} figure{margin:1em 0;text-align:center}
figcaption{font-size:.85em;color:#555} code{font-size:.85em;background:#f4f4f4;padding:0 .2em} .small{font-size:.82em}
"""


def _kv_table(d: dict) -> str:
    if not d:
        return "<p><em>None recorded.</em></p>"
    rows = "".join(f"<tr><th>{html.escape(str(k))}</th><td>{html.escape(_plain(v))}</td></tr>" for k, v in d.items())
    return f"<table>{rows}</table>"


def render_html(project, dataset_ids=None) -> str:
    c = collect(project, dataset_ids)
    e = html.escape
    parts = [f"<!doctype html><html><head><meta charset='utf-8'><title>{e(c['project'])} — processing report</title>"
             f"<style>{CSS}</style></head><body>",
             f"<h1>{e(c['project'])}: magnetic processing report</h1>",
             f"<p class='small'>Generated {e(c['generated'])} by Magnetic Survey Processing Toolkit "
             f"(magsurvey {e(c['version'])}).</p>"]
    if c["any_synthetic"]:
        parts.append("<p class='synth'>This project contains SYNTHETIC datasets computed from forward models. "
                     "They are not observations.</p>")
    if c["description"]:
        parts.append(f"<p>{e(c['description'])}</p>")
    parts.append("<h2>1. Survey details</h2>" + _kv_table(dict(survey_rows(c["survey"]))))
    parts.append("<h3>Raw files (preserved, hashed)</h3><table><tr><th>File</th><th>SHA-256</th><th>Bytes</th></tr>")
    for rel, info in c["raw_files"].items():
        parts.append(f"<tr><td>{e(rel)}</td><td><code>{e(info['sha256'])}</code></td><td>{info.get('bytes', '')}</td></tr>")
    parts.append("</table>")
    parts.append("<h2>2. Datasets</h2><table><tr><th>Name</th><th>Type</th><th>Values</th><th>Unit</th><th>CRS</th>"
                 "<th>Size</th><th>Corrections applied</th></tr>")
    for d in c["datasets"]:
        nm = e(d["name"]) + (" <strong>(SYNTHETIC)</strong>" if d["synthetic"] else "")
        parts.append(f"<tr><td>{nm}</td><td>{e(d['kind'])}</td><td>{e(d['field_kind'])}: {e(d['quantity'])}</td>"
                     f"<td>{e(d['unit'])}</td><td>{e(d['crs'])}</td><td>{e(d['size'])}</td><td>{e(d['corrections'])}</td></tr>")
    parts.append("</table>")
    parts.append("<h2>3. Processing steps (mathematical processing)</h2>")
    for s in c["steps"]:
        parts.append(f"<h3>Step {s['n']}: {e(s['title'])}</h3><p class='small'><code>{e(s['operation'])}</code> · "
                     f"{e(s['time'])} · {s['duration']:.2f} s<br>Inputs: {e(', '.join(s['inputs']) or '—')}<br>"
                     f"Outputs: {e(', '.join(s['outputs']) or '— (report only)')}</p>")
        parts.append(_kv_table(s["params"]))
        for w in s["warnings"]:
            parts.append(f"<div class='warn'>{e(w)}</div>")
    parts.append("<h2>4. Data quality</h2>")
    for q in c["qc"]:
        parts.append(f"<h3>{e(q['dataset'])}</h3>")
        if "import" in q:
            parts.append(_kv_table(q["import"]))
        if "flags" in q:
            parts.append("<p>QC flags (records flagged for inspection; nothing deleted automatically):</p>"
                         + _kv_table(q["flags"]))
            if q["noise"]:
                vals = list(q["noise"].values())
                parts.append(f"<p>Fourth-difference white-noise estimate: median {sorted(vals)[len(vals) // 2]:.3g} nT "
                             f"over {len(vals)} line(s).</p>")
    parts.append("<h2>5. Figures</h2>")
    for ds, fig in _figures_for(project, c["figure_ids"]):
        prov = ds.meta.provenance.operation if ds.meta.provenance else ""
        parts.append(f"<figure><img src='data:image/png;base64,{_fig_to_png_b64(fig)}' style='max-width:100%'>"
                     f"<figcaption>{e(ds.name)} — {e(ds.meta.quantity or ds.meta.field_kind.value)} "
                     f"[{e(ds.meta.field_unit)}]; produced by <code>{e(prov)}</code>; CRS {e(crs_name(ds.meta.crs))}."
                     f"</figcaption></figure>")
    parts.append("<h2>6. Interpretation notes (interpreter's own text — not generated by the software)</h2>")
    parts.append(f"<div class='note'>{e(c['notes']).replace(chr(10), '<br>') if c['notes'] else '<em>No notes recorded.</em>'}</div>")
    parts.append("<h2>7. Known limitations</h2><ul>" + "".join(f"<li>{e(s)}</li>" for s in STANDARD_LIMITATIONS) + "</ul>")
    if c["warnings"]:
        parts.append("<h3>Warnings raised during processing</h3><ul>" + "".join(f"<li>{e(w)}</li>" for w in c["warnings"]) + "</ul>")
    parts.append("<h2>8. Methods references</h2><ol>" + "".join(f"<li>{e(cite(k))}</li>" for k in c["references"]) + "</ol>")
    parts.append("</body></html>")
    return "".join(parts)


def write_html_report(project, path: str | Path | None = None, dataset_ids=None) -> Path:
    path = Path(path) if path else project.root / "reports" / f"report_{utc_now_iso().replace(':', '')[:15]}.html"
    path.write_text(render_html(project, dataset_ids), encoding="utf-8")
    return path


def _text_pages(lines: list[str], title: str):
    """Yield matplotlib figures (A4 portrait) containing wrapped text."""
    wrapped = []
    for ln in lines:
        if not ln:
            wrapped.append("")
            continue
        indent = "    " if ln.startswith("  ") else ""
        wrapped.extend(textwrap.wrap(ln, 105, subsequent_indent=indent) or [""])
    per_page = 62
    for start in range(0, max(len(wrapped), 1), per_page):
        fig = Figure(figsize=(8.27, 11.69))
        fig.text(0.07, 0.965, title, fontsize=11, fontweight="bold", color="#1f4e79")
        fig.text(0.07, 0.94, "\n".join(wrapped[start:start + per_page]), fontsize=7.2, va="top", family="monospace")
        yield fig


def _plain(v) -> str:
    """A parameter or QC value as a reader would write it (not JSON)."""
    if v is None or v == "" or v == [] or v == {}:
        return "-"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_plain(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return ", ".join(_plain(x) for x in v)
    return str(v)


def _pairs(d: dict | None) -> str:
    return "; ".join(f"{k} = {_plain(v)}" for k, v in (d or {}).items()) or "-"


def write_pdf_report(project, path: str | Path | None = None, dataset_ids=None) -> Path:
    """PDF report: text pages (metadata, steps, QC, limitations) + figure pages."""
    c = collect(project, dataset_ids)
    path = Path(path) if path else project.root / "reports" / f"report_{utc_now_iso().replace(':', '')[:15]}.pdf"
    L = [f"Generated {c['generated']} by magsurvey {c['version']}", ""]
    if c["any_synthetic"]:
        L += ["*** This project contains SYNTHETIC datasets (forward models, not observations). ***", ""]
    if c["description"]:
        L += [c["description"], ""]
    L += ["1. SURVEY DETAILS"] + ([f"  {k}: {v}" for k, v in survey_rows(c["survey"])]
                                  or ["  Not recorded (Project > Survey details in the interface)."]) + [""]
    L += ["RAW FILES (SHA-256)"] + [f"  {k}: {v['sha256']}" for k, v in c["raw_files"].items()] + [""]
    L += ["2. DATASETS"] + [f"  {d['name']}{' (SYNTHETIC)' if d['synthetic'] else ''} | {d['kind']} | {d['field_kind']}: "
                           f"{d['quantity']} [{d['unit']}] | {d['crs']} | {d['size']} | corrections: {d['corrections']}"
                           for d in c["datasets"]] + [""]
    L += ["3. PROCESSING STEPS"]
    for s in c["steps"]:
        L.append(f"  Step {s['n']}: {s['title']} ({s['operation']}) {s['time']}")
        L.append(f"    inputs: {', '.join(s['inputs']) or '-'}; outputs: {', '.join(s['outputs']) or '-'}")
        L.append("    parameters: " + _pairs(s["params"]))
        L += [f"    WARNING: {w}" for w in s["warnings"]]
    L += ["", "4. DATA QUALITY"]
    for q in c["qc"]:
        L.append(f"  {q['dataset']}: " + _pairs(q.get("import") or q.get("flags")))
    L += ["", "5. FIGURES", "  One map per dataset, on the pages after the text."]
    L += ["", "6. INTERPRETATION NOTES (interpreter's own text)", "  " + (c["notes"] or "No notes recorded."), "",
          "7. KNOWN LIMITATIONS"] + [f"  - {s}" for s in STANDARD_LIMITATIONS] + [""]
    L += ["8. METHODS REFERENCES"] + [f"  [{i}] {cite(k)}" for i, k in enumerate(c["references"], 1)]
    with PdfPages(path) as pdf:
        for fig in _text_pages(L, f"{c['project']}: magnetic processing report"):
            pdf.savefig(fig)
        for ds, fig in _figures_for(project, c["figure_ids"]):
            pdf.savefig(fig)
        md = pdf.infodict()
        md["Title"] = f"{c['project']} processing report"
        md["Creator"] = f"magsurvey {__version__}"
    return path
