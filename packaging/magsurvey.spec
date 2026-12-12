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
# Development tools and test oracles are not part of the application.
excludes = ["pytest", "_pytest", "harmonica", "ppigrf", "xrft", "xarray", "numba", "llvmlite", "IPython",
            "jupyter", "notebook", "tkinter", "PyQt5", "PyQt6", "PySide2", "ruff", "PyInstaller",
            # optional back ends that SciPy and pandas can use but the toolkit does not
            "dask", "distributed", "torch", "jax", "tensorflow", "cupy"]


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
