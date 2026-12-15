# PYTHON_ARGCOMPLETE_OK
"""Run the command-line interface with `python -m taskli.cli`."""

import sys

from .app import main

if __name__ == "__main__":
    sys.exit(main())
