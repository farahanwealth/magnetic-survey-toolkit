"""Write the licences of the third-party packages bundled in the application.

Usage: python packaging/collect_licenses.py <output file>

Every distribution installed in the build environment (a superset of what is
bundled) is listed with its version and licence, followed by the licence files
its package metadata ships. Nothing is typed by hand, so the list matches the
packages actually built into the application.
"""

import sys
from importlib import metadata
from pathlib import Path

SKIP = {"magsurvey", "pip", "setuptools", "wheel"}
HEADER = """\
Third-party software in the Magnetic Survey Toolkit (magsurvey) Windows application
==================================================================================

magsurvey itself is under the BSD 3-Clause licence (LICENSE). The application also
contains the software listed below, each under its own licence.

Qt and PySide6 are used under the GNU Lesser General Public License v3. They are
shipped as separate libraries (the Qt*.dll files and the PySide6 folder inside
_internal), which you may replace with compatible versions. The texts of the LGPL v3
and of the GPL v3 it builds on are in the licenses folder. Qt's source code is at
https://code.qt.io and PySide6's at https://code.qt.io/cgit/pyside/pyside-setup.git.

The application was built with PyInstaller. Its bootloader is under the GNU GPL v2
with an exception that allows it to be distributed with programs under any licence.

The rest of this file is generated from the package metadata of the build
environment.
"""


def license_of(dist: metadata.Distribution) -> str:
    md = dist.metadata
    expr = md.get("License-Expression")
    if expr:
        return expr
    classifiers = [c.split(" :: ")[-1] for c in md.get_all("Classifier") or [] if c.startswith("License ::")]
    if classifiers:
        return "; ".join(classifiers)
    text = (md.get("License") or "").strip()
    return text.splitlines()[0][:120] if text else "see the licence files below"


def license_files(dist: metadata.Distribution) -> list[tuple[str, str]]:
    out = []
    for f in dist.files or []:
        name = f.name.upper()
        in_licenses_dir = ".dist-info/licenses/" in str(f).replace("\\", "/")  # e.g. PySide6's LGPL-3.0-only.txt
        if in_licenses_dir or any(k in name for k in ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")):
            try:
                out.append((str(f), Path(f.locate()).read_text(encoding="utf-8", errors="replace")))
            except OSError:
                pass
    return out


def main(dest: str) -> None:
    dists = {}
    for d in metadata.distributions():
        name = (d.metadata.get("Name") or "").strip()
        if name and name.lower() not in SKIP:
            dists[name.lower()] = d
    parts = [HEADER, "", "Packages", "--------", ""]
    for key in sorted(dists):
        d = dists[key]
        parts.append(f"{d.metadata['Name']} {d.version}: {license_of(d)}")
    for key in sorted(dists):
        d = dists[key]
        for path, text in license_files(d):
            parts += ["", "=" * 78, f"{d.metadata['Name']} {d.version}: {path}", "=" * 78, "", text.strip()]
    Path(dest).write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"{dest}: {len(dists)} packages")


if __name__ == "__main__":
    main(sys.argv[1])
