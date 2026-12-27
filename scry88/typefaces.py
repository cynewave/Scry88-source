"""Portable font choices. Only Fontconfig supplies paths to the renderer."""

import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from . import styles


def valid(choice):
    return (isinstance(choice, dict) and set(choice) == {"family", "style"}
            and all(isinstance(s, str) and 0 < len(s) <= 128 and s.isprintable()
                    and s.strip() == s and not any(c in s for c in "/\\|")
                    and s not in (".", "..") for s in choice.values()))


@lru_cache(maxsize=1)
def catalog():
    fmt = "%{family[0]}|%{style[0]}|%{spacing}|%{index}|%{file}\\n"
    try:
        data = subprocess.run(["/usr/bin/fc-list", ":outline=true", "-f", fmt], timeout=4, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    for line in sorted(data.decode("utf8", "replace").splitlines()):
        parts = line.split("|", 4)
        if len(parts) != 5:
            continue
        family, style, spacing, index, path = parts
        if (not valid(dict(family=family, style=style)) or not path.startswith("/")
                or Path(path).suffix.lower() not in (".ttf", ".otf", ".ttc", ".otc")
                or not index.isdecimal() or len(index) > 9):
            continue
        found.setdefault(family, {}).setdefault(style, (path, int(index), spacing in ("100", "110")))
    return found


def options(family, mono=False):
    return [name for name, entry in catalog().get(family, {}).items() if not mono or entry[2]]


def preferred(names):
    return next((s for s in ("Regular", "Book", "Normal", "Medium") if s in names), names[0])


def inherit(widget, doc):
    if "typeface" in widget or "typeface" not in doc:
        return widget
    return dict(widget, typeface=doc["typeface"])


def key(widget):
    choice = widget.get("typeface")
    if choice:
        return choice["family"], choice["style"], widget["source"] == "terminal"
    return None


@lru_cache(maxsize=128)
def resolve(selection, bold=False):
    family, style, mono = selection
    names = options(family, mono)
    if not names:
        return None
    if style not in names:
        style = preferred(names)
    if bold:
        italic = any(word in style.lower() for word in ("italic", "oblique"))
        style = next((n for n in names if n.lower() in
                      (("bold italic", "bold oblique") if italic else ("bold",))), style)
    return catalog()[family][style][:2]


@lru_cache(maxsize=128)
def font(size, face="Sans", weight="bold"):
    if isinstance(face, tuple):
        entry = resolve(face, weight == "emphasis")
        if entry:
            try:
                return ImageFont.truetype(entry[0], size, index=entry[1])
            except (OSError, ValueError, OverflowError):
                pass
        face, weight = ("Mono" if face[2] else "Sans"), ("bold" if weight == "emphasis" else "regular")
    suffix = "-Bold" if weight == "bold" else ""
    return ImageFont.truetype(styles.FONTS[face] + suffix + ".ttf", size)
