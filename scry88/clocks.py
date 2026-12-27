"""World clocks, countdowns, stopwatches, timers, Pomodoro, the calendar and reminders.

What a widget shows follows from its source name and the current time. Running timers and
reminders are kept on this computer, not in a dashboard. They count real time, also while
the computer sleeps and after a restart, and daylight-saving changes do not affect them."""

import calendar
import json
import re
import time
from datetime import datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from . import devices, units

PATTERN = (
    r"zone(?:\.[A-Za-z0-9_+-]{1,32}){1,3}|until\.[0-9]{8}T[0-9]{4}"
    r"|stopwatch\.[1-4]|timer\.[1-4]|pomodoro"
)
CITIES = (
    "America/Los_Angeles", "America/Denver", "America/Chicago", "America/New_York", "America/Sao_Paulo",
    "Europe/London", "Europe/Berlin", "Europe/Paris", "Europe/Helsinki", "Africa/Johannesburg", "Asia/Dubai",
    "Asia/Kolkata", "Asia/Singapore", "Asia/Shanghai", "Asia/Tokyo", "Australia/Sydney", "Pacific/Auckland", "UTC",
)
RUNNING = tuple(f"{kind}.{i}" for kind in ("stopwatch", "timer") for i in range(1, 5)) + ("pomodoro",)
BOARDS = ("calendar", "reminders")
LIMIT = 64
DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()
WORK, REST = 25, 5


@lru_cache(maxsize=64)
def zone(source):
    """The time zone of a world clock, or None if this computer does not know it."""
    try:
        return ZoneInfo(source.removeprefix("zone.").replace(".", "/"))
    except (ValueError, OSError):
        # ZoneInfoNotFoundError is a KeyError.
        return None
    except KeyError:
        return None


def source_for(name):
    """The source of a world clock from a time zone name, or "" if there is none."""
    source = "zone." + name.strip().replace(" ", "_").replace("/", ".")
    return source if re.fullmatch(PATTERN, source) and zone(source) else ""


@lru_cache(maxsize=64)
def moment(source):
    try:
        return datetime.strptime(source, "until.%Y%m%dT%H%M")
    except ValueError:
        return None


def known(source):
    return isinstance(source, str) and bool(
        re.fullmatch(PATTERN, source)
        and (not source.startswith("zone.") or zone(source))
        and (not source.startswith("until.") or moment(source))
    )


def title(source):
    if source.startswith("zone."):
        return "World clock · " + source.rpartition(".")[2].replace("_", " ")
    if source.startswith("until."):
        when = moment(source)
        return "Countdown · " + (when.strftime("%d %b %Y %H:%M") if when else "?")
    kind, _, number = source.partition(".")
    return kind.capitalize() + (" · " + number if number else "")


def names():
    rows = [*("zone." + c.replace("/", ".") for c in CITIES), *RUNNING]
    rows.append(f"until.{datetime.now().year + 1}0101T0000")
    return {s: title(s) for s in rows}


# Kept on this computer


def path():
    return devices.config() / "scry88/timers.json"


def number(v, low, high):
    return type(v) in (int, float) and low <= v <= high


def check(data):
    if not (isinstance(data, dict) and set(data) == {"timers", "reminders"}):
        raise ValueError("Invalid timers")
    timers, reminders = data["timers"], data["reminders"]
    if not (
        isinstance(timers, dict)
        and timers.keys() <= set(RUNNING)
        and all(
            isinstance(t, dict)
            and set(t) == {"began", "kept", "length", "rest"}
            and (t["began"] is None or number(t["began"], 0, 1e11))
            and number(t["kept"], 0, 1e9)
            and type(t["length"]) is int
            and 1 <= t["length"] <= 1440 * 60
            and type(t["rest"]) is int
            and 1 <= t["rest"] <= 1440 * 60
            for t in timers.values()
        )
    ):
        raise ValueError("Invalid timers")
    if not (
        isinstance(reminders, list)
        and len(reminders) <= LIMIT
        and all(
            isinstance(r, dict)
            and set(r) == {"text", "at", "days", "date"}
            and isinstance(r["text"], str)
            and 0 < len(r["text"]) <= 80
            and r["text"].isprintable()
            and isinstance(r["at"], str)
            and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", r["at"])
            and isinstance(r["days"], list)
            and all(d in DAYS for d in r["days"])
            and isinstance(r["date"], str)
            and bool(r["days"]) != bool(r["date"])
            and (not r["date"] or datetime.strptime(r["date"], "%Y-%m-%d"))
            for r in reminders
        )
    ):
        raise ValueError("Invalid reminders")
    return data


def read():
    with path().open("rb") as f:
        return check(json.loads(f.read(1 << 16)))


def load():
    try:
        return read()
    except (OSError, ValueError, TypeError, RecursionError):
        return {"timers": {}, "reminders": []}


def save(data):
    text = json.dumps(check(data))
    devices.set_aside(path(), read)
    devices.save(path(), text)


def fresh(source):
    minutes = {"timer": 10, "pomodoro": WORK}.get(source.partition(".")[0], 1)
    return {"began": None, "kept": 0, "length": minutes * 60, "rest": REST * 60}


def elapsed(t, now):
    # A clock that was set back must not make time negative.
    return t["kept"] + (max(0, now - t["began"]) if t["began"] is not None else 0)


def control(source, act, now=None):
    """Start, pause or reset one, or give it another length in minutes."""
    now = time.time() if now is None else now
    data = load()
    t = data["timers"].get(source) or fresh(source)
    if act == "start" and t["began"] is None:
        if source.startswith("timer.") and t["kept"] >= t["length"]:
            t["kept"] = 0
        t["began"] = now
    elif act == "pause" and t["began"] is not None:
        t["kept"], t["began"] = elapsed(t, now), None
    elif act == "reset":
        t["kept"], t["began"] = 0, None
    elif isinstance(act, dict):
        t.update(act)
    data["timers"][source] = t
    save(data)
    return t


def span(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02}:{rest % 60:02}" if hours else f"{rest // 60:02}:{rest % 60:02}"


OVER = "Time's up"


def left(seconds):
    """A long time in words that stay short. The minutes show that it is counting."""
    seconds = int(-(-seconds // 1))
    if seconds <= 0:
        return OVER
    days, rest = divmod(seconds, 86400)
    if days:
        return f"{days}d {rest // 3600}h {rest % 3600 // 60}m"
    return span(seconds)


def reading(source, data, now, hours=24):
    """now is an aware local time."""
    if source.startswith("zone."):
        return units.clock(now.astimezone(zone(source)), hours) if zone(source) else None
    if source.startswith("until."):
        when = moment(source)
        # Interpreted in local time on that day, so a clock change in between is counted.
        return left((when.astimezone() - now).total_seconds()) if when else None
    t = data["timers"].get(source) or fresh(source)
    done = elapsed(t, now.timestamp())
    if source.startswith("stopwatch."):
        return span(done)
    if source.startswith("timer."):
        rest = t["length"] - done
        # Rounded up, so that a full timer shows its length and 00:00 means over.
        return span(-(-max(0, rest) // 1)) if rest > 0 else OVER
    turn = done % (t["length"] + t["rest"])
    if turn < t["length"]:
        return "Focus " + span(-(-(t["length"] - turn) // 1))
    return "Break " + span(-(-(t["length"] + t["rest"] - turn) // 1))


def due(r, now):
    """When a reminder comes next, from today on. None if its day is over."""
    hour, minute = map(int, r["at"].split(":"))
    if r["date"]:
        day = datetime.strptime(r["date"], "%Y-%m-%d").date()
        return datetime(day.year, day.month, day.day, hour, minute) if day >= now.date() else None
    for ahead in range(8):
        day = now.date() + timedelta(ahead)
        when = datetime(day.year, day.month, day.day, hour, minute)
        # Today's stay in the list for an hour after their time.
        if DAYS[day.weekday()] in r["days"] and when > now - timedelta(hours=1):
            return when
    return None


def upcoming(data, now, count=8):
    """The next reminders as (time, text, whether it is time)."""
    now = now.replace(tzinfo=None)
    rows = sorted(
        ((when, r["text"]) for r in data["reminders"] if (when := due(r, now))), key=lambda row: row[0]
    )
    return tuple((when, text, when <= now) for when, text in rows[:count])


def month(now):
    """Weeks from Monday, with 0 for days of other months, and today."""
    return now.year, now.month, now.day, tuple(map(tuple, calendar.monthcalendar(now.year, now.month)))


class Feed:
    """Reads the file again only after it changed."""

    def __init__(self):
        self.stamp = self.data = None

    def sample(self, wanted, hours=24):
        found = {}
        mine = [s for s in wanted if s in BOARDS or known(s)]
        if not mine:
            return found
        now = datetime.now().astimezone()
        try:
            info = path().stat()
            stamp = info.st_mtime_ns, info.st_ino
        except OSError:
            stamp = 0
        if stamp != self.stamp:
            self.stamp, self.data = stamp, load()
        for source in mine:
            if source == "calendar":
                found[source] = month(now)
            elif source == "reminders":
                found[source] = upcoming(self.data, now)
            else:
                found[source] = reading(source, self.data, now, hours)
        return found
