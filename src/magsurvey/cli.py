"""Command-line interface: ``magsurvey <command> ...``

Examples::

    magsurvey examples ./data                      # write the synthetic example datasets
    magsurvey info ./data/ground_survey_raw.csv    # sniff a file and suggest column roles
    magsurvey new ./myproj --name "Ground survey"
    magsurvey import ./myproj ./data/airborne_lines.xyz --roles x=X,y=Y,field=MAG,elevation=Z \\
        --crs EPSG:32633 --kind anomaly
    magsurvey list ./myproj
    magsurvey run ./myproj gridding.grid --input survey=airborne_lines --param cell_size=50
    magsurvey ops                                  # list operations
    magsurvey describe transforms.reduce_to_pole   # parameters and assumptions
    magsurvey recipe ./myproj recipe.json          # export the processing recipe
    magsurvey replay recipe.json ./newproj --raw raw/airborne_lines.xyz=./other.xyz
    magsurvey report ./myproj --pdf
    magsurvey gui ./myproj
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path

from magsurvey._version import __version__


def _kv(items: list[str] | None) -> dict[str, str]:
    out = {}
    for it in items or []:
        for part in it.split(","):
            if not part.strip():
                continue
            if "=" not in part:
                raise SystemExit(f"Expected key=value, got {part!r}")
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _resolve_dataset(project, ref: str) -> str:
    entries = project.dataset_entries()
    if ref in entries:
        return ref
    hits = [i for i, e in entries.items() if e["name"] == ref]
    if len(hits) == 1:
        return hits[0]
    hits = [i for i in entries if i.startswith(ref)]
    if len(hits) == 1:
        return hits[0]
    raise SystemExit(f"Dataset {ref!r} not found (or ambiguous). Use 'magsurvey list'.")


def cmd_examples(a):
    from magsurvey.modelling.examples import make_all_examples

    for k, p in make_all_examples(a.directory).items():
        print(f"{k:10s} {p}")


def cmd_info(a):
    from magsurvey.io import sniff_file

    s = sniff_file(a.file)
    print(f"Encoding: {s.encoding}\nDelimiter: {s.delimiter_name}\nHeader line: {s.header_line}")
    print(f"Columns: {s.columns}\nSuggested roles: {s.suggested_roles}")
    for n in s.notes:
        print(f"Note: {n}")
    print(s.preview.head(8).to_string())


def cmd_new(a):
    from magsurvey.project import Project

    p = Project.create(a.directory, a.name, description=a.description or "")
    print(f"Created project '{p.name}' at {p.root}")


def cmd_import(a):
    from magsurvey.io import ImportSpec
    from magsurvey.project import Project

    p = Project.open(a.project)
    spec = ImportSpec(path=a.file, roles=_kv(a.roles), crs=a.crs, field_unit=a.unit, field_kind=a.kind,
                      time_kind=a.time_kind, time_zone=a.time_zone, date_column=a.date_column,
                      survey_date=a.survey_date, nodata_values=[v for v in (a.nodata or "").split(",") if v],
                      name=a.name)
    r = p.import_table(spec)
    print(f"Imported '{r.output.name}' ({r.output.n_records} records) id={r.output.id}")
    from magsurvey.io.tabular import ImportReport
    print("\n".join(ImportReport(**r.report).summary_lines()))


def cmd_list(a):
    from magsurvey.project import Project

    p = Project.open(a.project)
    print(f"Project: {p.name}\n\nDatasets:")
    for i, e in p.dataset_entries().items():
        print(f"  {i[:8]}  {e['kind']:6s} {e['field_kind']:12s} {e['name']}")
    print("\nHistory:")
    for n, s in enumerate(p.history, 1):
        print(f"  {n:3d}. {s.timestamp_utc}  {s.operation}  -> {len(s.outputs)} output(s)"
              + (f"  [{len(s.warnings)} warning(s)]" if s.warnings else ""))


def cmd_ops(a):
    from magsurvey.core.operations import list_operations

    cat = None
    for s in list_operations():
        if a.category and s.category.lower() != a.category.lower():
            continue
        if s.category != cat:
            cat = s.category
            print(f"\n{cat}")
        print(f"  {s.name:42s} {s.title}")


def cmd_describe(a):
    from magsurvey.core.operations import get_operation
    from magsurvey.references import cite

    s = get_operation(a.operation)
    print(f"{s.title}  ({s.name}, version {s.version})\n")
    print(textwrap.fill(" ".join(s.description.split()), 100))
    print("\nInputs:" if s.inputs else "")
    for i in s.inputs:
        print(f"  {i.name}: {i.kind}{' (optional)' if i.optional else ''}")
    print("\nParameters:")
    for p in s.params:
        rng = "" if p.minimum is None and p.maximum is None else f" range [{p.minimum}, {p.maximum}]"
        ch = f" choices {list(p.choices)}" if p.choices else ""
        dflt = p.default if p.kind != "text" else "(text)"
        print(f"  {p.name} ({p.kind}{', optional' if p.allow_none else ''}) default={dflt}{rng}{ch} {p.unit}")
        if p.help:
            print("      " + p.help)
    if s.references:
        print("\nReferences:")
        for r in s.references:
            print("  - " + cite(r))


def cmd_run(a):
    from magsurvey.core.operations import get_operation
    from magsurvey.project import Project

    p = Project.open(a.project)
    spec = get_operation(a.operation)
    inputs = {k: _resolve_dataset(p, v) for k, v in _kv(a.input).items()}
    params = {}
    for k, v in _kv(a.param).items():
        params[k] = None if v.lower() in ("none", "null", "") else v
    r = p.run(spec.name, inputs, params, progress=None)
    for w in r.warnings:
        print(f"WARNING: {w}")
    for ds in r.outputs:
        print(f"Output: {ds.name}  id={ds.id}")
    if r.report:
        print(json.dumps({k: v for k, v in r.report.items() if not isinstance(v, list) or len(v) < 20},
                         indent=2, default=str))


def cmd_recipe(a):
    from magsurvey.project import Project

    p = Project.open(a.project)
    ids = [_resolve_dataset(p, d) for d in a.dataset] if a.dataset else None
    print(f"Recipe written to {p.save_recipe(a.output, ids)}")


def cmd_replay(a):
    from magsurvey.project import Project, ProjectError

    root = Path(a.project)
    try:
        p = Project.open(root)
    except ProjectError:
        p = Project.create(root, a.name or "Replay")
    out = p.replay(a.recipe, raw_file_map=_kv(a.raw))
    for c in out["checks"]:
        print(f"  {c['operation']:40s} {'identical' if c['identical'] else 'DIFFERENT'}")
    for n in out["notes"]:
        print(f"NOTE: {n}")
    print("All outputs bit-identical to the recipe." if out["all_identical"] else
          "Some outputs differ from the original run (different input data, versions or platform).")


def cmd_report(a):
    from magsurvey.project import Project
    from magsurvey.reporting import write_html_report, write_pdf_report

    p = Project.open(a.project)
    print(f"HTML report: {write_html_report(p)}")
    if a.pdf:
        print(f"PDF report:  {write_pdf_report(p)}")


def cmd_gui(a):
    from magsurvey.gui.app import main as gui_main

    return gui_main([a.project] if a.project else [])


def cmd_selftest(a):
    """Check an installation: a small processing chain on synthetic data, each
    library the toolkit relies on, and (unless --no-gui) the interface off screen."""
    import os
    import shutil
    import tempfile
    import time

    import numpy as np

    work = Path(tempfile.mkdtemp(prefix="magsurvey_selftest_"))
    state: dict = {}
    results: list[tuple[str, bool, str]] = []

    def check(name, fn):
        t0 = time.perf_counter()
        try:
            detail = fn() or ""
            ok = True
        except Exception as exc:  # noqa: BLE001 - every failure is reported, none stops the others
            detail, ok = f"{type(exc).__name__}: {exc}", False
            cause = exc.__cause__ or exc.__context__
            while cause is not None:  # the underlying error, e.g. a library that failed to load
                detail += f" <- {type(cause).__name__}: {cause}"
                cause = cause.__cause__ or cause.__context__
        dt = time.perf_counter() - t0
        results.append((name, ok, detail))
        print(f"{'ok  ' if ok else 'FAIL'}  {name} ({dt:.1f} s){': ' + detail if detail else ''}", flush=True)

    def example():
        from magsurvey.modelling.examples import make_example_project

        p = make_example_project(work / "project")
        state["p"] = p
        state["ids"] = {e["name"]: i for i, e in p.dataset_entries().items()}
        return f"{len(state['ids'])} datasets"

    def chain():
        p, ids = state["p"], state["ids"]
        qc = p.run("qc.run_checks", {"survey": ids["ground raw"]}, {}).output
        dc = p.run("corrections.diurnal", {"survey": qc.id, "base": ids["base station"]}, {}).output
        an = p.run("corrections.igrf_removal", {"survey": dc.id}, {"height_reference": "mean_sea_level"}).output
        g = p.run("gridding.grid", {"survey": an.id}, {"cell_size": 2.5, "blank_distance": 15.0}).output
        rtp = p.run("transforms.reduce_to_pole", {"grid": g.id}, {"inclination": 63.7, "declination": 4.99}).output
        state["grid"], state["anomaly"] = g, an
        if not np.isfinite(rtp.values).any():
            raise RuntimeError("the reduced-to-pole grid is empty")
        return f"QC, diurnal, IGRF-14, gridding ({g.nx} x {g.ny}), reduction to the pole"

    def advanced():
        from matplotlib.figure import Figure

        from magsurvey.viz.scene3d import plot_relief

        p, an = state["p"], state["anomaly"]
        k = p.run("gridding.kriging", {"survey": an.id}, {"cell_size": 10.0, "blank_distance": 20.0})
        e = p.run("gridding.equivalent_sources", {"survey": an.id}, {"cell_size": 10.0, "blank_distance": 20.0})
        for r in (k, e):
            if not np.isfinite(r.outputs[0].values).any():
                raise RuntimeError(f"the {r.step.operation} grid is empty")
        fig = Figure(figsize=(5, 4))
        plot_relief(fig.add_subplot(111, projection="3d"), state["grid"])
        fig.savefig(work / "relief.png", dpi=60)
        return (f"kriging ({k.report['variogram_model']} variogram), equivalent sources "
                f"({e.report['sources']} sources), 3D relief drawn")

    def modelling():
        from magsurvey.viz.sections import section_figure
        from magsurvey.viz.volumes import volume_figure

        p, g = state["p"], state["grid"]
        field = {"field_intensity": 48500.0, "field_inclination": 63.7, "field_declination": 4.99, "height": 2.0}
        west, east, south, north = g.extent
        y = (south + north) / 2
        line = p.run("analysis.profile", {"grid": g.id}, {"x1": west, "y1": y, "x2": east, "y2": y, "n_points": 100}).output
        sec = p.run("modelling.profile_model", {"survey": line.id}, field)
        inv = p.run("modelling.invert_susceptibility", {"grid": g.id}, {**field, "cell_size": 10.0, "depth": 60.0})
        if not inv.report["misfit_per_datum"] < 10:
            raise RuntimeError("the inversion does not explain the grid")
        section_figure(sec.output).savefig(work / "section.png", dpi=60)
        volume_figure(inv.output).savefig(work / "volume.png", dpi=60)
        return f"a body under a profile, a 3-D inversion ({inv.report['cells']:,} cells), both drawn"

    def gpu3d():
        from magsurvey.viz.vtk3d import gpu_views_check

        opengl, views, why = gpu_views_check()
        if not opengl:
            return f"the simple 3D view will be used here: {why}"
        if not views:
            raise RuntimeError(f"OpenGL works, but drawing the 3D views failed: {why}")
        return "relief, depths, readings and model cells drawn on the GPU (in a separate process)"

    def geotiff():
        from magsurvey.io.grids import read_raster, write_raster

        g = state["grid"]
        back, _ = read_raster(write_raster(g, work / "grid.tif"), field_kind="anomaly")
        same = np.allclose(back.values, g.values, equal_nan=True)
        if not same:
            raise RuntimeError("the GeoTIFF read back differs from the grid written")
        return "written and read back unchanged (GDAL)"

    def geopackage():
        from magsurvey.io.export import write_geopackage

        return f"{write_geopackage(state['anomaly'], work / 'points.gpkg').stat().st_size:,} bytes"

    def gdf2():
        from magsurvey.io import ImportSpec
        from magsurvey.io.tabular import read_table

        (work / "s.dfn").write_text("DEFN 1 ST=RECD,RT=;LINE:I6\nDEFN 2 ST=RECD,RT=;X:F10.1\nDEFN 3 ST=RECD,RT=;Y:F11.1\n"
                                    "DEFN 4 ST=RECD,RT=;MAG:F10.2:NULL=-99999.00\nDEFN 5 ST=RECD,RT=;END DEFN\n")
        rows = [f"{1010:6d}{500000.0 + 10 * k:10.1f}{6100000.0:11.1f}{51234.5 + k:10.2f}" for k in range(50)]
        (work / "s.dat").write_text("\n".join(rows) + "\n")
        ds, _ = read_table(ImportSpec(path=str(work / "s.dat"), roles={"x": "X", "y": "Y", "field": "MAG"},
                                      field_kind="total_field"))
        if ds.n_records != 50 or abs(float(ds.field_values()[-1]) - 51283.5) > 1e-9:
            raise RuntimeError("ASEG-GDF2 values not read correctly")
        return "50 records (Arrow)"

    def reports():
        from magsurvey.reporting.report import write_html_report, write_pdf_report

        html, pdf = write_html_report(state["p"]), write_pdf_report(state["p"])
        return f"HTML {html.stat().st_size:,} bytes, PDF {pdf.stat().st_size:,} bytes"

    def gui():
        if not a.screen:
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from magsurvey.gui.app import create_app
        from magsurvey.gui.main_window import MainWindow
        from magsurvey.project import Project

        app = create_app()
        w = MainWindow()
        w.resize(1280, 800)
        w.set_project(Project.open(state["p"].root))
        w.show()
        w.tree.setCurrentItem(w.datasets.items[state["grid"].id])
        for _ in range(60):
            app.processEvents()
            time.sleep(0.01)
        shot = work / "window.png"
        w.grab().save(str(shot))
        detail = ""
        if a.screen:  # open the 3D tab on the real screen: the GPU view must start
            w.show_tab(5)
            for _ in range(150):
                app.processEvents()
                time.sleep(0.01)
            v = w.view3d
            if v.engine != "gpu":
                detail = f"; 3D tab: simple view ({getattr(v, '_simple_reason', 'unknown reason')})"
            elif not v.gpu.renderer.actors:
                raise RuntimeError("the GPU 3D view started but drew nothing")
            else:
                detail = "; 3D tab: GPU view drawn"
        w.close()
        if not shot.is_file() or shot.stat().st_size < 10_000:
            raise RuntimeError("the window did not render")
        where = "on screen" if a.screen else f"off screen ({os.environ.get('QT_QPA_PLATFORM', '')})"
        return f"main window rendered {where}{detail}"

    print(f"magsurvey {__version__} self-test, working in {work}", flush=True)
    check("example project", example)
    if "p" in state:
        check("processing chain", chain)
    if "grid" in state:
        check("kriging, equivalent sources, 3D", advanced)
        check("modelling and inversion", modelling)
        check("GPU 3D view", gpu3d)
        check("GeoTIFF export", geotiff)
        check("GeoPackage export", geopackage)
    check("ASEG-GDF2 import", gdf2)
    if "p" in state:
        check("reports", reports)
        if not a.no_gui:
            check("interface", gui)
    failed = [n for n, ok, _ in results if not ok]
    if a.keep:
        print(f"Files kept in {work}")
    else:
        shutil.rmtree(work, ignore_errors=True)
    print(f"{len(results) - len(failed)} of {len(results)} checks passed" + (f"; failed: {', '.join(failed)}"
                                                                             if failed else "."))
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="magsurvey", description="Magnetic Survey Processing Toolkit")
    ap.add_argument("--version", action="version", version=f"magsurvey {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("examples", help="write synthetic example datasets")
    s.add_argument("directory")
    s.set_defaults(func=cmd_examples)
    s = sub.add_parser("info", help="sniff a delimited file")
    s.add_argument("file")
    s.set_defaults(func=cmd_info)
    s = sub.add_parser("new", help="create a project")
    s.add_argument("directory")
    s.add_argument("--name", required=True)
    s.add_argument("--description")
    s.set_defaults(func=cmd_new)
    s = sub.add_parser("import", help="import a table into a project")
    s.add_argument("project")
    s.add_argument("file")
    s.add_argument("--roles", action="append", help="role=column pairs, e.g. x=E,y=N,field=TMI")
    s.add_argument("--crs")
    s.add_argument("--unit", default="nT")
    s.add_argument("--kind", default="unknown", help="total_field | anomaly | residual | regional | unknown")
    s.add_argument("--time-kind", default="auto")
    s.add_argument("--time-zone")
    s.add_argument("--date-column")
    s.add_argument("--survey-date")
    s.add_argument("--nodata")
    s.add_argument("--name")
    s.set_defaults(func=cmd_import)
    s = sub.add_parser("list", help="list datasets and history")
    s.add_argument("project")
    s.set_defaults(func=cmd_list)
    s = sub.add_parser("ops", help="list operations")
    s.add_argument("--category")
    s.set_defaults(func=cmd_ops)
    s = sub.add_parser("describe", help="describe an operation")
    s.add_argument("operation")
    s.set_defaults(func=cmd_describe)
    s = sub.add_parser("run", help="run an operation in a project")
    s.add_argument("project")
    s.add_argument("operation")
    s.add_argument("--input", action="append", help="slot=dataset (id, id prefix or name)")
    s.add_argument("--param", action="append", help="name=value")
    s.set_defaults(func=cmd_run)
    s = sub.add_parser("recipe", help="export a replayable recipe")
    s.add_argument("project")
    s.add_argument("output")
    s.add_argument("--dataset", action="append")
    s.set_defaults(func=cmd_recipe)
    s = sub.add_parser("replay", help="replay a recipe into a project")
    s.add_argument("recipe")
    s.add_argument("project")
    s.add_argument("--raw", action="append", help="raw/file=replacement/path")
    s.add_argument("--name")
    s.set_defaults(func=cmd_replay)
    s = sub.add_parser("report", help="write processing report")
    s.add_argument("project")
    s.add_argument("--pdf", action="store_true")
    s.set_defaults(func=cmd_report)
    s = sub.add_parser("gui", help="start the graphical interface")
    s.add_argument("project", nargs="?")
    s.set_defaults(func=cmd_gui)
    s = sub.add_parser("selftest", help="check the installation on synthetic data")
    s.add_argument("--no-gui", action="store_true", help="skip opening the interface")
    s.add_argument("--keep", action="store_true", help="keep the files it writes")
    s.add_argument("--screen", action="store_true",
                   help="open the interface on the screen and check the GPU 3D view (a window appears briefly)")
    s.set_defaults(func=cmd_selftest)
    s = sub.add_parser("probe-3d", help="check whether the GPU 3D view (OpenGL 3.2) can be used on this computer")
    s.add_argument("--views", action="store_true", help="also draw the three 3D views and pick a point")
    s.set_defaults(func=cmd_probe_3d)
    return ap


def cmd_probe_3d(a):
    """Print 'opengl 1' if VTK can really draw here, else 'opengl 0' and the
    reason. It draws a small red sphere off screen and checks the pixels: VTK's
    own SupportsOpenGL() was found to answer yes on a machine that cannot draw.
    Run in a separate process by the interface, because a driver without
    OpenGL 3.2 may abort the process instead of raising an error."""
    try:
        import vtkmodules.vtkInteractionStyle  # noqa: F401
        import vtkmodules.vtkRenderingOpenGL2  # noqa: F401
        from vtkmodules.util.numpy_support import vtk_to_numpy
        from vtkmodules.vtkFiltersSources import vtkSphereSource
        from vtkmodules.vtkRenderingCore import (
            vtkActor, vtkPolyDataMapper, vtkRenderer, vtkRenderWindow, vtkWindowToImageFilter,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"opengl 0 PyVista/VTK is not available ({type(exc).__name__})")
        return 0
    window = vtkRenderWindow()
    window.SetOffScreenRendering(1)
    if not window.SupportsOpenGL():
        print("opengl 0 the graphics driver does not offer OpenGL 3.2")
        return 0
    sphere = vtkSphereSource()
    mapper = vtkPolyDataMapper()
    mapper.SetInputConnection(sphere.GetOutputPort())
    actor = vtkActor()
    actor.SetMapper(mapper)
    actor.GetProperty().SetColor(1.0, 0.0, 0.0)
    actor.GetProperty().SetAmbient(1.0)
    actor.GetProperty().SetDiffuse(0.0)
    renderer = vtkRenderer()
    renderer.SetBackground(0.0, 0.0, 0.0)
    renderer.AddActor(actor)
    window.AddRenderer(renderer)
    window.SetSize(64, 64)
    window.Render()
    grab = vtkWindowToImageFilter()
    grab.SetInput(window)
    grab.Update()
    img = vtk_to_numpy(grab.GetOutput().GetPointData().GetScalars())
    window.Finalize()
    red = int(((img[:, 0] > 150) & (img[:, 1] < 80) & (img[:, 2] < 80)).sum()) if img.size else 0
    if red < 50:
        print("opengl 0 a test drawing came out empty (no working OpenGL 3.2)")
        return 0
    print("opengl 1", flush=True)
    if getattr(a, "views", False):
        try:
            _draw_views_check()
            print("views 1")
        except Exception as exc:  # noqa: BLE001
            print(f"views 0 {type(exc).__name__}: {exc}")
    return 0


def _draw_views_check() -> None:
    """Draw the relief (with contours), the depth view (with spheres), survey lines and
    the cells of a 3-D model on synthetic data off screen, and pick a point in each: every
    VTK module the 3D tab needs is loaded, so a missing one shows up here."""
    import numpy as np
    import pandas as pd
    import pyvista as pv

    from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, GridDataset, SurveyDataset, VolumeDataset
    from magsurvey.viz import vtk3d
    from magsurvey.viz.maps import MapStyle

    yy, xx = np.mgrid[0:41, 0:61].astype(float)
    meta = DatasetMeta(name="check", field_kind=FieldKind.ANOMALY, field_unit="nT", xy_unit="metre")
    g = GridDataset(40 * np.exp(-((xx - 30) ** 2 + (yy - 20) ** 2) / 60.0) - 5, 0.0, 0.0, 10.0, 10.0, meta)
    rows = [(1000 + k, x, k * 100.0, 80 + 0.02 * x, np.sin(x / 60.0) * 10)
            for k in range(3) for x in np.arange(0, 500, 10.0)]
    sv = SurveyDataset(data=pd.DataFrame(rows, columns=["line", "x", "y", "z", "tmi"]),
                       roles=ColumnRoles(x="x", y="y", field="tmi", elevation="z", line="line"), meta=meta)
    depths = {"check": (np.array([300.0, 200.0]), np.array([200.0, 150.0]), np.array([30.0, 15.0]))}
    cells = np.zeros((6, 20, 30))
    cells[1:5, 5:15, 8:22] = 0.05
    vol = VolumeDataset(cells, 0.0, 0.0, 10.0, 10.0, np.arange(0.0, 130.0, 20.0), DatasetMeta(
        name="check", field_kind=FieldKind.MODEL, field_unit="SI", xy_unit="metre"))
    views = (("relief", lambda pl: vtk3d.draw_relief(pl, g, MapStyle(), contours=True)),
             ("depths", lambda pl: vtk3d.draw_depths(pl, g, 2.0, depths, MapStyle(), exaggeration=3.0)),
             ("readings", lambda pl: vtk3d.draw_readings(pl, sv, MapStyle(), exaggeration=10.0)),
             ("model", lambda pl: vtk3d.draw_volume(pl, vol, MapStyle(), cutoff=0.025)))
    for name, draw in views:
        pl = pv.Plotter(off_screen=True, window_size=(400, 300))
        try:
            scene = draw(pl)
            vtk3d.set_camera(pl, "oblique", scene.fit_points, scene.reserve_bottom)
            img = pl.screenshot(return_img=True)
            w, h = pl.renderer.GetSize()
            vtk3d.pick(pl.renderer, scene, w // 2, h // 2)
        finally:
            pl.close()
        if float(img.std()) < 5:
            raise RuntimeError(f"the {name} view came out empty")


def main(argv: list[str] | None = None) -> int:
    # Windows consoles/pipes may use a legacy code page (cp1252) that cannot encode
    # symbols such as '≥' or 'µ': replace them rather than crash.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    from magsurvey.core.errors import MagSurveyError

    try:
        rv = args.func(args)
    except MagSurveyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return int(rv or 0)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
