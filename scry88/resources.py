"""How much work the panel may cause: a mode chosen on this computer, and easing off when busy."""

import json
import re
from dataclasses import dataclass, replace

from . import devices


@dataclass(frozen=True)
class Mode:
    fps: int
    # Between sensor readings
    seconds: float
    # Decoded size of moving pictures, compared with what the panel can show
    detail: float


# Balanced is what Scry88 always did. The figures in docs/VALIDATION.md led to these.
MODES = {
    "eco": Mode(8, 2, 0.67),
    "balanced": Mode(12, 1, 1),
    "performance": Mode(24, 0.5, 1),
}
DEFAULTS = {"mode": "balanced", "ease": True, "still": False}
FLOOR = 4
WINDOW = 10  # Seconds of overload before easing off
CALM = 45  # Seconds of spare time before going back up


def path():
    return devices.config() / "scry88/resources.json"


def check(data):
    if not (
        isinstance(data, dict)
        and set(data) == set(DEFAULTS)
        and data["mode"] in MODES
        and type(data["ease"]) is bool
        and type(data["still"]) is bool
    ):
        raise ValueError("Invalid resource settings")
    return data


def load():
    """The saved choice. A damaged file only means the usual mode."""
    try:
        with path().open("rb") as f:
            return check({**DEFAULTS, **json.loads(f.read(4096))})
    except (OSError, ValueError, TypeError, RecursionError):
        return dict(DEFAULTS)


def change(**choices):
    data = check(load() | choices)
    devices.save(path(), json.dumps(data))
    return data


def still():
    """Whether to leave out movement: chosen here, or animations are off in KDE or GTK."""
    if load()["still"]:
        return True
    for name, pattern in (
        ("kdeglobals", r"^AnimationDurationFactor=0(?:\.0*)?$"),
        ("gtk-4.0/settings.ini", r"^gtk-enable-animations=(?:0|false)$"),
        ("gtk-3.0/settings.ini", r"^gtk-enable-animations=(?:0|false)$"),
    ):
        try:
            with (devices.config() / name).open(errors="replace") as f:
                if re.search(pattern, f.read(256 << 10), re.M):
                    return True
        except OSError:
            continue
    return False


# What this program follows. Only the panel program and the simulator change it.
mode = MODES["balanced"]


def use(name, displays=1):
    """Several displays together never decode more pictures than one in Performance mode."""
    global mode
    chosen = MODES[name]
    most = max(FLOOR, MODES["performance"].fps // displays)
    if chosen.fps > most:
        chosen = replace(chosen, fps=most)
    changed = mode != chosen
    mode = chosen
    return changed


class Governor:
    """Lower the picture rate step by step while drawing cannot keep up, and raise it later.

    It never touches privacy, power or alerts: those run on every turn of the loop,
    which gets slower here only for moving pictures and never below FLOOR a second."""

    def __init__(self, ease=True):
        self.ease = ease
        self.fps = mode.fps
        self.clear(None)

    def clear(self, now):
        self.began = now
        self.busy = self.turns = 0
        self.spent = 0.0

    @property
    def interval(self):
        return 1 / self.fps

    def feed(self, spent, now):
        """Take the work of one moving picture. Return True if the rate changed."""
        if not self.ease:
            return False
        if self.began is None or now - self.began > 2 * CALM:
            self.clear(now)
        self.turns += 1
        self.spent += spent
        self.busy += spent > self.interval
        time = now - self.began
        if time < WINDOW:
            return False
        if self.busy > self.turns / 5:
            lower = max(FLOOR, self.fps * 3 // 4)
            changed = lower != self.fps
            self.fps = lower
            self.clear(now)
            return changed
        if self.fps < mode.fps and time >= CALM:
            higher = min(mode.fps, self.fps * 4 // 3 + 1)
            # Only if the work would fit with room to spare.
            changed = self.spent / self.turns < 0.6 / higher
            if changed:
                self.fps = higher
            self.clear(now)
            return changed
        if self.fps == mode.fps:
            self.clear(now)
        return False
