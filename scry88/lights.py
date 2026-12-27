"""Follow the computer's lights: recolor the panel with the spectrum they are showing.

The lights program and the panel share a settings file and the system's monotonic clock.
Both work out the same color from those, so nothing is sent between them."""

import colorsys
import json
import math
import os
import time
from functools import lru_cache
from pathlib import Path

from . import devices, resources

STEP = 0.25  # Seconds between color changes
CHECK = 2  # Seconds between looks at the settings
LIMITS = {
    "hue_start": (0, 720),
    "hue_end": (0, 720),
    "cycle_seconds": (2, 3600),
    "wave_spread": (0, 10),
}


def path():
    return devices.config() / "scry88/lights.json"


def read(file):
    with Path(file).open("rb") as f:
        data = json.loads(f.read(4096))
    if not isinstance(data, dict):
        raise ValueError("Expected settings")
    return data


def load():
    """The spectrum to follow, or None. Off unless this computer has chosen a file."""
    try:
        chosen = read(path())
        if chosen.get("follow") is not True or not isinstance(chosen.get("settings"), str):
            return None
        data = read(os.path.expanduser(chosen["settings"]))
        found = {k: data[k] for k in LIMITS}
        for k, v in found.items():
            low, high = LIMITS[k]
            if type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high:
                return None
        return found
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def hue(spectrum, now, place=0):
    """Degrees. Goes to the end and back, so the colors left out are never crossed."""
    phase = (now / spectrum["cycle_seconds"] + place * spectrum["wave_spread"]) % 1
    along = 2 * phase if phase < 0.5 else 2 - 2 * phase
    return spectrum["hue_start"] + (spectrum["hue_end"] - spectrum["hue_start"]) * along


@lru_cache(maxsize=512)
def shades(degrees):
    """Widget colors for a hue. Dark hues are lightened, so labels stay readable."""
    pure = colorsys.hsv_to_rgb(degrees % 360 / 360, 1, 1)
    bright = 0.2126 * pure[0] + 0.7152 * pure[1] + 0.0722 * pure[2]
    white = max(0.15, (0.5 - bright) / (1 - bright))
    accent = [v + (1 - v) * white for v in pure]

    def text(rgb):
        return "#" + "".join(f"{round(255 * v):02x}" for v in rgb)

    return {
        "accent": text(accent),
        "outline": text(accent),
        "fill": text([0.05 + 0.13 * v for v in accent]),
        "end": text([0.08 + 0.27 * v for v in accent]),
        "track": text([0.12 + 0.36 * v for v in accent]),
    }


def recolor(w, spectrum, now, height):
    """A copy of a widget in the color its place on the panel has now."""
    colors = shades(round(hue(spectrum, now, (w["y"] + w["height"] / 2) / height)))
    new = {**w, "accent": colors["accent"]}
    if w.get("style"):
        new["style"] = {**w["style"], **{k: v for k, v in colors.items() if k in w["style"]}}
    return new


class Follower:
    """The settings, looked at now and then, and when to change color."""

    def __init__(self):
        self.spectrum = None
        self.checked = self.changed = -math.inf

    def poll(self, now):
        if now - self.checked >= CHECK:
            self.checked = now
            self.spectrum = None if resources.still() else load()
        return self.spectrum

    def due(self, now):
        """True if the page needs new colors, also once after following ends."""
        before = self.spectrum
        if self.poll(now) is None:
            return before is not None
        if now - self.changed < STEP - 0.02:
            return False
        self.changed = now
        return True

    def paint(self, w, height):
        return w if self.spectrum is None else recolor(w, self.spectrum, time.monotonic(), height)
