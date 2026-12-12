"""Fail unless the pushed tag (GITHUB_REF_NAME) is 'v' + the package version.

Runs before anything is installed, so it reads src/magsurvey/_version.py
directly instead of importing the package (whose __init__ needs NumPy and the rest).
"""

import os
import runpy
import sys
from pathlib import Path

version = runpy.run_path(str(Path(__file__).resolve().parent.parent / "src" / "magsurvey" / "_version.py"))["__version__"]
tag = os.environ.get("GITHUB_REF_NAME", "")
print(f"tag {tag}, version {version}")
sys.exit(0 if tag == f"v{version}" else f"The tag {tag} does not match the version {version}.")
