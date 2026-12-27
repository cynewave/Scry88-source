"""Decide which widgets and which dashboard apply right now."""

import math
import threading
import time
from datetime import datetime

from . import alerts, conditions, lock, styles

# A widget may appear at once, but must not flicker.
WIDGET = dict(after=0, show=3)
AFTER = 3
LIMIT = 16
EVERY = 2
STALE = 10


class Desktop:
    """Music, lock and idle time, asked in one thread so nothing here can stop drawing."""

    def __init__(self, kinds):
        self.kinds = frozenset(kinds)
        self.answers = {}
        self.asked = -math.inf
        self.ended = threading.Event()
        self.bus = None
        self.lock = lock.Lock() if "locked" in kinds else None
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        try:
            while not self.ended.is_set():
                found = {}
                if self.lock:
                    self.lock.poll(time.monotonic())
                    state = self.lock.state()
                    # A service that used to answer and now does not may be hiding a lock.
                    found["locked"] = True if state is None and self.lock.known else state
                for kind, ask in (("playing", playing), ("idle", idle)):
                    if kind in self.kinds:
                        try:
                            if self.bus is None:
                                self.bus = lock.connect(False)
                            found[kind] = ask(self.bus)
                        except Exception:
                            # dbus-python is optional, and the session bus may be gone.
                            found[kind] = None
                            self.drop()
                self.answers, self.asked = found, time.monotonic()
                self.ended.wait(EVERY)
        finally:
            self.drop()
            if self.lock:
                for source in self.lock.sources:
                    source.drop()

    def drop(self):
        bus, self.bus = self.bus, None
        try:
            if bus is not None:
                bus.close()
        except Exception:
            pass

    def get(self, kind):
        if time.monotonic() - self.asked > STALE:
            return True if kind == "locked" and self.answers.get(kind) is not None else None
        return self.answers.get(kind)

    def close(self):
        self.ended.set()


def playing(bus):
    """True while any player plays. Titles are never read."""
    import dbus

    for name in bus.list_names():
        if name.startswith("org.mpris.MediaPlayer2."):
            try:
                player = bus.get_object(name, "/org/mpris/MediaPlayer2", introspect=False)
                status = player.Get(
                    "org.mpris.MediaPlayer2.Player", "PlaybackStatus",
                    dbus_interface="org.freedesktop.DBus.Properties", timeout=1,
                )
            except dbus.DBusException:
                continue
            if status == "Playing":
                return True
    return False


def idle(bus):
    """Seconds without input, or None where the desktop does not tell."""
    import dbus

    for name, path, interface, method in (
        ("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core", "org.gnome.Mutter.IdleMonitor", "GetIdletime"),
        ("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver", "GetSessionIdleTime"),
    ):
        try:
            if bus.name_has_owner(name):
                monitor = bus.get_object(name, path, introspect=False)
                return int(monitor.get_dbus_method(method, interface)(timeout=1)) / 1000
        except dbus.DBusException:
            continue
    return None


class Inputs(alerts.Inputs):
    """Everything a condition can look at besides sensors."""

    def __init__(self):
        super().__init__()
        self.desktop = None
        self.alert = False

    @staticmethod
    def wall():
        return datetime.now()

    def need(self, rules):
        """Ask the desktop only for what the current rules use."""
        kinds = {c["when"] for c in rules} & set(conditions.DESKTOP)
        if self.desktop and self.desktop.kinds != kinds:
            self.close()
        if kinds and not self.desktop:
            self.desktop = Desktop(kinds)

    def read(self, c, values, now):
        kind = c["when"]
        if "source" in c:
            return styles.number(c["source"], values.get(c["source"]))
        if kind == "running":
            return self.app(c["app"], now)
        if kind == "between":
            return conditions.inside(c, self.wall())
        if kind == "alert":
            return self.alert
        answer = self.desktop.get(kind) if self.desktop else None
        if kind == "idle" and answer is not None:
            return answer >= c["minutes"] * 60
        return answer

    def close(self):
        if self.desktop:
            self.desktop.close()
            self.desktop = None


class Switch(alerts.Watch):
    """A condition over time, with the same waiting and recovery as an alert."""

    def __init__(self, condition, after, show):
        if condition["when"] == "missing":
            # Rates have no value until their second reading.
            after = max(after, 5)
        super().__init__(condition | dict(after=after, show=show, pause=0, hold=False))
        self.condition = condition
        self.known = condition["when"] == "missing"

    def judge(self, value):
        if self.rule["when"] in ("above", "below", "missing"):
            return super().judge(value)
        return (False, False) if value is None else (bool(value), not value)

    def feed(self, value, now):
        if not self.known and value is not None:
            self.known = True
            if self.judge(value)[0]:
                # Already true when first seen, so there is nothing to wait for.
                self.since = now - self.rule["after"]
        self.step(value, now)
        return self.met

    @property
    def met(self):
        return (self.on is not None) != self.condition.get("invert", False)


class Chooser:
    """Rules that pick a dashboard. The first that applies wins."""

    def __init__(self, rules=(), before=None):
        self.rules = list(rules)
        self.switches = [Switch(r["while"], AFTER, r["stay"]) for r in self.rules]
        self.last = None
        old = list(zip(before.rules, before.switches)) if before else []
        for i, rule in enumerate(self.rules):
            for pair in old:
                if pair[0] == rule:
                    self.switches[i] = pair[1]
                    old.remove(pair)
                    break
        self.sources = {r["while"]["source"] for r in self.rules if "source" in r["while"]}

    @property
    def conditions(self):
        return [r["while"] for r in self.rules]

    def step(self, inputs, values, now):
        if self.last is not None and now - self.last < 1:
            return
        if self.last is not None and now - self.last > alerts.GAP:
            for s in self.switches:
                s.since = s.lost = None
        self.last = now
        for s in self.switches:
            s.feed(inputs.read(s.condition, values, now), now)

    def choice(self):
        """The winning rule, or None. A rule that knows nothing yet never wins."""
        for rule, s in zip(self.rules, self.switches):
            if s.known and s.met:
                return rule
        return None


def validate(rules):
    conditions.require(
        isinstance(rules, list) and len(rules) <= LIMIT, f"Use at most {LIMIT} switching rules"
    )
    for r in rules:
        conditions.require(
            isinstance(r, dict)
            and set(r) == {"layout", "while", "stay"}
            and type(r["stay"]) is int
            and 5 <= r["stay"] <= 3600,
            "Invalid switching rule",
        )
        conditions.validate(r["while"])


PHRASES = {
    "playing": ("music or video is playing", "nothing is playing"),
    "locked": ("the screen is locked", "the screen is unlocked"),
    "alert": ("an alert is showing", "no alert is showing"),
}


def words(c, names=None):
    """A condition in words. Used for the reason on the Panel page and in the editors."""
    kind, no = c["when"], c.get("invert", False)
    if kind in PHRASES:
        return PHRASES[kind][no]
    if kind == "running":
        return f"{c['app']} is {'not ' if no else ''}running"
    if kind == "idle":
        n = c["minutes"]
        return f"the computer has {'not ' if no else ''}been idle for {n} minute{'' if n == 1 else 's'}"
    if kind == "between":
        days = "" if len(c["days"]) == 7 else " on " + " ".join(c["days"])
        return f"it is {'not ' if no else ''}between {c['start']} and {c['end']}{days}"
    what = (names or {}).get(c["source"], c["source"])
    if kind == "missing":
        return f"{what} gives {'a' if no else 'no'} reading"
    unit = alerts.unit(c["source"])
    return f"{what} is {'not ' if no else ''}{kind} {c['at']:g}{unit}"
