"""Entry point of the packaged desktop application (magsurvey-gui.exe)."""

import multiprocessing
import sys

from magsurvey.gui.app import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
