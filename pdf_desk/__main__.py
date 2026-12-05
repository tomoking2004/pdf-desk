"""Start PDF Desk: `python -m pdf_desk`, or this file run as a script (the exe does so)."""

import sys
from pathlib import Path

sys.dont_write_bytecode = True  # Running from source leaves no __pycache__ for the modules imported from here on.
if not __package__:  # Run as a script: the package is found from the folder above it.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pdf_desk.app import main  # noqa: E402

if __name__ == "__main__":
    main()
