"""Entry point of the packaged command-line program (magsurvey.exe)."""

import multiprocessing
import sys

from magsurvey.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
