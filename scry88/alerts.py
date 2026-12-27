"""Alert rules. Plain comparisons over readings the dashboard already takes.

Rules come from the schedule file. They cannot run commands or evaluate expressions."""

import json
import math
import os
import re
import time
from pathlib import Path

from PIL import Image, ImageDraw

from . import devices, render, styles
from .conditions import limits, require, text, watchable

LIMIT = 16
KEPT = 50
LEVELS = ("info", "warning", "critical")
COLORS = {"info": "#93b8ff", "warning": "#ffbd63", "critical": "#ff7d7d"}
WHEN = ("above", "below", "missing", "offline", "closed")
COMMON = {"name", "when", "level", "after", "show", "pause", "hold"}
EXTRA = {
    "above": {"source", "at", "clear"},
    "below": {"source", "at", "clear"},
    "missing": {"source"},
    "offline": set(),
    "closed": {"app"},
}
# After this long without a reading, a threshold alert ends instead of guessing.
LOST = 30
# A longer pause, such as a screen that was off, starts every waiting time again.
GAP = 10
APP_SECONDS = 3
ENDINGS = ("cleared", "dismissed", "no reading", "stopped")


def validate(rules):
    require(isinstance(rules, list) and len(rules) <= LIMIT, f"Use at most {LIMIT} alerts")
    for r in rules:
        require(
            isinstance(r, dict)
            and r.get("when") in WHEN
            and set(r) == COMMON | EXTRA[r["when"]],
            "Invalid alert fields",
        )
        require(text(r["name"], 40), "Give each alert a name of up to 40 characters")
        require(r["level"] in LEVELS and type(r["hold"]) is bool, "Invalid alert level")
        for key, low, high in (("after", 0, 3600), ("show", 1, 3600), ("pause", 0, 86400)):
            require(type(r[key]) is int and low <= r[key] <= high, "Invalid alert time")
        if "source" in r:
            require(watchable(r["source"]), "Choose a sensor with a number for each alert")
        if "at" in r:
            limits(r)
        if r["when"] == "missing":
            require(r["after"] >= 5, "Wait at least 5 seconds before calling a sensor missing")
        if "app" in r:
            require(text(r["app"], 64) and "/" not in r["app"], "Enter the name of an app")


class Watch:
    """One rule over time. The caller supplies the clock, so tests and previews can too."""

    def __init__(self, rule):
        self.rule = rule
        self.since = self.on = self.lost = None
        self.quiet = -math.inf
        self.dismissed = self.seen = False
        self.value = None

    def judge(self, value):
        """Return (the problem is present, the problem is over). Both can be false."""
        r = self.rule
        kind = r["when"]
        if kind == "missing":
            return value is None, value is not None
        if value is None:
            return False, False
        if kind == "above":
            return value > r["at"], value <= r["clear"]
        if kind == "below":
            return value < r["at"], value >= r["clear"]
        if kind == "offline":
            return not value, bool(value)
        # An app counts as closed only after it was seen running. That is one event.
        if value:
            self.seen = True
        return self.seen and not value, True

    def step(self, value, now):
        """Return "began", how the alert ended, or None."""
        self.value = value
        r = self.rule
        problem, over = self.judge(value)
        if problem:
            self.since = now if self.since is None else self.since
        else:
            self.since = None
        if self.on is None:
            if problem and now - self.since >= r["after"] and now >= self.quiet:
                self.on, self.lost, self.dismissed, self.seen = now, None, False, False
                self.since = None if r["when"] == "closed" else self.since
                return "began"
            return None
        reason = "cleared"
        if value is None and r["when"] != "missing":
            self.lost = now if self.lost is None else self.lost
            if now - self.lost >= LOST:
                over, reason = True, "no reading"
        else:
            self.lost = None
        shown = now - self.on >= r["show"] and not r["hold"]
        if over and (self.dismissed or shown):
            reason = "dismissed" if self.dismissed else reason
            self.on = self.lost = None
            self.quiet = now + r["pause"]
            return reason
        return None


def online():
    """True with a default route, False without one, None if Linux does not say."""
    known = False
    for name, column, zero in (("route", 1, "0" * 8), ("ipv6_route", 0, "0" * 32)):
        try:
            lines = Path("/proc/net", name).read_text().splitlines()
        except OSError:
            continue
        known = True
        for line in lines:
            part = line.split()
            if len(part) > column and part[column] == zero:
                device = part[0] if name == "route" else part[-1]
                # IPv6 lists an unreachable default on lo, with a prefix of zero as well.
                if device != "lo" and (name == "route" or part[1] == "00"):
                    return True
    return False if known else None


def programs(own=False):
    """Names of running programs, as Linux shortens them. No arguments are read."""
    found = set()
    try:
        with os.scandir("/proc") as entries:
            for entry in entries:
                if entry.name.isdecimal():
                    try:
                        if own and entry.stat().st_uid != os.getuid():
                            continue
                        with open(entry.path + "/stat", errors="replace") as f:
                            name, _, rest = f.read(256).partition("(")[2].rpartition(") ")
                        # Z and X have ended, but their parent has not noticed yet.
                        if rest[:1] not in "ZX":
                            found.add(name)
                    except OSError:
                        continue
    except OSError:
        return None
    return found


class Inputs:
    """What rules can look at besides sensors. Each is read only when a rule asks."""

    def __init__(self):
        self.apps = self.net = None
        self.next_apps = self.next_net = -math.inf

    def app(self, name, now):
        if now >= self.next_apps:
            self.apps = programs()
            self.next_apps = now + APP_SECONDS
        # Linux keeps only the first 15 bytes of a name.
        short = name.encode()[:15].decode(errors="ignore")
        return None if self.apps is None else short in self.apps

    def online(self, now):
        if now >= self.next_net:
            self.net = online()
            self.next_net = now + 1
        return self.net


class Board:
    """All rules of one schedule, fed by the dashboard's own samples."""

    def __init__(self, rules=(), file=None, before=None, inputs=None):
        self.file = file
        self.watches = [Watch(r) for r in rules]
        self.last = None
        self.inputs = inputs or Inputs()
        old = before.watches if before else []
        for i, w in enumerate(self.watches):
            # A reload must not repeat an alert or forget that it was dismissed.
            same = next((o for o in old if o.rule == w.rule), None)
            if same:
                old = [o for o in old if o is not same]
                self.watches[i] = same
        if before:
            self.last = before.last
            for w in old:
                if w.on is not None:
                    self.note(w, "stopped")
        elif file and self.watches:
            close(file)
        self.sources = {w.rule["source"] for w in self.watches if "source" in w.rule}

    def read(self, rule, values, now):
        if "source" in rule:
            return styles.number(rule["source"], values.get(rule["source"]))
        if rule["when"] == "offline":
            return self.inputs.online(now)
        return self.inputs.app(rule["app"], now)

    def step(self, values, now):
        if self.last is not None and now - self.last > GAP:
            for w in self.watches:
                w.since = w.lost = None
        self.last = now
        for w in self.watches:
            event = w.step(self.read(w.rule, values, now), now)
            if event:
                self.note(w, event)

    def note(self, watch, event):
        if self.file:
            record(self.file, watch.rule, event)

    def finish(self):
        for w in self.active():
            self.note(w, "stopped")

    def dismiss(self):
        for w in self.watches:
            if w.on is not None:
                w.dismissed = True

    def active(self):
        """Most serious first, then newest."""
        found = [w for w in self.watches if w.on is not None]
        return sorted(found, key=lambda w: (-LEVELS.index(w.rule["level"]), -w.on))

    def summary(self):
        """A short, bounded list for the status record. Names only, no readings."""
        return [
            {"name": w.rule["name"], "level": w.rule["level"], "dismissed": w.dismissed}
            for w in self.active()[:4]
        ]

    def banner(self, values):
        """What to show: level, title, detail and how many others wait. None for nothing."""
        shown = [w for w in self.active() if not w.dismissed]
        if not shown:
            return None
        w = shown[0]
        return w.rule["level"], w.rule["name"], detail(w, values), len(shown) - 1


def detail(watch, values):
    r = watch.rule
    if r["when"] == "offline":
        return "No network connection" if watch.value is False else "Connected again"
    if r["when"] == "closed":
        # Linux does not tell other programs whether an app crashed or was closed.
        return f"{r['app']} is no longer running"
    if watch.value is None:
        return "No reading"
    value = str(values.get(r["source"]))
    if re.fullmatch(styles.PERCENT, r["source"]) and value.replace(".", "").isdecimal():
        value += "%"
    return "Now " + value


def unit(source):
    if re.fullmatch(styles.PERCENT, source):
        return "%"
    if source.endswith(".temperature") or ".temp" in source:
        return "°C"
    if source.startswith("free."):
        return " GB"
    if source.startswith("net."):
        return " MB/s"
    if source.endswith(".power") or ".power" in source:
        return " W"
    return " RPM" if ".fan" in source else ""


def fit(draw, words, size, width, weight="bold"):
    """Shrink a little, then shorten."""
    for n in range(size, size * 2 // 3, -2):
        face = render.font(n, weight=weight)
        if draw.textlength(words, font=face) <= width:
            return words, face
    while words and draw.textlength(words + "…", font=face) > width:
        words = words[:-1]
    return words.rstrip() + "…", face


def draw(size, banner):
    """One banner across the top, in the direction the dashboard is read."""
    level, title, note, others = banner
    wide = size[0] > size[1]
    width, height = size[0] - 24, 96 if wide else 128
    im = Image.new("RGBA", (width, height))
    d = ImageDraw.Draw(im)
    color = COLORS[level]
    d.rounded_rectangle((0, 0, width - 1, height - 1), 18, fill="#0c1119", outline=color, width=4)
    mark = 48
    x, y = 24, (height - mark) // 2
    d.polygon([(x + mark / 2, y), (x + mark, y + mark - 4), (x, y + mark - 4)], fill=color)
    d.text((x + mark / 2, y + mark * 0.62), "!", "#0c1119", font=render.font(30), anchor="mm")
    x += mark + 20
    room = width - x - 24
    if others:
        note += f"  ·  {others} more"
    if wide:
        words, face = fit(d, title, 42, room * 0.6)
        d.text((x, height / 2), words, "#ffffff", font=face, anchor="lm")
        words, face = fit(d, note, 34, room * 0.38, "normal")
        d.text((width - 28, height / 2), words, color, font=face, anchor="rm")
    else:
        words, face = fit(d, title, 34, room)
        d.text((x, height * 0.33), words, "#ffffff", font=face, anchor="lm")
        words, face = fit(d, note, 28, room, "normal")
        d.text((x, height * 0.7), words, color, font=face, anchor="lm")
    return im


def history_file():
    root = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    return root / "scry88/alerts.json"


def history(file=None):
    """Past alerts, oldest first. Anything unexpected is left out."""
    try:
        with (file or history_file()).open("rb") as f:
            rows = json.loads(f.read(65536))
    except (OSError, ValueError, RecursionError):
        return []
    if not isinstance(rows, list):
        return []
    return [
        r
        for r in rows[-KEPT:]
        if isinstance(r, dict)
        and set(r) == {"name", "level", "began", "ended", "how"}
        and text(r["name"], 40)
        and r["level"] in LEVELS
        and type(r["began"]) in (int, float)
        and 0 <= r["began"] < 1e11
        and (r["ended"] is None or type(r["ended"]) in (int, float) and 0 <= r["ended"] < 1e11)
        and r["how"] in ("", *ENDINGS)
    ]


def store(file, rows):
    try:
        devices.save(file, json.dumps(rows[-KEPT:]))
    except OSError:
        # The display matters more than its history.
        pass


def record(file, rule, event):
    # Read again each time, so clearing the history in the app works.
    rows = history(file)
    if event == "began":
        rows.append(dict(name=rule["name"], level=rule["level"], began=int(time.time()), ended=None, how=""))
    else:
        for r in reversed(rows):
            if r["name"] == rule["name"] and r["ended"] is None:
                r.update(ended=int(time.time()), how=event)
                break
        else:
            return
    store(file, rows)


def close(file):
    """Alerts left open by a display that stopped are over."""
    rows = history(file)
    if any(r["ended"] is None for r in rows):
        for r in rows:
            if r["ended"] is None:
                r.update(ended=int(time.time()), how="stopped")
        store(file, rows)


def simulate(rule, steps=360):
    """Run the real rule over an invented reading, for the editor's preview.

    Returns (seconds, value, alert showing) rows. A value of None means no reading."""
    after, show, pause = rule["after"], rule["show"], rule["pause"]
    hold = max(after, 4)
    # Short problem, long problem that wavers, recovery, then a repeat.
    parts = [
        (hold, 0), (max(1, after * 0.6), 1), (hold, 0), (after + max(show, hold) * 0.7, 1),
        (max(hold, show * 0.6), 0.5), (hold + show * 0.3, 0), (max(1, min(pause, 4 * hold) * 0.5), 0),
        (after + hold, 1), (hold + show, 0),
    ]
    total = sum(p[0] for p in parts)
    watch = Watch(rule)
    rows = []
    for i in range(steps + 1):
        now = left = total * i / steps
        for length, state in parts:
            if left < length:
                break
            left -= length
        value = sample(rule, state, now)
        watch.step(value, now)
        rows.append((now, value, watch.on is not None))
    return rows


def sample(rule, state, now):
    kind = rule["when"]
    if kind == "missing":
        return None if state == 1 else 1
    if kind in ("offline", "closed"):
        return state != 1
    at, clear = rule["at"], rule["clear"]
    unit = max(abs(at - clear), abs(at) * 0.08, 1)
    side = 1 if kind == "above" else -1
    wave = math.sin(now * 1.7) * 0.15 * unit
    if state == 1:
        return at + side * (unit * 0.6) + wave
    if state == 0.5:
        return (at + clear) / 2 + math.sin(now * 1.7) * abs(at - clear) * 0.4
    return clear - side * unit * 0.8 + wave
