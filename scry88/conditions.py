"""Data-only conditions for widgets and dashboards. Checked here, judged in context.py."""

import re

from . import styles
from .sensors import SOURCE_PATTERN

DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()
FIELDS = {
    "above": {"source", "at", "clear"},
    "below": {"source", "at", "clear"},
    "missing": {"source"},
    "running": {"app"},
    "playing": set(),
    "locked": set(),
    "idle": {"minutes"},
    "between": {"start", "end", "days"},
    "alert": set(),
}
# These ask the desktop, from a thread of their own.
DESKTOP = ("playing", "locked", "idle")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(value, longest):
    return (
        isinstance(value, str)
        and 1 <= len(value) <= longest
        and value.isprintable()
        and value == value.strip()
    )


def watchable(source):
    """A sensor that gives numbers."""
    return (
        isinstance(source, str)
        and (source in ("cpu", "memory", "disk") or re.fullmatch(SOURCE_PATTERN, source) is not None)
        and source not in styles.SPECIAL
        and not styles.wordy(source)
    )


def limits(rule):
    require(
        all(
            type(rule[k]) in (int, float) and abs(rule[k]) <= 1e6  # Also refuses nan and inf
            for k in ("at", "clear")
        ),
        "Invalid threshold",
    )
    require(
        rule["clear"] <= rule["at"] if rule["when"] == "above" else rule["clear"] >= rule["at"],
        "The end must be on the safe side of the start",
    )


def minute(value):
    require(
        isinstance(value, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value),
        "Quote times as HH:MM",
    )
    return int(value[:2]) * 60 + int(value[3:])


def validate(c):
    require(
        isinstance(c, dict)
        and isinstance(c.get("when"), str)
        and c["when"] in FIELDS
        and set(c) - {"invert"} == {"when"} | FIELDS[c["when"]]
        and c.get("invert", True) is True,
        "Invalid condition",
    )
    if "source" in c:
        require(watchable(c["source"]), "Choose a sensor with a number for this condition")
    if "at" in c:
        limits(c)
    if "app" in c:
        require(text(c["app"], 64) and "/" not in c["app"], "Enter the name of an app")
    if "minutes" in c:
        require(type(c["minutes"]) is int and 1 <= c["minutes"] <= 1440, "Use 1–1440 idle minutes")
    if "days" in c:
        require(
            isinstance(c["days"], list)
            and 1 <= len(c["days"]) <= 7
            and all(d in DAYS for d in c["days"])
            and minute(c["start"]) != minute(c["end"]),
            "Choose weekdays and distinct start and end times",
        )


def inside(c, wall):
    """An overnight time belongs to the day it starts on."""
    start, end = minute(c["start"]), minute(c["end"])
    now = wall.hour * 60 + wall.minute
    today, before = DAYS[wall.weekday()], DAYS[wall.weekday() - 1]
    if start < end:
        return today in c["days"] and start <= now < end
    return today in c["days"] and now >= start or before in c["days"] and now < end
