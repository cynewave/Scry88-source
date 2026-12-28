"""What the panel may show while private, and gentle use of its screen.

The choices belong to this computer. A dashboard or theme can only ask for more
privacy, with private: true on a widget, never for less."""

import json
import threading
from copy import deepcopy

from PIL import Image

from . import clockface, devices, lock, orient, render, styles, theme

SHOW = ("widgets", "clock", "off")  # From the most to the least shown
LOCK_SHOW = ("rules", *SHOW)
DEFAULTS = {
    "now": False,
    "locked": False,
    "show": "widgets",
    "lock_show": None,  # While locked. None is the same as show, and is not written
    "backdrop": False,  # The wallpaper behind the clock. Written only when it is on
    "terminal": False,  # A shared terminal may stay while locked. Written only when it is on
    "awake": False,  # Stay on when the monitors turn off. Written only when it is on
    "media": False,
    "ceiling": 100,
    "shift": False,
    "dim": None,
}
# For a file that cannot be read. It may have asked for privacy.
STRICT = DEFAULTS | {"now": True, "show": "clock"}
SHIFT = 4
SHIFT_SECONDS = 120


def path():
    return devices.config() / "scry88/privacy.json"


def check(data):
    dim = data["dim"] if isinstance(data, dict) and set(data) | {"lock_show", "backdrop", "terminal", "awake"} == set(DEFAULTS) else 0
    if not (
        (
            dim is None
            or isinstance(dim, dict)
            and set(dim) == {"minutes", "level"}
            and type(dim["minutes"]) is int
            and 1 <= dim["minutes"] <= 1440
            and type(dim["level"]) is int
            and 1 <= dim["level"] <= 100
        )
        and all(type(data[k]) is bool for k in ("now", "locked", "media", "shift"))
        and data["show"] in SHOW
        and data.get("lock_show") in (None, *LOCK_SHOW)
        and all(type(data.get(k, False)) is bool for k in ("backdrop", "terminal", "awake"))
        and type(data["ceiling"]) is int
        and 10 <= data["ceiling"] <= 100
    ):
        raise ValueError("Invalid privacy settings")
    return data


def load():
    """The saved choices, or STRICT when they exist but cannot be read."""
    try:
        with path().open("rb") as f:
            policy = DEFAULTS | check(json.loads(f.read(4096)))
        if policy["locked"] and not policy["lock_show"]:
            policy["lock_show"] = policy["show"]
        return policy
    except FileNotFoundError:
        return dict(DEFAULTS)
    except (OSError, ValueError, RecursionError):
        return dict(STRICT)


def save(policy):
    policy = dict(check(policy))
    if not policy["locked"] or policy.get("lock_show") in (None, policy["show"]):
        policy.pop("lock_show", None)  # Versions without this choice can still read the file
    for key in ("backdrop", "terminal", "awake"):
        if not policy.get(key):
            policy.pop(key, None)
    devices.save(path(), json.dumps(policy))


def change(**choices):
    policy = load() | choices
    save(policy)
    return policy


def private(w, media):
    """Terminals always, pictures, videos and music unless allowed, and whatever is marked."""
    source = w["source"]
    return (
        source in ("terminal", *styles.PERSONAL)
        or source.startswith("data.")
        or w.get("private", False)
        or source in (*styles.MEDIA, *styles.MUSIC)
        and not media
    )


def terminal_stays(policy):
    """True if a terminal can be seen while the computer is locked."""
    off = policy["locked"] and (policy["lock_show"] or policy["show"]) == "off"
    return policy["terminal"] and not policy["now"] and not off


def beside(w, size):
    """Place a terminal and the clock's text side by side along the panel. Return both boxes."""
    long = 0 if size[0] > size[1] else 1
    start, length, whole = w["xy"[long]], w[("width", "height")[long]], size[long]
    least = (640, 480)[long]
    if max(start, whole - start - length) < least * 3 // 4:
        # Too little room on either side, so the terminal moves to the end.
        length = min(length, whole - least)
        start = whole - length
    before, after = start, whole - start - length
    area = [0, 0, *size]
    area[long], area[2 + long] = (0, before) if before >= after else (whole - after, after)
    return {"xy"[long]: start, ("width", "height")[long]: length}, tuple(area)


def layout(rotation, shell=None, seen=1):
    """Date and time only, or with a terminal the user allows."""
    width, height = (1920, 480) if orient.landscape(rotation) else (480, 1920)
    doc = dict(
        version=1, rotation=rotation, background="#050a14",
        widgets=[render.PrivacyClock(
            source="datetime", label="", x=0, y=0, width=width, height=height,
            accent="#7fdcd2", opacity=1, background_opacity=0,
        )],
    )
    if seen != 1:
        doc["wallpaper_opacity"] = seen
    doc["widgets"][0].settings = clockface.load()
    if shell:
        place, doc["widgets"][0].area = beside(shell, (width, height))
        doc["widgets"].append({k: v for k, v in shell.items() if k not in ("paper", "paper_crop", "group", "linked", "uses")} | place)
    theme.validate(doc)
    return doc


def terminals(doc, policy):
    """The dashboard's terminals, if they may be shown. Their own lock rules no longer count."""
    if not policy["terminal"]:
        return []
    return [
        {k: v for k, v in render.inherit(w, doc).items() if k not in ("private", "visible")}
        for w in doc["widgets"] if w["source"] == "terminal" and not w.get("hidden")
    ]


def view(doc, policy):
    """The dashboard that may be shown while private. Call before opening anything."""
    if policy["show"] == "rules":
        result = deepcopy(doc)
        allowed = []
        for w in result["widgets"]:
            shell = w["source"] == "terminal" and policy["terminal"]
            if private(w, True) and not shell:
                continue
            condition = w.get("visible", {})
            if shell:
                condition = {}
                w.pop("visible", None)
            if condition.get("when") == "locked":
                if condition.get("invert"):
                    continue
                del w["visible"]  # The lock watcher already confirmed this condition.
            allowed.append(w)
        result["widgets"] = allowed
        return result
    if policy["show"] == "widgets":
        doc = deepcopy(doc)
        doc["widgets"] = [
            w for w in doc["widgets"]
            if not private(w, policy["media"]) or w["source"] == "terminal" and policy["terminal"]
        ]
        if not policy["media"]:
            for w in doc["widgets"]:
                w.pop("paper", None)
                w.pop("paper_crop", None)
        for w in doc["widgets"]:
            if w["source"] == "terminal":
                w.pop("visible", None)
        # A terminal alone may have nothing to show, so it gets the clock for company.
        if any(not w.get("hidden") and w["source"] != "terminal" for w in doc["widgets"]):
            return doc
    return layout(doc["rotation"], next(iter(terminals(doc, policy)), None), doc.get("wallpaper_opacity", 1))


def wallpaper(policy):
    if policy["show"] == "clock":
        return policy["backdrop"]
    return policy["show"] == "rules" or (policy["show"] == "widgets" and policy["media"])


def banner(shown):
    """Only that something is critical. Names and readings may be private."""
    if shown and shown[0] == "critical":
        return "critical", "Critical alert", "Details are hidden", 0
    return None


class Keeper:
    """Follows the settings file and, if asked to, the screen lock."""

    always = False  # For a display that never shows private content

    def __init__(self, watcher=lock.Lock):
        self.watcher = watcher
        self.lock = None
        self.stamp = None
        self.face_stamp = None
        self.next = 0
        self.policy = dict(DEFAULTS)
        self.read()

    def read(self):
        try:
            self.face_stamp = clockface.path().stat().st_mtime_ns
        except OSError:
            self.face_stamp = None
        try:
            info = path().stat()
            stamp = info.st_mtime_ns, info.st_ino, info.st_size
        except FileNotFoundError:
            stamp = ()
        except OSError:
            stamp = None
        if stamp is None or stamp != self.stamp:
            self.stamp = stamp
            self.policy = load()
        if self.policy["locked"] and not self.lock:
            self.lock = self.watcher().begin()
            # Normally a few milliseconds. Until then the answer is "private".
            pause = threading.Event()
            for _ in range(75):
                if self.lock.ready:
                    break
                pause.wait(0.02)
        elif not self.policy["locked"] and self.lock:
            self.close()

    def poll(self, now):
        if now >= self.next:
            self.next = now + 0.5
            self.read()

    def look(self):
        """Why the panel is private, and the choices that apply. From one answer, so they agree."""
        reason, shows, sure = "", [], True
        if self.lock:
            answer = self.lock.state()
            # Only a clear "unlocked" shows private content.
            if answer is not False:
                reason = "locked" if answer else "unknown"
                sure = answer is True
                choice = self.policy["lock_show"] or self.policy["show"]
                shows.append("clock" if answer is None and choice == "rules" else choice)
        if self.policy["now"] or self.always:
            reason = "chosen"
            shows.append(self.policy["show"])
        if not shows:
            return "", self.policy
        return reason, self.policy | {
            "show": max(shows, key=LOCK_SHOW.index),
            "backdrop": self.policy["backdrop"] and sure,
            # Only for a lock that is certain, never when the user hides things by hand.
            "terminal": self.policy["terminal"] and reason == "locked",
        }

    def state(self):
        """Why the panel is private: "chosen", "locked", "unknown", or "" if it is not."""
        return self.look()[0]

    @property
    def conditions(self):
        dim = self.policy["dim"]
        return [{"when": "idle", "minutes": dim["minutes"]}] if dim else []

    def level(self, level, inputs, now):
        """Apply the brightness ceiling and dimming. Neither ever turns the screen on."""
        top = self.policy["ceiling"]
        for c in self.conditions:
            if inputs.read(c, {}, now):
                top = min(top, self.policy["dim"]["level"])
        if top < 100:
            level = top if level is None else min(level, top)
        return level

    def close(self):
        if self.lock:
            self.lock.end()
            self.lock = None


def room(widgets, size):
    """How far left, up, right and down the picture can move without cutting text."""
    left, top, right, bottom = SHIFT, SHIFT, SHIFT, SHIFT
    for w in widgets:
        if w["source"] in styles.MEDIA:
            continue
        x, y, width, height = render.content_box(w, styles.DEFAULTS | w.get("style", {}))
        x, y = w["x"] + x, w["y"] + y
        left, top = min(left, x), min(top, y)
        right, bottom = min(right, size[0] - x - width), min(bottom, size[1] - y - height)
    return tuple(max(0, int(n)) for n in (left, top, right, bottom))


def offset(widgets, size, now):
    """A slow walk around the original position."""
    left, top, right, bottom = room(widgets, size)
    steps = (
        (0, 0), (right, 0), (right, bottom), (0, bottom), (-left, bottom),
        (-left, 0), (-left, -top), (0, -top), (right, -top),
    )
    return steps[int(now // SHIFT_SECONDS) % len(steps)]


def moved(image, by):
    """The uncovered edge keeps the pixels that were there."""
    if by == (0, 0):
        return image
    out = image.copy()
    out.paste(image, by)
    return out


def black(rotation):
    return Image.new("RGB", (1920, 480) if rotation % 180 else (480, 1920))
