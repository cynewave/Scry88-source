#!/usr/bin/python3 -I
"""Stable entry point for isolated Python subprocesses and login launchers."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from scry88.__main__ import main

    sys.exit(main())
