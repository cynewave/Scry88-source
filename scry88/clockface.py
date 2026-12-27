"""Local clock preferences, independent of the security policy and shared themes."""

import json
import re
from math import cos, pi, sin

from PIL import Image, ImageDraw

from . import devices, typefaces

NAMES = ("Minimalist", "Digital", "Analog", "Luxury watch", "Custom font")
DEFAULT = dict(mode=NAMES[0], scale=100, dim=27, accent="#7fdcd2", digits="#fbf8ee", face=None)


def path():
    return devices.config() / "scry88/clock-face.json"


def check(data):
    if not (isinstance(data, dict) and data.keys() == DEFAULT.keys()
            and data["mode"] in NAMES
            and type(data["scale"]) is int and 50 <= data["scale"] <= 100
            and type(data["dim"]) is int and 0 <= data["dim"] <= 100
            and (data["face"] is None or typefaces.valid(data["face"]))):
        raise ValueError("Invalid clock preferences")
    for key in ("accent", "digits"):
        if not isinstance(data[key], str) or not re.fullmatch("#[0-9a-fA-F]{6}", data[key]):
            raise ValueError("Invalid clock color")
    return data


def load():
    try:
        with path().open("rb") as f:
            return check(json.loads(f.read(8192)))
    except (ValueError, TypeError, OSError, RecursionError):
        return dict(DEFAULT)


def save(data):
    devices.save(path(), json.dumps(check(data)))


def dial(mask, ink, area, shown, settings):
    """Minute resolution, driven by the same sample as the digital readout."""
    x, y, width, height = area
    wide = width > height
    diameter = int(min(width, height) * 0.79 * settings["scale"] / 100)
    diameter = min(diameter, int(max(width, height) * .45))
    span = min(max(width, height) // 2, diameter + 96)
    if wide:
        pos = (x + (span - diameter) // 2, y + (height - diameter) // 2)
        other = x + span, y, width - span, height
    else:
        # Keep the hands near the text even on a very tall panel.
        gap = min(48, height // 16)
        start = y + max(0, (height - diameter - gap - width // 2) // 2)
        pos = (x + (width - diameter) // 2, start)
        other = x, start + diameter + gap, width, min(width // 2, y + height - start - diameter - gap)
    r = diameter
    disk = Image.new("L", (2*r, 2*r))
    d = ImageDraw.Draw(disk)
    def point(turn, radius):
        angle = turn * pi * 2
        return round(r + sin(angle)*radius*r), round(r - cos(angle)*radius*r)

    fancy = settings["mode"] == "Luxury watch"
    if fancy:
        for inset in (3, 12):
            d.ellipse((inset, inset, 2*r-inset, 2*r-inset), outline=215, width=3)
    for i in range(60):
        major = i % 5 == 0
        d.line((point(i/60, .93), point(i/60, .77 if major else .87)),
               255 if major else 150, max(2, r // (35 if major else 120)))
    try:
        hours, minutes = map(int, shown.split(":"))
    except ValueError:
        pass
    else:
        for turn, length, thickness in (((hours + minutes/60)/12, .51, .055), (minutes/60, .74, .029)):
            d.line((point(turn, -.09), point(turn, length)), 255, max(2, round(r*thickness)))
        d.ellipse((r*.94, r*.94, r*1.06, r*1.06), fill=255)
    mask.paste(disk.resize((r, r), Image.Resampling.LANCZOS), pos)
    ink.paste(settings["accent"], (*pos, pos[0]+r, pos[1]+r))
    return other
