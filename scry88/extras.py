"""Batteries, drive health, free space, measured power, processor cores and busy programs.

Everything here is readable without extra rights. What is not available is simply not
offered. Program names are private and never leave the widget that shows them."""

import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

PATTERN = (
    r"battery\.[a-zA-Z0-9_-]{1,32}\.(?:charge|power|left)|free\.[a-zA-Z0-9_-]{1,48}"
    r"|health\.[a-zA-Z0-9_-]{1,48}|power\.measured"
)
BOARDS = ("cores", "top")
SUPPLIES = Path("/sys/class/power_supply")
BLOCKS = Path("/sys/block")
PROC = Path("/proc")
BUSCTL = Path("/usr/bin/busctl")
HEALTH_SECONDS = 600
TOP_SECONDS = 3
ROWS = 8
PAGE = os.sysconf("SC_PAGE_SIZE")
TICKS = os.sysconf("SC_CLK_TCK")


def text(path):
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        return ""


def amount(path):
    try:
        return int(text(path))
    except ValueError:
        return None


def batteries():
    found = {}
    for folder in sorted(SUPPLIES.glob("*")):
        if text(folder / "type") == "Battery" and re.fullmatch("[a-zA-Z0-9_-]{1,32}", folder.name):
            found[folder.name] = folder
    return found


def battery(folder, kind):
    """Charge in percent, use in watts, or the time left, from what the battery reports."""
    if kind == "charge":
        return amount(folder / "capacity")
    power, volts = amount(folder / "power_now"), amount(folder / "voltage_now")
    if power is None and (amps := amount(folder / "current_now")) is not None and volts:
        power = amps * volts // 1_000_000
    if kind == "power":
        return None if power is None else f"{abs(power) / 1e6:.1f} W"
    state = text(folder / "status")
    if state == "Full":
        return "Full"
    now, full = amount(folder / "energy_now"), amount(folder / "energy_full")
    if now is None and volts:
        now, full = ((amount(folder / k) or 0) * volts // 1_000_000 for k in ("charge_now", "charge_full"))
    if not power or now is None or state not in ("Charging", "Discharging"):
        return None
    hours = ((full or 0) - now if state == "Charging" else now) / abs(power)
    minutes = int(max(0, hours) * 60)
    return f"{minutes // 60}h {minutes % 60:02}m" if minutes < 100 * 60 else None


def disks():
    """Physical drives by the name Linux gives them, and a model to recognize them."""
    found = {}
    for folder in sorted(BLOCKS.glob("*")):
        if re.fullmatch(r"nvme\d+n\d+|sd[a-z]{1,2}", folder.name) and (folder / "device").exists():
            found[folder.name] = " ".join(text(folder / "device/model").split())[:40]
    return found


def verdicts(data):
    """What UDisks says about each drive: good, or failing."""
    objects = data["data"][0]
    drives = {}
    for name, parts in objects.items():
        ata = parts.get("org.freedesktop.UDisks2.Drive.Ata")
        nvme = parts.get("org.freedesktop.UDisks2.NVMe.Controller")
        # A drive that was never read has the time 0, and says nothing.
        if ata and ata.get("SmartUpdated", {}).get("data"):
            drives[name] = "Failing" if ata["SmartFailing"]["data"] else "Good"
        elif nvme and nvme.get("SmartUpdated", {}).get("data"):
            drives[name] = "Failing" if nvme["SmartCriticalWarning"]["data"] else "Good"
    found = {}
    for name, parts in objects.items():
        block = parts.get("org.freedesktop.UDisks2.Block")
        if block and (verdict := drives.get(block["Drive"]["data"])):
            found[name.rpartition("/")[2]] = verdict
    return found


class Health:
    """Asks UDisks for its last check, rarely and in its own thread. Never starts a drive test."""

    def __init__(self):
        self.found = {}
        self.asked = None
        self.busy = False

    def read(self):
        now = time.monotonic()
        if not self.busy and (self.asked is None or now - self.asked > HEALTH_SECONDS):
            self.asked, self.busy = now, True
            threading.Thread(target=self.work, daemon=True).start()
        return self.found

    def work(self):
        try:
            done = subprocess.run(
                [
                    str(BUSCTL), "--system", "--json=short", "call", "org.freedesktop.UDisks2",
                    "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                ],
                capture_output=True, timeout=10, check=True,
            )
            self.found = verdicts(json.loads(done.stdout[: 4 << 20]))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            self.found = {}
        finally:
            self.busy = False


class Top:
    """The programs that use the most processor time, all processes of a name together."""

    def __init__(self):
        self.before = {}
        self.when = None
        self.rows = ()

    def read(self):
        now = time.monotonic()
        if self.when is not None and now - self.when < TOP_SECONDS:
            return self.rows
        after, sums = {}, {}
        for name in os.listdir(PROC):
            if not name.isdecimal():
                continue
            try:
                with open(PROC / name / "stat", "rb") as f:
                    head, _, tail = f.read(1024).rpartition(b")")
            except OSError:
                continue
            fields = tail.split()
            if len(fields) < 22:
                continue
            program = "".join(c for c in head.partition(b"(")[2].decode(errors="replace") if c.isprintable())
            ticks = int(fields[11]) + int(fields[12])
            # The start time tells a new process from an old one with the same number.
            key = name, fields[19]
            after[key] = ticks
            row = sums.setdefault(program or "?", [0, 0])
            row[0] += max(0, ticks - self.before.get(key, ticks))
            row[1] += int(fields[21]) * PAGE
        if self.when is not None:
            share = 100 / TICKS / max(0.1, now - self.when) / (os.cpu_count() or 1)
            rows = sorted(sums.items(), key=lambda r: (-r[1][0], -r[1][1], r[0]))[:ROWS]
            self.rows = tuple((name, round(ticks * share, 1), memory) for name, (ticks, memory) in rows)
        self.before, self.when = after, now
        return self.rows


class Extras:
    def __init__(self):
        self.health = Health()
        self.top = Top()
        self.supplies = {}
        self.mounts = {}

    def names(self, mounts):
        """Which of these readings this computer has."""
        self.mounts = {"root": "/", **mounts}
        self.supplies = batteries()
        found = {}
        for key in self.supplies:
            for kind, words in (("charge", "charge"), ("power", "power"), ("left", "time left")):
                found[f"battery.{key}.{kind}"] = f"Battery {key} · {words}"
        for key, mount in self.mounts.items():
            found["free." + key] = f"Storage · {'root' if mount == '/' else mount} free space"
        if BUSCTL.is_file():
            for key, model in disks().items():
                found["health." + key] = f"Drive health · {model or key} ({key})"
        return found

    def sample(self, wanted, values):
        found = {}
        for source in wanted:
            kind, _, rest = source.partition(".")
            if kind == "battery":
                key, _, what = rest.rpartition(".")
                if key in self.supplies:
                    found[source] = battery(self.supplies[key], what)
            elif kind == "free" and rest in self.mounts:
                try:
                    found[source] = f"{shutil.disk_usage(self.mounts[rest]).free / 1e9:.0f} GB"
                except OSError:
                    pass
            elif kind == "health":
                found[source] = self.health.read().get(rest)
            elif source == "top":
                found[source] = self.top.read()
            elif source == "cores":
                found[source] = tuple(
                    values[k] for k in sorted((k for k in values if re.fullmatch(r"cpu\d+", k)), key=lambda k: int(k[3:]))
                )
        return {k: v for k, v in found.items() if v is not None}
