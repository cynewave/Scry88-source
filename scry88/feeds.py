"""Data from other programs: one small JSON file for each, in a private folder. Version 1.

A program replaces its own file. Scry88 only reads, at most once a second, and only from
programs the user has turned on. Nothing in a file is run, opened or followed.
docs/data-interface.md describes the format."""

import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path

from . import devices, service

VERSION = 1
LIMIT = 64 * 1024
PRODUCERS = 16
VALUES = 32
JOBS = 16
PRODUCER = r"[a-z0-9][a-z0-9_-]{0,31}"
KEY = r"[a-z0-9][a-z0-9_-]{0,31}"
PATTERN = rf"data\.{PRODUCER}\.{KEY}(?:\.(?:progress|state))?"
EXPIRES = (2, 7 * 86400)
STATES = {"waiting": "Waiting", "running": "Running", "done": "Done", "failed": "Failed", "cancelled": "Cancelled"}
STALE, FAULTY = "No news", "Error"
AHEAD = 60  # Seconds a producer's clock may be ahead
SECONDS = 1


def folder():
    path = service.folder() / "data"
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Unsafe data folder")
    return path


def words(value, longest, empty=False):
    if not isinstance(value, str) or len(value) > longest or not value.isprintable() or not (empty or value.strip()):
        raise ValueError(f"Use printable text of at most {longest} characters")
    return value


def finite(value):
    return type(value) in (int, float) and abs(value) < 1e15  # Also refuses nan and inf


def check(data, producer):
    """Accept only the documented fields. Return the same data."""
    if not isinstance(data, dict) or data.get("format") != "scry88-data" or type(data.get("version")) is not int:
        raise ValueError("Not a Scry88 data file")
    if data["version"] != VERSION:
        raise ValueError(f"This Scry88 reads version {VERSION} of the data format")
    if not {"format", "version", "producer", "sent", "expires"} <= set(data) <= {"format", "version", "producer", "name", "sent", "expires", "values", "jobs", "error"}:
        raise ValueError("Unknown or missing fields")
    if data["producer"] != producer or not re.fullmatch(PRODUCER, producer):
        raise ValueError("The producer does not match the file name")
    words(data.get("name", producer), 40)
    words(data.get("error", ""), 200, True)
    if not finite(data["sent"]) or data["sent"] < 0 or type(data["expires"]) is not int or not EXPIRES[0] <= data["expires"] <= EXPIRES[1]:
        raise ValueError("Invalid times")
    values, jobs = data.get("values", []), data.get("jobs", [])
    if not isinstance(values, list) or len(values) > VALUES or not isinstance(jobs, list) or len(jobs) > JOBS:
        raise ValueError(f"Use at most {VALUES} values and {JOBS} jobs")
    seen = set()
    for row in (*values, *jobs):
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not re.fullmatch(KEY, row["id"]) or row["id"] in seen:
            raise ValueError("Every entry needs its own id of small letters, digits, - and _")
        seen.add(row["id"])
        words(row.get("name", row["id"]), 60)
    for row in values:
        if set(row) - {"id", "name", "value", "unit", "error"} or ("value" in row) == ("error" in row):
            raise ValueError("A value has id and either value or error")
        value = row.get("value", 0)
        if not finite(value):
            words(value, 80, True)
        words(row.get("unit", ""), 8, True)
        words(row.get("error", ""), 80, True)
    for row in jobs:
        if set(row) - {"id", "name", "state", "progress", "detail", "ends"} or not isinstance(row.get("state"), str) or row["state"] not in STATES:
            raise ValueError("A job has id and a state: " + ", ".join(STATES))
        progress, ends = row.get("progress"), row.get("ends")
        if progress is not None and (not finite(progress) or not 0 <= progress <= 100):
            raise ValueError("Progress is a number from 0 to 100")
        if ends is not None and (not finite(ends) or ends < 0):
            raise ValueError("Invalid end time")
        words(row.get("detail", ""), 80, True)
    return data


def read(path):
    """One producer's file, checked. Never waits: a pipe or a link is refused."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("Only the owner may be able to write this file")
        if info.st_size > LIMIT:
            raise ValueError("Larger than 64 KiB")
        text = f.read(LIMIT + 1)
    if len(text) > LIMIT:
        raise ValueError("Larger than 64 KiB")
    try:
        return check(json.loads(text), Path(path).stem)
    except (RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Not valid JSON") from exc


def write(producer, data):
    """Replace a producer's file in one step. For Scry88's own optional sources."""
    data = check({"format": "scry88-data", "version": VERSION, "producer": producer, "sent": time.time(), **data}, producer)
    text = json.dumps(data).encode()
    if len(text) > LIMIT:
        raise ValueError("Larger than 64 KiB")
    path = folder() / (producer + ".json")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(text)
            f.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def erase(producer):
    if re.fullmatch(PRODUCER, producer):
        (folder() / (producer + ".json")).unlink(missing_ok=True)


# Which programs the user trusts. Kept here, never in a dashboard, theme or pack.


def path():
    return devices.config() / "scry88/data.json"


def allowed():
    try:
        with path().open("rb") as f:
            data = json.loads(f.read(8192))
        return {p for p in data["allowed"] if isinstance(p, str) and re.fullmatch(PRODUCER, p)}
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return set()


def allow(producer, on):
    if not re.fullmatch(PRODUCER, producer):
        raise ValueError("Invalid program name")
    now = allowed() | {producer} if on else allowed() - {producer}
    if len(now) > PRODUCERS:
        raise ValueError(f"Use data from at most {PRODUCERS} programs.")
    devices.save(path(), json.dumps({"allowed": sorted(now)}))


def offered():
    """Producers with a file now, as {name: checked data or the reason it is refused}."""
    found = {}
    try:
        files = sorted(folder().glob("*.json"))[: 4 * PRODUCERS]
    except (OSError, ValueError, KeyError):
        return found
    for file in files:
        if re.fullmatch(PRODUCER, file.stem):
            try:
                found[file.stem] = read(file)
            except (OSError, ValueError) as exc:
                found[file.stem] = str(exc)
    return found


def old(data, now=None):
    now = time.time() if now is None else now
    return now > data["sent"] + data["expires"] or data["sent"] > now + AHEAD


def shown(value, unit):
    if isinstance(value, str):
        return value
    if unit == "%":
        return round(value)
    number = f"{value:.2f}".rstrip("0").rstrip(".") if abs(value) < 1000 else f"{value:.0f}"
    return number + (" " if unit[:1].isalpha() else "") + unit


class Feed:
    def __init__(self):
        self.kept = {}
        self.stamps = {}
        self.next = 0
        self.trusted = set()

    def refresh(self, wanted):
        """Read what has changed, once a second at most. wanted are producers, or None for all."""
        now = time.monotonic()
        if now < self.next:
            return
        self.next = now + SECONDS - 0.05
        self.trusted = allowed()
        for producer in list(self.kept):
            if producer not in self.trusted:
                del self.kept[producer]
                self.stamps.pop(producer, None)
        for producer in sorted(self.trusted if wanted is None else self.trusted & wanted):
            try:
                file = folder() / (producer + ".json")
                info = file.lstat()
                stamp = info.st_mtime_ns, info.st_ino, info.st_size
                if stamp != self.stamps.get(producer):
                    self.stamps[producer] = stamp
                    self.kept[producer] = read(file)
            except FileNotFoundError:
                self.stamps.pop(producer, None)
                self.kept.pop(producer, None)
            except (OSError, ValueError, KeyError) as exc:
                self.kept[producer] = str(exc)

    def names(self):
        """Every reading that trusted programs offer now."""
        self.next = 0
        self.refresh(None)
        found = {}
        for producer, data in self.kept.items():
            if isinstance(data, str):
                continue
            title = data.get("name", producer)
            for row in data.get("values", []):
                found[f"data.{producer}.{row['id']}"] = f"{title} · {row.get('name', row['id'])}"
            for row in data.get("jobs", []):
                for part in ("progress", "state"):
                    found[f"data.{producer}.{row['id']}.{part}"] = f"{title} · {row.get('name', row['id'])} {part}"
        return found

    def sample(self, wanted):
        sources = [s for s in wanted if s.startswith("data.")]
        if not sources and "jobs" not in wanted:
            return {}
        self.refresh(None if "jobs" in wanted else {s.split(".")[1] for s in sources})
        found = {s: self.value(*s.split(".")[1:]) for s in sources}
        if "jobs" in wanted:
            found["jobs"] = self.jobs()
        return {k: v for k, v in found.items() if v is not None}

    def value(self, producer, key, part=""):
        data = self.kept.get(producer)
        if data is None:
            return None
        if isinstance(data, str) or data.get("error"):
            return FAULTY
        if old(data):
            return STALE
        if part:
            row = next((r for r in data.get("jobs", []) if r["id"] == key), None)
            if row is None:
                return None
            if part == "state":
                return STATES[row["state"]]
            return None if row.get("progress") is None else round(row["progress"])
        row = next((r for r in data.get("values", []) if r["id"] == key), None)
        if row is None:
            return None
        return FAULTY if "error" in row else shown(row["value"], row.get("unit", ""))

    def jobs(self):
        """Rows of (name, state, progress, detail), running ones first."""
        rows = []
        for producer, data in sorted(self.kept.items()):
            if isinstance(data, str):
                rows.append((producer, "failed", None, "Its data cannot be read"))
                continue
            late = old(data)
            for row in data.get("jobs", []):
                active = row["state"] in ("running", "waiting")
                rows.append((
                    row.get("name", row["id"]), "stale" if late and active else row["state"], row.get("progress"),
                    STALE if late and active else row.get("detail", "") or self.left(row) or STATES[row["state"]],
                ))
        order = ("running", "failed", "stale", "waiting", "cancelled", "done")
        return tuple(sorted(rows, key=lambda r: order.index(r[1]))[:JOBS])

    @staticmethod
    def left(row):
        seconds = (row.get("ends") or 0) - time.time()
        if row["state"] != "running" or seconds <= 0:
            return ""
        minutes = max(1, round(seconds / 60))
        return f"{minutes // 60}h {minutes % 60:02d}m left" if minutes >= 60 else f"{minutes}m left"
