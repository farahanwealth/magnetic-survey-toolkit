# PyInstaller specification of the Windows application. Build it with
#     python packaging/build.py
# which also adds the licences and the read-me, runs the self-test on the result
# and makes the zip.
#
# Two programs share one folder: magsurvey-gui.exe (the desktop application, no
# console window) and magsurvey.exe (the command line, including `selftest`).
# It is a folder, not a single file: Qt and PySide6 stay separate, replaceable
# libraries, as the LGPL requires, and the application starts faster.

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent  # noqa: F821 - SPECPATH is defined by PyInstaller
PKG = ROOT / "packaging"

# Operations register themselves when their modules are imported; collect them all.
hidden = collect_submodules("magsurvey") + [
    # matplotlib picks these at run time by name, so the analysis cannot see them
    "matplotlib.backends.backend_qtagg",
    "matplotlib.backends.backend_agg",
    "matplotlib.backends.backend_pdf",
    "matplotlib.backends.backend_svg",
]
datas = collect_data_files("magsurvey", includes=["corrections/data/*"])
# GDAL comes with rasterio and pyogrio, each with its own GDAL and PROJ data files
# (gdal_data, proj_data), which GDAL must find at run time.
for _pkg in ("rasterio", "pyogrio"):
    hidden += collect_submodules(_pkg)
    datas += collect_data_files(_pkg)
# The GPU 3D view: PyVista and its Qt widget. PyVista loads VTK classes lazily, by
# name, and its type hints import `vtkmodules.all`, so PyInstaller would bundle all of
# VTK (156 modules, about 250 MB). VTK_USED are the modules the 3D view loaded while
# every view, contours, spheres, labels, colour bars, picking and export were
# exercised (packaging/vtk_modules.py lists them again after an upgrade), plus a few
# light ones as a margin; the others are left out.
VTK_USED = {
    "vtkChartsCore", "vtkCommonColor", "vtkCommonCore", "vtkCommonDataModel", "vtkCommonExecutionModel",
    "vtkCommonMath", "vtkCommonMisc", "vtkCommonSystem", "vtkCommonTransforms", "vtkFiltersCore",
    "vtkFiltersGeneral", "vtkFiltersGeometry", "vtkFiltersPython", "vtkFiltersSources", "vtkIOCore", "vtkIOImage",
    "vtkImagingCore", "vtkImagingMath", "vtkImagingSources", "vtkInteractionStyle", "vtkInteractionWidgets",
    "vtkParallelCore", "vtkPythonContext2D", "vtkRenderingAnnotation", "vtkRenderingContext2D",
    "vtkRenderingContextOpenGL2", "vtkRenderingCore", "vtkRenderingFreeType", "vtkRenderingHyperTreeGrid",
    "vtkRenderingLabel", "vtkRenderingMatplotlib", "vtkRenderingOpenGL2", "vtkRenderingUI", "vtkRenderingVolume",
    "vtkRenderingVolumeOpenGL2", "vtkViewsContext2D", "vtkViewsCore",
    # margin: light modules that other PyVista filters may load
    "vtkCommonComputationalGeometry", "vtkFiltersExtraction", "vtkFiltersModeling", "vtkFiltersHybrid",
    "vtkFiltersTexture", "vtkFiltersPoints", "vtkFiltersStatistics", "vtkFiltersHyperTree", "vtkImagingGeneral",
    "vtkImagingColor", "vtkImagingHybrid", "vtkIOLegacy", "vtkIOXML", "vtkIOXMLParser", "vtkCommonPython",
}
import vtkmodules  # noqa: E402

_vtk_dir = Path(vtkmodules.__file__).parent
_vtk_all = {f.name.split(".")[0] for f in _vtk_dir.glob("vtk*.pyd")}
hidden += ["pyvistaqt", "vtkmodules.qt.QVTKRenderWindowInteractor"] + [f"vtkmodules.{m}" for m in sorted(VTK_USED)
                                                                       if m in _vtk_all]
vtk_excludes = [f"vtkmodules.{m}" for m in sorted(_vtk_all - VTK_USED)] + ["vtkmodules.all", "vtk"]
# Development tools and test oracles are not part of the application.
excludes = ["pytest", "_pytest", "harmonica", "ppigrf", "xrft", "xarray", "numba", "llvmlite", "IPython",
            "jupyter", "notebook", "tkinter", "PyQt5", "PyQt6", "PySide2", "ruff", "PyInstaller",
            # optional back ends that SciPy and pandas can use but the toolkit does not
            "dask", "distributed", "torch", "jax", "tensorflow", "cupy",
            # PyVista's notebook and web back ends
            "trame", "trame_vtk", "trame_vuetify", "trame_client", "trame_server", "ipywidgets", "jupyter_server_proxy",
            "nest_asyncio"] + vtk_excludes


def analysis(script):
    return Analysis(  # noqa: F821 - provided by PyInstaller
        [str(PKG / script)], pathex=[str(ROOT / "src")], hiddenimports=hidden, datas=datas,
        excludes=excludes, noarchive=False)


def program(a, name, console):
    pyz = PYZ(a.pure)  # noqa: F821
    return EXE(  # noqa: F821
        pyz, a.scripts, [], exclude_binaries=True, name=name, console=console, icon=str(PKG / "magsurvey.ico"),
        upx=False)  # UPX would compress the Qt libraries and is often flagged by antivirus software


gui = analysis("gui_entry.py")
cli = analysis("cli_entry.py")
coll = COLLECT(  # noqa: F821
    program(gui, "magsurvey-gui", console=False), gui.binaries, gui.datas,
    program(cli, "magsurvey", console=True), cli.binaries, cli.datas,
    upx=False, name="magsurvey")
