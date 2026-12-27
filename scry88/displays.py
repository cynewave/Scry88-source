"""Several displays at once. Each has a program of its own, so trouble with one leaves the others alone.

The first is the usual display with its scry88.service. The file exists only once the
user has set up a second one."""

import json
import os
import re
from pathlib import Path

from . import adapters, devices, onboard

LIMIT = 4
MAIN = "main"
UNIT = "scry88-display@.service"
KEYS = {"id", "name", "model", "serial", "port", "profile", "rotation", "private", "enabled"}


class Missing(RuntimeError):
    pass


def path():
    return devices.config() / "scry88/displays.json"


def check(rows):
    if not isinstance(rows, list) or len(rows) > LIMIT:
        raise ValueError(f"Use at most {LIMIT} displays")
    for row in rows:
        if not isinstance(row, dict) or set(row) != KEYS or not all(isinstance(row[k], str) for k in ("id", "name", "model", "serial", "port", "profile")):
            raise ValueError("Invalid display settings")
        if not re.fullmatch(MAIN + "|[2-9]", row["id"]) or row["model"] not in adapters.ADAPTERS or not devices.PORT.fullmatch(row["port"]):
            raise ValueError("Invalid display settings")
        if not 1 <= len(row["name"]) <= 40 or not row["name"].isprintable() or len(row["serial"]) > 64:
            raise ValueError("Use a name of at most 40 characters")
        if row["rotation"] not in (None, 0, 90, 180, 270) or type(row["rotation"]) not in (int, type(None)) or type(row["private"]) is not bool or type(row["enabled"]) is not bool:
            raise ValueError("Invalid display settings")
        if row["profile"] and not (os.path.isabs(row["profile"]) and row["profile"].endswith(".scryprofile")) or row["id"] == MAIN and row["profile"]:
            raise ValueError("Choose a schedule file")
    names = [r["id"] for r in rows]
    if len(set(names)) != len(names) or rows and names[0] != MAIN:
        raise ValueError("Invalid display settings")
    taken = [(r["model"], r["serial"] or r["port"]) for r in rows]
    if len(set(taken)) != len(taken):
        raise ValueError("Two displays use the same panel. Choose another one.")
    return rows


def read():
    with path().open("rb") as f:
        data = json.loads(f.read(16384))
    if data["version"] != 1:
        raise ValueError("Unknown displays file")
    return check(data["displays"])


def load():
    try:
        return read()
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return []


def save(rows):
    check(rows)
    devices.set_aside(path(), read)
    if len(rows) > 1:
        devices.save(path(), json.dumps({"version": 1, "displays": rows}))
    else:
        path().unlink(missing_ok=True)


def get(name):
    return next((r for r in load() if r["id"] == name), None)


def source(row):
    """The schedule a display shows. Without its own, it mirrors the main one."""
    return Path(row["profile"]) if row["profile"] else onboard.dashboard()


def entry(found, name, title):
    return dict(id=name, name=title, model=found.model, serial=found.serial, port=found.port, profile="", rotation=None, private=False, enabled=True)


def locate(row, everything=None):
    """The panel a display was set up for. Never another one."""
    everything = adapters.discover() if everything is None else everything
    same = [f for f in everything if f.model == row["model"]]
    if row["serial"]:
        mine = [f for f in same if f.serial == row["serial"]]
        # Moved to another socket is fine. Two with one number: only the known socket counts.
        if len(mine) > 1:
            mine = [f for f in mine if f.port == row["port"]]
    else:
        mine = [f for f in same if f.port == row["port"] and not f.serial]
    if len(mine) != 1:
        raise Missing(f"{row['name']} is not connected")
    return mine[0]


def running(rows=None):
    """How many displays share this computer."""
    rows = load() if rows is None else rows
    return max(1, sum(r["enabled"] for r in rows))


# One service for each further display, from one template. Written only when needed.


def unit():
    return devices.config() / "systemd/user" / UNIT


def instance(name):
    return UNIT.replace("@", f"@{name}")


def unit_text(launcher=None):
    text = onboard.unit_text(launcher or devices.LAUNCH)
    old = " run %E/scry88/dashboard.scryprofile --usb"
    if text.count(old) != 1:
        raise ValueError("Unexpected service template")
    return text.replace(old, " run --display %i --usb").replace("Description=Scry88 display", "Description=Scry88 display %i")


def outdated(launcher=None):
    try:
        return onboard.MARKER in (text := unit().read_text()) and text != unit_text(launcher)
    except (OSError, ValueError):
        return False


def apply(before=(), launcher=None):
    """Match the services to the settings. Only displays that changed are restarted."""
    dest = unit()
    if dest.is_symlink() or (dest.exists() and onboard.MARKER not in dest.read_text()):
        raise ValueError(f"{dest} was not created by Scry88. Rename or remove it, then try again.")
    rows = load()
    old = {r["id"]: r for r in before}
    wanted = {r["id"]: r for r in rows if r["enabled"] and r["id"] != MAIN}
    if wanted and not onboard.available():
        raise ValueError("Several displays need systemd.")
    renewed = False
    if wanted and (not dest.exists() or dest.read_text() != unit_text(launcher)):
        devices.save(dest, unit_text(launcher))
        onboard.control("daemon-reload")
        renewed = True
    for name in sorted(old.keys() - wanted.keys() - {MAIN}):
        onboard.control("disable", "--now", instance(name))
    if not wanted and dest.exists():
        dest.unlink()
        onboard.control("daemon-reload")
    if old.get(MAIN) != next((r for r in rows if r["id"] == MAIN), None):
        # Opens the panel again, now by its number. Does nothing if it is not running.
        onboard.control("try-restart", onboard.UNIT)
    elif running(before) != running(rows):
        # Pictures a second are shared out anew.
        onboard.control("try-reload-or-restart", onboard.UNIT)
    for name, row in wanted.items():
        onboard.control("enable", instance(name))
        if renewed or old.get(name) != row:
            onboard.control("restart", instance(name))
