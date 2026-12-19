"""Build the Windows application and its zip.

Usage:  python packaging/build.py [--skip-selftest]

Steps:
1. PyInstaller builds dist/magsurvey/ from packaging/magsurvey.spec.
2. The licence, the third-party licences, the read-me and the documentation
   (docs/, for reading offline) are added.
3. The self-test runs on the BUILT program (magsurvey.exe selftest), so a
   library the analysis missed is caught before anything is published.
4. dist/magsurvey-<version>-windows-x64.zip is written, with its SHA-256 in a
   .sha256 file next to it.

Needs the application's dependencies and PyInstaller:
    pip install -e ".[gui,geo]" pyinstaller
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "packaging"
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT / "src"))
from magsurvey._version import __version__  # noqa: E402


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def main() -> int:
    app = DIST / "magsurvey"
    if app.exists():
        shutil.rmtree(app)
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", DIST,
         "--workpath", ROOT / "build" / "pyinstaller", PKG / "magsurvey.spec"])
    shutil.copy2(ROOT / "LICENSE", app / "LICENSE.txt")
    shutil.copy2(PKG / "README_FIRST.txt", app / "README_FIRST.txt")
    shutil.copytree(PKG / "licenses", app / "licenses", dirs_exist_ok=True)  # LGPL v3 and GPL v3 (Qt, PySide6)
    run([sys.executable, PKG / "collect_licenses.py", app / "THIRD_PARTY_LICENSES.txt"])
    shutil.copytree(ROOT / "docs", app / "docs", dirs_exist_ok=True)  # the user guide, theory notes, validation

    if "--skip-selftest" not in sys.argv:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        with tempfile.TemporaryDirectory() as tmp:  # the test must not touch the builder's preferences
            env["MAGSURVEY_SETTINGS"] = str(Path(tmp) / "settings.ini")
            run([app / "magsurvey.exe", "--version"], env=env)
            run([app / "magsurvey.exe", "selftest"], env=env)

    zpath = DIST / f"magsurvey-{__version__}-windows-x64.zip"
    zpath.unlink(missing_ok=True)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(app.rglob("*")):
            if f.is_file():
                z.write(f, Path(f"magsurvey-{__version__}") / f.relative_to(app))
    digest = hashlib.sha256(zpath.read_bytes()).hexdigest()
    (DIST / f"{zpath.name}.sha256").write_text(f"{digest}  {zpath.name}\n", newline="\n")
    size = sum(f.stat().st_size for f in app.rglob("*") if f.is_file())
    print(f"{zpath.name}: {zpath.stat().st_size / 1e6:.0f} MB zipped, {size / 1e6:.0f} MB unzipped; SHA-256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
