"""Scry88 display designer and renderer."""

__version__ = "1.0.1"
# Filled in by packaging/build.py. Empty when run from the source folder.
REVISION = ""


def version():
    return f"{__version__} · {'build ' + REVISION if REVISION else 'source copy'}"
