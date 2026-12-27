"""Look for problems in a schedule and its dashboards before others see them."""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import typefaces
from . import backup, clips, devices, levels, portable, privacy, profile, render, sound, styles, terminal, theme

SMALL = 12  # Pixels. The panel shows about 220 of them per inch
COLUMNS = 20
REMEMBERED = 400
PROBES = 40
LEVELS = ("problem", "advice")


@dataclass(frozen=True)
class Issue:
    level: str
    layout: str
    text: str
    # A sensor that another one can replace.
    sensor: str = ""
    # Advice can be marked as intended.
    key: str = ""


def path():
    return devices.config() / "scry88/intended.json"


def intended():
    try:
        with path().open("rb") as f:
            data = json.loads(f.read(1 << 16))
        return [k for k in data if isinstance(k, str)][-REMEMBERED:] if isinstance(data, list) else []
    except (OSError, ValueError, RecursionError):
        return []


def intend(issue, yes=True):
    """Remember that something is meant to be that way, on this computer."""
    known = [k for k in intended() if k != issue.key]
    if yes:
        known.append(issue.key)
    devices.save(path(), json.dumps(known[-REMEMBERED:]))


def key(kind, layout, *widgets):
    """The same finding about the same widgets, also after they move a little."""
    rows = sorted(f"{w['source']}|{w['label']}" for w in widgets)
    return hashlib.sha256(json.dumps([kind, layout, rows]).encode()).hexdigest()[:20]


def family(name):
    """What kind of reading a sensor gives."""
    if m := re.fullmatch(r"gpu\d+\.(\w+)", name):
        return "gpu." + m[1]
    if m := re.fullmatch(r"hw\..+\.(temp|fan|power)\d+", name):
        return m[1]
    if m := re.fullmatch(r"net\..+\.(rx|tx)", name):
        return "net." + m[1]
    return "cpu" if re.fullmatch(r"cpu\d*", name) else "disk" if name.startswith("disk") else name


ALIKE = {"gpu.temperature": "temp", "gpu.fan": "fan", "gpu.power": "power"}


def suggest(name, names):
    """Sensors here that could stand in for a missing one, the likeliest first."""
    kind = family(name)
    near = []
    for other in names:
        if not profile.metric(other):
            continue
        same = family(other) == kind
        if same or ALIKE.get(kind) == family(other) or ALIKE.get(family(other)) == kind:
            shared = len(os.path.commonprefix((name, other)))
            near.append((not same, -shared, len(other), other))
    return [other for *_, other in sorted(near)]


def inside(a, b):
    return (
        b["x"] <= a["x"] and b["y"] <= a["y"]
        and a["x"] + a["width"] <= b["x"] + b["width"] and a["y"] + a["height"] <= b["y"] + b["height"]
    )


def covered(low, high):
    """Two widgets that overlap in a way that is rarely meant."""
    a, b = low, high
    if not (
        a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"]
        and a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"]
    ):
        return False
    if "group" in a and a.get("group") == b.get("group"):
        return False
    # Something small on a larger widget is a common design, unless it hides it all.
    return not inside(b, a) or b["width"] * b["height"] > 0.9 * a["width"] * a["height"]


def smallest(w, values):
    sizes = []
    render.tile(w, {**values, "_sizes": sizes})
    return min(sizes, default=SMALL)


SAMPLE = {
    "time": "23:59", "date": "Wed 30 Sep", "datetime": "23:59\nWed 30 Sep", "uptime": "23d 23h",
}


def sample(w, values):
    """A long but likely reading, so that the answer does not depend on the moment."""
    name = w["source"]
    if name in SAMPLE:
        return {**values, name: values.get(name) or SAMPLE[name]}
    kind = family(name)
    if re.fullmatch(styles.PERCENT, name):
        return {**values, name: 100}
    usual = {"temp": "100°C", "gpu.temperature": "100°C", "fan": "3000 RPM", "power": "350 W", "gpu.power": "350 W"}
    return {**values, name: usual.get(kind, "999.99 MB/s" if kind.startswith("net") else "—")}


def look(layout, doc, names, values=None, policy=None):
    """What can be told from the dashboard alone."""
    out = []
    values = values or {}
    seen = [w for w in doc["widgets"] if not w.get("hidden")]
    for w in seen:
        title = backup.label(w)
        for source in dict.fromkeys((w["source"], w.get("visible", {}).get("source", w["source"]))):
            if source not in styles.SPECIAL and source not in names:
                out.append(Issue("problem", layout, f"{title}: this computer has no {source}", sensor=source))
        if w["source"] == "terminal":
            cols, _ = terminal.grid(typefaces.inherit(w, doc))
            if cols < COLUMNS:
                out.append(Issue("advice", layout, f"{title}: only {cols} characters fit on a line", key=key("narrow", layout, w)))
            policy = policy or privacy.load()
            if privacy.terminal_stays(policy):
                out.append(Issue(
                    "advice", layout,
                    f"{title}: a terminal you share stays visible while your screen is locked, because Panel, Privacy allows it",
                    key=key("terminal", layout, w),
                ))
        elif w["source"] == "levels":
            if not levels.load():
                out.append(Issue("problem", layout, f"{title}: no sound output is chosen under Data, Listens to"))
        elif w["source"] not in styles.SPECIAL:
            size = smallest(typefaces.inherit(w, doc), sample(w, values))
            if size < SMALL:
                out.append(Issue(
                    "advice", layout, f"{title}: some text is only {size} pixels high. Make the widget larger or the label shorter",
                    key=key("small", layout, w),
                ))
        if w.get("style", {}).get("sound") and not sound.command(1):
            out.append(Issue("problem", layout, f"{title}: sound needs pulseaudio-utils or pipewire"))
    for i, a in enumerate(seen):
        for b in seen[i + 1 :]:
            if covered(a, b):
                out.append(Issue(
                    "advice", layout, f"{backup.label(b)} covers part of {backup.label(a)}", key=key("overlap", layout, a, b)
                ))
    return out


def files(layout, version, probed, stop=lambda: False, thorough=True):
    """Missing or unreadable wallpapers, pictures and videos."""
    out = []
    doc = backup.parse(version.files[layout])
    wall, found = backup.linked(version, layout)
    if wall:
        out += media_file(layout, "Wallpaper", wall[0], probed, thorough)
    for w in doc["widgets"]:
        if "clip" not in w or w.get("hidden") or stop():
            continue
        title, value = backup.label(w), found.get(w["clip"])
        if value is None:
            out.append(Issue("problem", layout, f"{title}: choose its {w['source']} again. It is not linked on this computer"))
        elif isinstance(value, clips.Reel):
            listed = value.list()
            if not listed:
                out.append(Issue("problem", layout, f"{title}: nothing to show in {value.title}"))
            elif not value.folder and len(listed) < len(value.files):
                out.append(Issue("problem", layout, f"{title}: {len(value.files) - len(listed)} of {len(value.files)} files are missing"))
            for file in listed:
                if stop():
                    break
                out += media_file(layout, title, file, probed, thorough)
        else:
            out += media_file(layout, title, value, probed, thorough)
    return out


def media_file(layout, title, file, probed, thorough):
    name = Path(file).name
    if not Path(file).is_file():
        return [Issue("problem", layout, f"{title}: {name} is missing")]
    if not thorough:
        return []
    if file not in probed:
        if len(probed) >= PROBES:
            return []
        try:
            portable.check_asset(Path(file))
            probed[file] = ""
        except (OSError, ValueError) as exc:
            probed[file] = str(exc) or "cannot be opened"
    return [Issue("problem", layout, f"{title}: {name} cannot be shown. {probed[file]}")] if probed[file] else []


def examine(version, names, values=None, stop=lambda: False, thorough=True):
    """Check a schedule with its dashboards. Problems come first, then advice."""
    out = []
    plan, remap = None, {}
    if version.root.endswith(".scryprofile"):
        try:
            plan = backup.parse(version.files[version.root])
            profile.validate(plan)
        except backup.ERRORS as exc:
            return [Issue("problem", version.root, f"This schedule cannot be opened. {exc}")]
        remap = plan.get("remap", {})
        for rule in plan.get("alerts", []) + [r["while"] for r in plan.get("switch", [])]:
            source = rule.get("source")
            if source and source not in names:
                out.append(Issue("problem", version.root, f"An alert or switching rule needs {source}, which this computer does not have"))
        for name in profile.layouts(plan):
            if name not in version.files:
                out.append(Issue("problem", version.root, f"The dashboard {name} is missing"))
    probed = {}
    for layout, text in version.files.items():
        if layout == version.root and plan is not None:
            continue
        if stop():
            break
        try:
            doc = backup.parse(text)
            theme.validate(doc)
        except backup.ERRORS as exc:
            out.append(Issue("problem", layout, f"This dashboard cannot be opened. {exc}"))
            continue
        for w in doc["widgets"]:
            w["source"] = remap.get(w["source"], w["source"])
            if "source" in w.get("visible", {}):
                w["visible"]["source"] = remap.get(w["visible"]["source"], w["visible"]["source"])
        out += look(layout, doc, names, values)
        out += files(layout, version, probed, stop, thorough)
    fine = set(intended())
    once = dict.fromkeys(i for i in out if not (i.key and i.key in fine))
    return sorted(once, key=lambda i: LEVELS.index(i.level))


def swap(root, choices, names):
    """Use other sensors for missing ones, in the whole schedule. Returns the kept version."""
    from . import store

    root = Path(root).resolve()
    if root.suffix != ".scryprofile":
        raise ValueError("Sensors can be swapped for a whole schedule only.")
    plan = profile.read(root)
    remap = dict(plan.get("remap", {}))
    for old, new in choices.items():
        if new not in names:
            raise ValueError(f"This computer has no {new}.")
        # A sensor can already be the result of an earlier swap.
        for source in [k for k, v in remap.items() if v == old]:
            remap[source] = new
        remap[old] = new
    plan["remap"] = remap
    profile.validate(plan)
    kept = backup.keep(root, "swap")
    store.commit({root: theme.encode(plan)})
    return kept
