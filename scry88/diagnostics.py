"""A problem report made only of known words and numbers.

Nothing is copied from the user's files, names or messages and then cleaned. Every
line is a fixed text, a number, or a value looked up in a fixed list. Anything that is
not recognised is reported as "other", so new private data cannot slip through."""

import os
import platform
import re
import sys
import time
from collections import Counter
from pathlib import Path

import PIL

from . import devices, measure, media, onboard, orient, profile, safety, sensors, service, styles, version

DESKTOPS = (
    "KDE", "GNOME", "XFCE", "Cinnamon", "X-Cinnamon", "MATE", "LXQt", "LXDE", "Budgie",
    "Pantheon", "COSMIC", "Hyprland", "sway", "ubuntu", "Unity",
)
SYSTEMS = (
    "ubuntu", "debian", "linuxmint", "pop", "elementary", "zorin", "fedora", "nobara",
    "bazzite", "rhel", "centos", "rocky", "almalinux", "arch", "cachyos", "manjaro",
    "endeavouros", "opensuse-tumbleweed", "opensuse-leap", "gentoo", "nixos", "void",
)
HEALTH = (
    "Live", "Sampling", "Stale", "Missing", "Access denied", "Invalid", "Unsupported",
    "Unavailable",
)
# What an error is about. Its own words may hold names, so they are never repeated.
PROBLEMS = (
    (r"No permission|LIBUSB_ERROR_ACCESS|Permission denied", "No permission"),
    (r"Several panels", "Several panels found"),
    (r"No panel found|LIBUSB_ERROR_NO_DEVICE|Panel identity|Device changed", "Panel not found"),
    (r"LIBUSB_ERROR_BUSY", "Panel used by another program"),
    (r"LIBUSB_ERROR|command 0x|panel queue|descriptor|No such device", "USB transfer failed"),
    (r"No such file|Missing or linked layout|FileNotFound", "A file is missing"),
    (r"256 KiB|Excessive", "A file is too large"),
    (r"Widget \d|widget", "Invalid widget in a dashboard"),
    (r"Schedule|schedule|playback profile|HH:MM|Page duration|display windows", "Invalid schedule"),
    (r"while (parsing|scanning)|expected|Expected|Tags, anchors", "A file cannot be read"),
    (r"[Dd]ecoder|media|Wallpaper|wallpaper", "Wallpaper, video or photo problem"),
)


def problem(text):
    if not text:
        return "None"
    return next((name for rule, name in PROBLEMS if re.search(rule, text)), "Other problem")


def known(value, choices):
    return value if value in choices else "Other"


def number(value):
    """Leading version numbers only. Custom builds may add a name after them."""
    found = re.match(r"\d{1,4}(\.\d{1,4}){0,3}", str(value or ""))
    return found[0] if found else "Unknown"


def system():
    try:
        info = platform.freedesktop_os_release()
    except OSError:
        info = {}
    desktop = next(
        (d for d in os.getenv("XDG_CURRENT_DESKTOP", "").split(":") if d in DESKTOPS), ""
    )
    lines = [
        ("Scry88", version()),
        ("System", f"{known(info.get('ID'), SYSTEMS)} {number(info.get('VERSION_ID'))}"),
        ("Linux", number(platform.release())),
        ("Processor type", known(platform.machine(), ("x86_64", "aarch64", "riscv64"))),
        ("Python", platform.python_version()),
        ("Pillow", number(PIL.__version__)),
        ("Desktop", desktop or "Other or none"),
        ("Session", known(os.getenv("XDG_SESSION_TYPE"), ("wayland", "x11", "tty"))),
    ]
    core = next((sys.modules[n] for n in ("PySide6.QtCore", "PyQt6.QtCore") if n in sys.modules), None)
    if core:
        # Only when this window already uses Qt. The text command must not need it.
        lines.append(("Qt", f"{core.__name__.partition('.')[0]} {number(core.qVersion())}"))
    return lines


def dashboards(path):
    """Counts only. Never names, labels or sensor addresses."""
    if not str(path):
        return [("Dashboards", "None chosen")]
    try:
        plan = profile.Playlist(Path(path))
    except safety.ERRORS as exc:
        text = type(exc).__name__ + " " + str(exc)
        return [("Dashboards", "Cannot be opened"), ("Reason", problem(text))]
    docs = list(plan.docs.values())
    kinds = Counter(
        w.get("style", {}).get("kind", "auto") for _, doc in docs for w in doc["widgets"]
    )
    walls = 0
    for file, _ in docs:
        try:
            walls += bool(media.load_binding(file)[0])
        except (OSError, ValueError, TypeError, KeyError):
            pass
    wide = sum(orient.landscape(doc["rotation"]) for _, doc in docs)
    return [
        ("Dashboards", f"{len(docs)} ({wide} landscape, {len(docs) - wide} portrait)"),
        ("Widgets", ", ".join(f"{kinds[k]} {k}" for k in styles.CHOICES["kind"] if kinds[k]) or "None"),
        ("With wallpaper", str(walls)),
        ("Timed changes", str(len(plan.plan.get("schedule", [])))),
        ("Switching rules", str(len(plan.plan.get("switch", [])))),
        ("Alerts", str(len(plan.plan.get("alerts", [])))),
        ("Widgets that show or hide", str(sum("visible" in w for _, doc in docs for w in doc["widgets"]))),
        ("Brightness times", str(len(plan.plan.get("power", [])))),
        ("Sensor swaps", str(len(plan.plan.get("remap") or {}))),
    ]


def providers():
    """How many sensors of each type answer. Their names can identify a computer."""
    source = sensors.Sensors()
    source.sample()
    # Processor and network readings need two samples.
    time.sleep(0.3)
    values = source.browser_sample()
    health = values["_health"]
    groups = {}
    for key in source.names:
        if styles.wordy(key):
            continue
        kind = next(
            title
            for rule, title in (
                (r"cpu", "Processor"),
                (r"memory", "Memory"),
                (r"disk", "Drives"),
                (r"net\.", "Network"),
                (r"gpu", "Graphics"),
                (r"", "Hardware monitors"),
            )
            if re.match(rule, key)
        )
        state = "Live" if values.get(key) is not None else health.get(key, "Unavailable")
        state = state if state in HEALTH else "Unavailable"
        groups.setdefault(kind, Counter())[state] += 1
    lines = [
        (kind, ", ".join(f"{count[s]} {s.lower()}" for s in HEALTH if count[s]))
        for kind, count in groups.items()
    ]
    lines.append(("NVIDIA tool", "Installed" if sensors.NVIDIA.is_file() else "Not installed"))
    return lines


def restarts():
    try:
        text = onboard.control("show", onboard.UNIT, "-p", "NRestarts", "--value", check=False)
        return str(int(text))
    except (OSError, ValueError, TypeError):
        return "Not available"


def playback(report, pid, simulated, rates):
    from .performance import IDLE, span, usage

    enabled, active = onboard.state()
    lines = [
        ("Starts at login", "Yes" if enabled else "No"),
        ("Background display", "Running" if active else IDLE),
        ("Automatic restarts", restarts()),
    ]
    if not pid:
        return lines
    lines.append(("Output", "Simulator" if simulated else "Panel"))
    if report:
        level = report["level"]
        lines += [
            ("State", "No response" if report.get("stale") else report["state"].capitalize()),
            ("Safe mode", {"damaged": "Dashboard cannot be opened", "stopped": "Repeated failures"}.get(report.get("safe"), "No")),
            ("Brightness", "Unchanged" if level is None else f"{level}%"),
            ("Refreshes", str(report["reloads"])),
            ("Last problem", problem(report["problem"] or (report["detail"] if report["state"] == "retrying" else ""))),
        ]
    if rates:
        lines += [
            ("Running for", span(rates["uptime"])),
            ("Pictures drawn", f"{rates['pictures']:,}"),
            ("Pictures skipped", f"{rates['late']:,}"),
            ("Pictures sent", f"{rates['sent']:,} ({rates['bytes'] / 1e6:,.0f} MB)"),
            ("Reconnected", str(rates["reconnects"])),
            ("Sensors in use", str(rates["sensors"])),
        ]
    now = time.monotonic()
    lines.append(("Display program", usage(measure.Load().read([pid], now))))
    helpers = measure.Load().read(measure.helpers(pid), now)
    lines.append(
        ("Decoders", f"{helpers['count']} · {usage(helpers)}" if helpers["count"] else "None running")
    )
    return lines


def panels():
    states = Counter(state for *_, state in devices.discover())
    kinds = ("Access available", "Interface in use", "Permission needed")
    return [("Panels", ", ".join(f"{states[k]} {k.lower()}" for k in kinds if states[k]) or "None found")]


def collect(path, report=None, pid=0, simulated=False, rates=None):
    uses, _ = onboard.missing()
    sections = [
        ("System", system()),
        ("Panel", panels()),
        ("Display", playback(report, pid, simulated, rates)),
        ("Dashboards", dashboards(path)),
        ("Sensors", providers()),
        ("Missing optional software", [("For", use) for use in uses] or [("None", "")]),
    ]
    lines = ["Scry88 report", ""]
    for title, rows in sections:
        lines.append(title)
        lines += [f"  {name}: {value}" if value else f"  {name}" for name, value in rows]
        lines.append("")
    return "\n".join(lines)


def command():
    """Text version for terminals and headless machines."""
    live = service.active()
    if not live:
        return collect(onboard.dashboard())
    pid, path, _ = live
    report, rates = service.report(pid), {}
    try:
        service.send(pid, "measure")
        for _ in range(15):
            time.sleep(0.1)
            report = service.report(pid) or report
            if report and report.get("counters"):
                rates = measure.Rates().read(report["counters"])
                break
    except (OSError, ValueError):
        pass
    return collect(path, report, pid, False, rates)
