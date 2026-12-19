"""Print the GitHub release notes of a version: how to download it, then its CHANGELOG section.

Usage: python packaging/release_notes.py <version>
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(version: str) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # the changelog has symbols a Windows console code page lacks
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    if not m:
        print(f"CHANGELOG.md has no section for {version}", file=sys.stderr)
        return 1
    print(f"""\
This is an **alpha** release: the methods are tested and validated (see
[docs/VALIDATION.md](https://github.com/farahanwealth/magnetic-survey-toolkit/blob/v{version}/docs/VALIDATION.md)), but check results before relying on them,
and please report problems in the issue tracker.

## Download

- **Windows 10/11, 64-bit:** `magsurvey-{version}-windows-x64.zip`. Unzip the whole folder and
  double-click `magsurvey-gui.exe`; `README_FIRST.txt` inside explains the rest. The program is not
  code-signed, so Windows SmartScreen may warn: click *More info*, then *Run anyway*. The `.sha256`
  file gives the zip's checksum (`certutil -hashfile <zip> SHA256`). `magsurvey.exe selftest`
  checks the installation.
- **Python 3.10 or later, any system:** `pip install "magsurvey-{version}-py3-none-any.whl[gui,geo,viz3d]"`,
  or install from source as the README describes.

## Changes
""")
    print(m.group(1).strip())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
